"""Pinned lm-evaluation-harness and LightEval tasks. No GPU or dataset downloads."""

import json
import subprocess
import sys
import tarfile
from pathlib import Path
from threading import Lock
from types import SimpleNamespace

from general_rollout.data.environments import environment, worker
from general_rollout.data.snapshot import select, setup
from general_rollout.engine.batch import Batch
from general_rollout.engine.files import encoded, read, write
from general_rollout.paths import BASE, LOCAL, SetupError

from .material import local

LOCK = Lock()
BATCH = Batch(12)


def archive_name(name):
    return {"gsm8k": "lm-eval.tar.gz", "math_500": "lighteval.tar.gz"}[name]


def provision(fetch, lock, info):
    setup(fetch, lock)
    name = fetch.raw.name
    python = environment("easy", "3.12", BASE / "grading/easy.txt", fetch.offline)
    archive = archive_name(name)
    marker = LOCAL / "easy" / (name + ".sha256")
    digest = lock["assets"][archive]["sha256"]
    if not marker.exists() or read(marker) != digest:
        proc = subprocess.run(
            [
                "uv",
                *(["--offline"] if fetch.offline else []),
                "pip",
                "install",
                "--no-deps",
                "--python",
                str(python),
                str(fetch.raw / archive),
            ],
            capture_output=True,
        )
        if proc.returncode:
            raise SetupError("判分包安装失败，请联网准备固定版本的构建依赖")
        write(marker, encoded(digest), replace=True)
    rows = (
        (fetch.raw / ("gsm8k.jsonl" if name == "gsm8k" else "math500.jsonl"))
        .read_bytes()
        .splitlines()
    )
    return select([str(i + 1) for i in range(len(rows))], info)


def execute(src, action, payload):
    with LOCK:
        proc = subprocess.run(
            worker("easy/bin/python", "general_rollout.benchmarks._easy"),
            input=encoded([str(src), action, payload]),
            capture_output=True,
            timeout=300,
        )
    if proc.returncode:
        raise ValueError("pinned evaluation failed")
    return json.loads(proc.stdout)


def prepare(src, lock, wanted=None):
    for cid, query, ref in execute(
        src, "prepare", sorted(wanted) if wanted is not None else None
    ):
        yield cid, local(cid, query.encode(), ref)


def score_answer(src, lock, ref, answer):
    return BATCH.call([str(src), ref, answer], grade_batch)


def grade_batch(items):
    # A concurrent batch can contain answers from both tasks.
    results = [None] * len(items)
    for src in dict.fromkeys(x[0] for x in items):
        positions = [i for i, x in enumerate(items) if x[0] == src]
        rows = execute(Path(src), "score", [items[i][1:] for i in positions])
        for i, res in zip(positions, rows, strict=True):
            results[i] = res
    return results


def verify_package(package, archive, prefix, paths):
    root = Path(package.__file__).parent
    with tarfile.open(archive) as tar:
        base = tar.getmembers()[0].name.split("/")[0]
        for path in paths:
            if (root / path).read_bytes() != tar.extractfile(
                f"{base}/{prefix}/{path}"
            ).read():
                raise ValueError("installed evaluation code drift")


def result(ok, extracted, **extra):
    return dict(
        score=int(bool(ok)),
        label="correct" if ok else "incorrect" if extracted else "no_extraction",
        **extra,
    )


def gsm(src, action, payload):
    import datasets
    import lm_eval
    import yaml
    from lm_eval.api.task import ConfigurableTask

    verify_package(
        lm_eval,
        src / archive_name(src.name),
        "lm_eval",
        [
            "tasks/gsm8k/gsm8k-cot.yaml",
            "api/task.py",
            "api/samplers.py",
            "api/metrics.py",
            "filters/extraction.py",
            "filters/selection.py",
        ],
    )
    rows = [
        json.loads(line) for line in (src / "gsm8k.jsonl").read_bytes().splitlines()
    ]

    class LocalGsm(ConfigurableTask):
        def download(self, dataset_kwargs=None):
            self.dataset = datasets.DatasetDict(test=datasets.Dataset.from_list(rows))

    cfg = yaml.safe_load(
        (Path(lm_eval.__file__).parent / "tasks/gsm8k/gsm8k-cot.yaml").read_text()
    )
    task = LocalGsm(config=cfg)
    if action == "prepare":
        return [
            (
                str(i),
                task.fewshot_context(row, num_fewshot=8),
                dict(answer=row["answer"]),
            )
            for i, row in enumerate(rows, 1)
            if payload is None or str(i) in payload
        ]

    def score(doc, answer):
        for stop in task.config.generation_kwargs["until"]:
            answer = answer.split(stop, 1)[0]
        item = SimpleNamespace(doc=doc, resps=[answer], filtered_resps={})
        for pipe in task._filters:
            pipe.apply([item])
        correct = {
            k: bool(task.process_results(doc, [v])["exact_match"])
            for k, v in item.filtered_resps.items()
        }
        return result(
            correct["flexible-extract"],
            item.filtered_resps["flexible-extract"] != "[invalid]",
            strict=int(correct["strict-match"]),
        )

    return [score(ref, text) for ref, text in payload]


def math500(src, action, payload):
    import lighteval
    from lighteval.tasks.default_tasks import math_500

    verify_package(
        lighteval,
        src / archive_name(src.name),
        "src/lighteval",
        [
            "tasks/default_tasks.py",
            "tasks/default_prompts.py",
            "metrics/metrics.py",
            "metrics/metrics_sample.py",
            "metrics/utils/extractive_match_utils.py",
            "metrics/utils/math_comparison.py",
        ],
    )
    if action == "prepare":
        rows = []
        for i, line in enumerate((src / "math500.jsonl").read_bytes().splitlines(), 1):
            if payload is None or str(i) in payload:
                doc = math_500.prompt_function(json.loads(line), "math_500")
                rows.append((str(i), doc.query, dict(solution=doc.choices[0])))
        return rows
    metric = next(
        m.sample_level_fn
        for m in math_500.metric
        if m.metric_name == "math_pass@1:1_samples"
    )
    return [
        result(
            metric(golds=[ref["solution"]], predictions=[text]),
            metric.__self__.get_processed_pred(text),
        )
        for ref, text in payload
    ]


if __name__ == "__main__":
    import contextlib
    import io

    path, action, payload = json.load(sys.stdin)
    src = Path(path)
    with contextlib.redirect_stdout(io.StringIO()):
        rows = {"gsm8k": gsm, "math_500": math500}[src.name](src, action, payload)
    print(json.dumps(rows))
