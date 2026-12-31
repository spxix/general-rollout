import tarfile

from general_rollout.paths import RAW


def prepare(fetch, lock, info):
    members = {
        f"tasks/{cid}/{file}": (fetch.raw / cid / file, h)
        for cid, case in lock["cases"].items()
        for file, h in case["files"].items()
    }
    if all(
        p.exists()
        or fetch.source
        and (fetch.source / ".data/raw" / p.relative_to(RAW)).exists()
        for p, _ in members.values()
    ):
        fetch.many(members.values())
    else:
        url = f"https://codeload.github.com/{lock['repo']}/tar.gz/{lock['revision']}"
        archive = fetch.get(fetch.raw / "source.tar.gz", lock["archive_sha256"], url)
        with tarfile.open(archive) as tar:
            for entry in tar:
                name = entry.name.partition("/")[2]
                if name not in members:
                    continue
                if not entry.isfile():
                    raise ValueError("invalid member")
                with tar.extractfile(entry) as stream:
                    fetch.get(*members.pop(name), origin=stream)
        if members:
            raise ValueError("incomplete archive")
    return list(lock["cases"])
