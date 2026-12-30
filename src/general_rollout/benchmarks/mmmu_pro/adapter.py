import ast

from .._closed import ENV, digest, image, source
from .._closed import clean_answer as clean_answer
from .._closed import score_answer as score_answer
from ..material import local


def prepare(src, lock, wanted=None):
    import pyarrow.parquet as pq
    import yaml

    path = ENV / "official/MMMU/mmmu-pro/prompts.yaml"
    if digest(path) != lock["prompt_sha256"]:
        raise ValueError("MMMU prompt digest")
    prompt = yaml.safe_load(path.read_text())["cot"]["vision"].encode()
    for name in sorted(lock["files"]):
        for batch in pq.ParquetFile(source(lock, name)).iter_batches(batch_size=4):
            for r in batch.to_pylist():
                cid = str(r["id"])
                if wanted is not None and cid not in wanted:
                    continue
                options = (
                    ast.literal_eval(r["options"])
                    if isinstance(r["options"], str)
                    else r["options"]
                )
                ref = dict(answer=r["answer"], options=options)
                yield cid, local(cid, prompt, ref, image=image(r["image"]["bytes"]))
