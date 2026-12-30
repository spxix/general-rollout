from collections import defaultdict

from general_rollout.data.environments import setup
from general_rollout.data.fetch import github
from general_rollout.data.selection import draw
from general_rollout.paths import RAW


def prepare(fetch, lock, info):
    setup("automation", fetch.offline)
    fetch.many(
        (
            RAW / "automation" / file,
            oid,
            github("zapier/AutomationBench", lock["revision"], file),
        )
        for file, oid in lock["git_blobs"].items()
    )
    groups = defaultdict(list)
    for cid in lock["tasks"]:
        groups[cid.split("-")[0]].append(cid)
    return draw(groups, info)
