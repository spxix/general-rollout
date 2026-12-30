"""Reproduce publisher order and verify frozen subset membership separately."""

import random

from general_rollout.engine.files import encoded, sha


def draw(groups, info):
    rule = info["sample"]
    if len(groups) != rule["strata"] or sum(map(len, groups.values())) != info["count"]:
        raise ValueError("strata drift")
    rng = random.Random(rule["seed"])
    ids = [
        i
        for k in sorted(groups)
        for i in rng.sample(sorted(groups[k]), rule["count"] // rule["strata"])
    ]
    if len(set(ids)) != rule["count"] or sha(encoded(ids)) != rule["sha256"]:
        raise ValueError("subset drift")
    return ids
