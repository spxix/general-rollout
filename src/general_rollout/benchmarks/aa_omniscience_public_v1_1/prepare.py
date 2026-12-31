def prepare(fetch, lock, info):
    fetch.published(lock)
    return [f"aa-{n:04}" for n in range(1, info["count"] + 1)]
