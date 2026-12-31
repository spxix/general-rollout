import io
from pathlib import Path
from threading import BoundedSemaphore

from general_rollout.benchmarks.material import checked, local
from general_rollout.engine.batch import Batch
from general_rollout.engine.files import read

_math_workers = BoundedSemaphore(2)


def prepare(src, lock, wanted=None):
    import pyarrow.parquet as pq
    import yaml

    for name, meta in lock.items():
        if not name.endswith(".yaml"):
            continue
        stem = name[:-5]
        cfg = yaml.safe_load(checked(src / name, meta["sha256"]))
        file = stem + ".parquet"
        rows = (
            pq.ParquetFile(io.BytesIO(checked(src / file, lock[file]["sha256"])))
            .read(use_threads=False)
            .to_pylist()
        )
        for i, row in enumerate(rows, 1):
            cid = str(i) if stem == "apex" else stem.replace("_", "-") + f"-{i:04}"
            if wanted is not None and cid not in wanted:
                continue
            prompt = (
                (cfg["instruction"] + "\n\n{problem}")
                .format(problem=row["problem"])
                .encode()
            )
            yield cid, local(cid, prompt, dict(config=cfg, truth=str(row["answer"])))


def grade(ref, answer):
    from matharena.parser import check_answers, extract_answer, parse_answer
    from matharena.utils import is_conversation_broken

    cfg, truth = ref["config"], ref["truth"]
    if (
        cfg.get("lean")
        or cfg.get("exact_match_parsing")
        or truth.startswith("hash:")
        or cfg.get("grading") == "answer_judge"
    ):
        raise ValueError("unsupported competition")
    if is_conversation_broken([dict(role="assistant", content=answer)])[0]:
        raise ValueError("broken conversation")
    opts = dict(
        list_answer=cfg.get("final_answer", True) and "," in truth,
        typed_delimiters=cfg.get("typed_delimited_answers", True),
    )
    value, _ = extract_answer(
        answer, strict_parsing=cfg.get("strict_parsing", False), parse=True, **opts
    )
    gold, _ = parse_answer(truth, **opts)
    score = int(check_answers(value, gold))
    return dict(
        score=score,
        label="correct"
        if score
        else "incorrect"
        if value is not None and str(value).strip()
        else "no_extraction",
    )


dependencies = ("matharena.json",)


_batch = Batch(8)


def score_answer(src, lock, ref, answer):
    return _batch.call([ref, answer], grade_batch)


def grade_batch(items):
    import json
    import subprocess

    from general_rollout.data.environments import worker
    from general_rollout.paths import LOCAL

    with _math_workers:
        raw = subprocess.run(
            worker("math/bin/python", "general_rollout.grading.matharena"),
            cwd=LOCAL / "math/sources",
            input=json.dumps(items).encode(),
            capture_output=True,
            check=True,
            timeout=180 * len(items) + 30,
        ).stdout
    if len(raw.splitlines()) != len(items):
        raise RuntimeError("incomplete math result")
    return [
        json.loads(line) or RuntimeError("math grade unavailable")
        for line in raw.splitlines()
    ]


def evaluate(items):
    import json
    import os
    import resource
    import signal
    import sys

    resource.setrlimit(resource.RLIMIT_AS, (12 << 30, 12 << 30))
    for name, meta in read(Path(__file__).with_name("matharena.json")).items():
        checked(Path(name), meta["sha256"])
    sys.path.insert(0, str(Path.cwd()))
    from matharena.parser import extract_answer
    from sympy.parsing.latex import parse_latex

    if not callable(extract_answer) or str(parse_latex("x+1")) != "x + 1":
        raise ValueError("math parser unavailable")

    # Share imports, but bound symbolic parsing time for each response separately.
    for ref, answer in items:
        r, w = os.pipe()
        pid = os.fork()
        if not pid:
            os.close(r)
            signal.alarm(180)
            try:
                os.write(w, json.dumps(grade(ref, answer)).encode())
            finally:
                os._exit(0)
        os.close(w)
        with os.fdopen(r, "rb") as f:
            raw = f.read()
        _, status = os.waitpid(pid, 0)
        print(raw.decode() if raw and not status else "null", flush=True)


if __name__ == "__main__":
    import json
    import sys

    evaluate(json.load(sys.stdin))
