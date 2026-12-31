from general_rollout.data.environments import validator


def prepare(fetch, lock, info):
    validator(fetch, lock["kind"])
    fetch.hub(lock)
    return [f"if-{n:03}" for n in range(1, info["count"] + 1)]
