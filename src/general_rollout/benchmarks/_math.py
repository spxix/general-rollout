"""Assemble MathArena tasks with the benchmark's own ID convention."""

import io

from .material import checked, local


def material(src, lock, wanted, case_id):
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
            cid = case_id(stem, i)
            if wanted is not None and cid not in wanted:
                continue
            prompt = (
                (cfg["instruction"] + "\n\n{problem}")
                .format(problem=row["problem"])
                .encode()
            )
            yield cid, local(cid, prompt, dict(config=cfg, truth=str(row["answer"])))
