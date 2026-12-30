from pathlib import Path

from general_rollout.data.fetch import github, hf
from general_rollout.paths import RAW


def prepare(fetch, lock, info):
    dest = RAW / "office"
    fetch.get(
        dest / "table.csv",
        lock["files"]["officeqa_pro.csv"],
        hf("databricks/officeqa", lock["revision"], "officeqa_pro.csv"),
    )
    fetch.get(
        dest / "reward.py",
        lock["grader_sha256"],
        github("databricks/officeqa", lock["grader_revision"], "reward.py"),
    )
    return [f"office-{n}" for n in range(1, info["count"] + 1)]


def runtime(fetch, lock):
    jobs = [
        (
            RAW / "office/corpus" / Path(n).name,
            h,
            hf("databricks/officeqa", lock["revision"], n),
        )
        for n, h in lock["files"].items()
        if n.endswith(".txt")
    ]
    if len({j[0] for j in jobs}) != 697:
        raise ValueError("corpus inventory")
    fetch.many(jobs)
