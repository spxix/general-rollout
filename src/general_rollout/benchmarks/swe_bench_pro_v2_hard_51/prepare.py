from general_rollout.data.fetch import github
from general_rollout.data.snapshot import select
from general_rollout.engine.files import sha


def prepare(fetch, lock, info):
    def url(path):
        return github(lock["repo"], lock["revision"], "v2/" + path)

    name = "hard51_ids.txt"
    ids = (
        fetch.get(fetch.raw / name, lock["list_sha256"], url(name))
        .read_text()
        .splitlines()
    )
    if {sha(cid.encode()) for cid in ids} != lock["cases"].keys():
        raise ValueError("HARD-51 membership drift")
    chosen = select(ids, info)
    tasks = []
    for cid in chosen:
        key = sha(cid.encode())
        if headers := lock["cases"][key].get("node_headers"):
            tasks.append(
                (
                    fetch.raw / key / "node-v18.20.8-headers.tar.gz",
                    headers["sha256"],
                    headers["url"],
                )
            )
        for file, digest in lock["cases"][key]["files"].items():
            tasks.append((fetch.raw / key / file, digest, url(f"tasks/{cid}/{file}")))
    fetch.many(tasks)
    return chosen
