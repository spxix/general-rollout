def prepare(fetch, lock, info):
    fetch.hub(lock)
    return [f"lcr-{n:03}" for n in range(1, info["count"] + 1)]
