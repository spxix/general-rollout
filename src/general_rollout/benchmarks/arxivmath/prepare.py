from general_rollout.data.environments import math
from general_rollout.paths import RAW

from .adapter import case_id


def prepare(fetch, lock, info):
    import pyarrow.parquet as pq

    fetch.published(lock)
    math(fetch)
    ids = []
    for stem in ("arxiv", "arxiv_june"):
        size = pq.ParquetFile(RAW / (stem + ".parquet")).metadata.num_rows
        ids.extend(case_id(stem, i) for i in range(1, size + 1))
    return ids
