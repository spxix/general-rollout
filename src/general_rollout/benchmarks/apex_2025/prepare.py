from general_rollout.data.environments import math

from .adapter import case_id


def prepare(fetch, lock, info):
    fetch.published(lock)
    math(fetch)
    return [case_id("apex", n) for n in range(1, info["count"] + 1)]
