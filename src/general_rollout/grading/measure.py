"""Measure audited answers with the locked K3 tokenizer on the analysis host."""

import base64
import inspect
import io
import json
import shlex
import zipfile
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path

from general_rollout.abra import analysis_host, collect
from general_rollout.engine.files import encoded, freeze, read, sha

HERE = Path(__file__).resolve().parent
LOCK = read(HERE / "tokenizer.json")
BOOT = """
import io, json, sys, tempfile, zipfile, base64, pathlib, traceback
data=json.load(sys.stdin)
with tempfile.TemporaryDirectory() as folder:
    root=pathlib.Path(folder)
    with zipfile.ZipFile(io.BytesIO(base64.b64decode(data["bundle"]))) as z:
        z.extractall(root)
    sys.path.insert(0,folder)
    import reader
    tok=reader.tokenizer(root)
    for item in data["jobs"]:
        try:
            output=reader.measure(tok,item)
        except Exception as exc:
            output=dict(error=type(exc).__name__,lines=[f.lineno for f in traceback.extract_tb(exc.__traceback__)])
        print(json.dumps(output))
"""


def version():
    return dict(
        projection=LOCK["projection"],
        tokenizer=sha(encoded(LOCK)),
        reader=sha((HERE / "reader.py").read_bytes()),
    )


@lru_cache(2)
def bundle(*, screen=False):
    from general_rollout.paths import LOCAL

    model = wheels = LOCAL / "tokenizer"
    buf = io.BytesIO()
    joined = "import json,hashlib\nfrom pathlib import Path\n" + "\n".join(
        inspect.getsource(f)
        for f in (collect.require, collect.sha, collect.join_sessions)
    )
    if sha(joined.encode()) != LOCK["join"]:
        raise ValueError("journal projection drift")
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(HERE / "reader.py", "reader.py")
        z.writestr("joined.py", joined)
        for name, expected in () if screen else LOCK["assets"].items():
            wheel = name.endswith(".whl")
            raw = ((wheels if wheel else model) / name).read_bytes()
            if sha(raw) != expected:
                raise ValueError("K3 asset mismatch")
            if not wheel:
                z.writestr(name, raw)
                continue
            with zipfile.ZipFile(io.BytesIO(raw)) as dep:
                for part in dep.namelist():
                    if part.startswith(
                        ("tiktoken/", "tiktoken_ext/", "regex/")
                    ) and part.endswith((".py", ".so")):
                        z.writestr(part, dep.read(part))
    return base64.b64encode(buf.getvalue()).decode()


def run(items):
    reply = analysis_host.ssh(
        "umask 077; python3 -B -c " + shlex.quote(BOOT),
        encoded(dict(bundle=bundle(), jobs=items)),
        timeout=1800,
    )
    results = [json.loads(line) for line in reply.splitlines()]
    if len(results) != len(items):
        raise ValueError("partial response")
    return results


def measure(sources, cache):
    v = version()
    paths = {k: cache / (sha(encoded([v, s])) + ".json") for k, s in sources.items()}
    pending = [k for k, p in paths.items() if not p.exists()]

    def chunk(keys):
        for k, value in zip(keys, run([sources[k] for k in keys]), strict=True):
            if "error" in value:
                raise ValueError(
                    "K3", sha(encoded(sources[k]))[:12], value["error"], value["lines"]
                )
            freeze(
                paths[k],
                dict(**value, version=v, source_sha256=sha(encoded(sources[k]))),
            )

    with ThreadPoolExecutor(3) as pool:
        list(pool.map(chunk, (pending[i : i + 40] for i in range(0, len(pending), 40))))
    for k, p in paths.items():
        item = read(p)
        if item["version"] != v or item["source_sha256"] != sha(encoded(sources[k])):
            raise ValueError("measurement drift")
        yield k, item
