"""Run the pinned publisher transformation on local shards in publisher order."""

import ast
import json
import os
import tempfile
from pathlib import Path

from general_rollout.data.fetch import authorized, columns, github
from general_rollout.data.selection import draw
from general_rollout.engine.files import read
from general_rollout.paths import LOCAL, PROCESSED, secure

ASSETS = Path(__file__).parent / "runtime/assets.json"
TRANSFORM = "scripts_build_index/decrypt_dataset.py"
DEST = PROCESSED / "browsecomp_plus/questions.jsonl"


def transform(script, paths, digest):
    import warnings

    import pyarrow.parquet as pq

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SyntaxWarning)
        tree = ast.parse(script.read_bytes())
    tree.body = [
        node
        for node in tree.body
        if not isinstance(node, ast.ImportFrom) or node.module != "datasets"
    ]
    upstream = {"__name__": "offline"}
    exec(compile(tree, str(script), "exec"), upstream)
    secure(DEST.parent)
    with tempfile.NamedTemporaryFile(dir=DEST.parent, mode="w") as f:
        for path in paths:
            for batch in pq.ParquetFile(path).iter_batches(
                batch_size=1, use_threads=False
            ):
                for row in batch.to_pylist():
                    obj = upstream["transform_decrypt"](
                        row, upstream["DEFAULT_CANARY"], {"query_id"}
                    )
                    if not obj["query"] or not obj["answer"]:
                        raise ValueError("invalid record")
                    print(json.dumps(obj, ensure_ascii=False), file=f)
        f.flush()
        authorized(Path(f.name), digest)
        os.link(f.name, DEST)


def prepare(fetch, lock, info):
    assets = read(ASSETS)

    def code(file, digest):
        return fetch.get(
            LOCAL / "browsecomp_plus" / file,
            digest,
            github("texttron/BrowseComp-Plus", assets["code_revision"], file),
        )

    for k, m in lock["code"].items():
        code(k, m["sha256"])
    script = code(TRANSFORM, assets["transform_sha256"])
    paths = fetch.hub(assets["questions"])
    ids = [str(r["query_id"]) for path in paths for r in columns(path, ["query_id"])]
    digest = info["decrypted_sha256"]
    if DEST.exists():
        authorized(DEST, digest)
    else:
        transform(script, paths, digest)
    return draw({"all": ids}, info)


def runtime(fetch, lock):
    assets = read(ASSETS)
    for key in ("corpus", "index"):
        fetch.hub(assets[key])
    for file, digest in lock["search_code"].items():
        file = "searcher/" + file
        fetch.get(
            LOCAL / "browsecomp_plus" / file,
            digest,
            github("texttron/BrowseComp-Plus", assets["code_revision"], file),
        )
