from collections import defaultdict
from pathlib import Path

from general_rollout.data.environments import validator
from general_rollout.data.fetch import columns
from general_rollout.data.selection import draw
from general_rollout.engine.files import read


def prepare(fetch, lock, info):
    validator(fetch, lock["kind"])
    groups = defaultdict(list)
    subjects = {}
    for path in fetch.hub(lock):
        for row in columns(path, ["id", "subject"]):
            subjects[str(row["id"])] = row["subject"]
    for path in fetch.hub(read(Path(__file__).with_name("standard.json"))):
        for row in columns(path, ["id", "subject"]):
            cid = str(row["id"])
            if subjects[cid] != row["subject"]:
                raise ValueError("invalid mapping")
            groups[row["subject"]].append(cid)
    if set(subjects) != set(i for ids in groups.values() for i in ids):
        raise ValueError("incomplete mapping")
    chosen = set(draw(groups, info))
    return [cid for cid in subjects if cid in chosen]
