def prepare(fetch, lock, info):
    fetch.published(lock)
    return [f"hle-diamond-{n:04}" for n in range(1, info["count"] + 1)]
