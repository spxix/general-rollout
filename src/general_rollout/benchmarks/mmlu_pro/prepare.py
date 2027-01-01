from general_rollout.data.snapshot import select, setup


def prepare(fetch, lock, info):
    import pyarrow.parquet as pq

    setup(fetch, lock)
    table = pq.read_table(fetch.raw / "test.parquet", columns=["question_id"])
    return select([str(cid) for cid in table["question_id"].to_pylist()], info)
