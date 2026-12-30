from general_rollout.data.environments import math


def prepare(fetch, lock, info):
    fetch.published(lock)
    math(fetch)
    return [str(n) for n in range(1, info["count"] + 1)]
