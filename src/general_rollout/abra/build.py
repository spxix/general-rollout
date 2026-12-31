"""Explicit developer builds. Ordinary evaluation only reads the recipe lock."""

import json
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path

from general_rollout.engine.dispatch import TERMINAL
from general_rollout.engine.files import encoded, freeze, read, sha, write
from general_rollout.engine.grade import quota
from general_rollout.engine.ledger import locked
from general_rollout.paths import LOCAL, SetupError, secure

from . import abra, agenticfs, checks, registry
from .abra import require

SOURCE = "https://github.com/spxix/AbraLite.git"


def source_defaults(commit):
    """Evaluate the actual pinned session parser in a disposable checkout."""
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)

        def command(*args):
            result = subprocess.run(
                args,
                cwd=folder,
                capture_output=True,
                stdin=subprocess.DEVNULL,
                env=dict(os.environ, GIT_TERMINAL_PROMPT="0"),
                timeout=600,
            )
            if result.returncode:
                raise SetupError(
                    "AbraLite 源码或依赖检查失败，请检查提交、仓库权限和 Node.js 环境"
                )
            return result.stdout.strip()

        command("git", "init", "-q")
        command("git", "fetch", "--depth=1", "--no-tags", SOURCE, commit)
        require(command("git", "rev-parse", "FETCH_HEAD").decode() == commit)
        command("git", "checkout", "--detach", "-q", commit)
        command("npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund")
        require(
            command("git", "rev-parse", "HEAD").decode() == commit
            and not command("git", "status", "--porcelain")
        )
        return lite_defaults(folder)


def lite_defaults(worktree):
    script = """
    import {parseSessionConfig} from './acp/config.ts';
    const model={id:'default',provider:'openai-compatible',baseUrl:'http://localhost',apiKey:'unused'};
    const {models,settings}=parseSessionConfig({'com.simplexfoundry/session':{env:{},config:{schemaVersion:1,model}}});
    const {contextWindow,maxTokens}=models.providers['spx-llm'].models[0];
    console.log(JSON.stringify({contextWindow,maxTokens,reserveTokens:settings.compaction.reserveTokens}));
    """
    return abra.checked_limits(
        json.loads(
            subprocess.check_output(
                [
                    "node",
                    "--permission",
                    "--allow-fs-read=" + str(worktree),
                    "--input-type=module",
                    "-e",
                    script,
                ],
                cwd=worktree,
                stderr=subprocess.DEVNULL,
                env={"PATH": os.environ["PATH"]},
                timeout=60,
            )
        )
    )


ANSWER = r"""
import json,re,sys
from pathlib import Path
roots,sid,tid=json.load(sys.stdin)
(session,)=[Path(p)/sid for p in roots if (Path(p)/sid).is_dir()]
if session.resolve()!=session:
    raise ValueError()
answers=[]
for path in sorted((session/'.puck/journal').glob('*.jsonl')):
    if path.resolve()!=path:
        raise ValueError()
    for row in map(json.loads,path.open()):
        event=row['event']
        if event.get('runId')==tid and event.get('type')=='answer' and event['data'].get('status')=='ready':
            answers.append(event['data'].get('text','').strip())
print(json.dumps(bool(answers and answers[-1]=='42')))
"""


def request(c, clear):
    return encoded(
        dict(
            mode="rollout",
            **abra.target(c),
            sandbox="v2",
            commit=c["commit"],
            concurrency=1,
            samplesPerCase=1,
            episodeTimeoutS=900,
            deadlineS=4500,
            cases=[
                dict(
                    id="arithmetic",
                    query="Compute 17 + 25. Return only the integer. Do not use tools.",
                )
            ],
            config=dict(agentConfig=clear),
            env={},
            _selection=dict(
                tools=True, images=False, provider=c["service"], model=c["model"]
            ),
        )
    )


def submit(root, c, clear):
    data = request(c, clear)
    existing = list(root.glob("runs/*/receipt.json"))
    if existing:
        (path,) = existing
        rec = read(path)
        require(
            rec["payload_sha256"] == sha(data) and rec["run_id"] == path.parent.name
        )
    else:
        q = quota(c)
        require(not q.paused())
        rec = abra.reserve(root, c, "answer", {"arithmetic": dict(clear=clear)}, data)
        require(abra.send(root, rec, data, q))
    rid = rec["run_id"]
    while True:
        state = abra.cli("status", rid, "--json")
        require(state["runId"] == rid)
        if state["status"] in TERMINAL:
            break
        time.sleep(10)
    require(state["status"] == "COMPLETED")
    (item,) = state["result"]
    return rid, item, abra.cli("profile", "--run", rid, "--json")


def verify(c, clear, rid, item, profile):
    agent = profile["agentConfig"]
    require(
        item["id"] == "arithmetic"
        and item["state"] == "completed"
        and all(
            (agent.get(k) or {}).get(n) is None
            for k, names in clear.items()
            for n in names
        )
        and not (agent.get("env") or {}).get("ABRA_HARNESS_MODE")
        and agent["model"]["baseUrl"].rstrip("/")
        == abra.provider(c)["baseUrl"].rstrip("/")
    )
    ref = profile["image"]
    require(
        item["image"] == ref and registry.split(ref)[0] == "spx-sandbox/" + c["repo"]
    )
    sid, tid = item["sessionId"], item["taskId"]
    require(
        re.fullmatch("ses_[A-Za-z0-9_-]+", sid)
        and re.fullmatch("run_[A-Za-z0-9_-]+", tid)
    )
    evidence = dict(
        repo=c["repo"],
        commit=c["commit"],
        image=ref,
        platform="linux/amd64",
        run=rid,
        session=sid,
        task=tid,
        lite_defaults=c["lite_defaults"],
    )
    registry.verify([ref], evidence)
    require(
        json.loads(agenticfs.python(ANSWER, encoded([agenticfs.sessions(), sid, tid])))
        is True
    )
    return dict(evidence, answer_verified=True)


def update(recipe, proof):
    # The recipe hash is published last. A partial update fails closed and is resumable.
    require(proof["repo"] == "abralite" and proof["answer_verified"] is True)
    path = recipe.folder / "recipe.json"
    target = recipe.folder / "builds/abralite.json"
    raw = path.read_bytes()
    before = recipe.protocol["builds"]["abralite"]
    content = encoded(proof)
    after = sha(content)
    require(
        json.loads(raw) == recipe.protocol
        and raw.count(before.encode()) == 1
        and sha(target.read_bytes()) in {before, after}
    )
    new = raw.replace(before.encode(), after.encode())
    if before != after:
        write(target, content, replace=True)
        write(path, new, replace=True)
    from general_rollout.data.recipe import Recipe

    require(
        checks.build(Recipe(recipe.name, repo=proof["repo"], commit=proof["commit"]))
        == proof
    )
    return after


def build(recipe, repo, commit, provider, model):
    if repo != "abralite" or not re.fullmatch("[a-f0-9]{40}", commit):
        raise SetupError("构建需要 --repo abralite 和 40 位小写提交 SHA")
    root = secure(LOCAL / "builds" / recipe.name / repo / commit)
    with locked(root):
        defaults = source_defaults(commit)
        require(defaults == abra.limits(recipe.protocol, True))
        c = dict(
            repo=repo,
            commit=commit,
            image=None,
            service=provider,
            model=model,
            quota=provider,
            lite_defaults=defaults,
            revision=abra.cli("profile", "--json")["revision"],
            thinking_level=recipe.protocol["thinking_level"],
            sampling_params=recipe.protocol["sampling_params"],
        )
        c["route"] = checks.route(c)
        abra.entry(c, tools=True)
        clear = abra.preflight(c)
        agenticfs.sessions()
        registry.token(registry.connect())
        freeze(root / "config.json", c)
        proof = verify(c, clear, *submit(root, c, clear))
        freeze(root / "build.json", proof)
        return dict(
            commit=commit, repo=repo, image=proof["image"], sha256=update(recipe, proof)
        )
