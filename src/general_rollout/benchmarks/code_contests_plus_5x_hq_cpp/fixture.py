"""Resolve a publisher shard on the analysis host. Emit only the requested tests."""

import concurrent.futures
import fcntl
import gzip
import hashlib
import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path


def valid(path, key):
    if not path.exists():
        return False
    if path.is_symlink() or not path.is_file() or path.stat().st_mode & 0o777 != 0o600:
        raise ValueError("unsafe cache")
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == key


def download(path, key, source):
    size = source["bytes"]
    block = 16 * 1024**2
    temporary = path.with_suffix(".partial")
    if temporary.exists() and (
        temporary.is_symlink() or temporary.stat().st_mode & 0o777 != 0o600
    ):
        raise ValueError("unsafe partial file")
    with temporary.open("wb") as out:
        out.truncate(size)

        def fetch(start):
            end = min(size, start + block)
            for attempt in range(5):
                try:
                    req = urllib.request.Request(
                        source["url"],
                        headers={
                            "Range": f"bytes={start}-{end - 1}",
                            "Accept-Encoding": "identity",
                        },
                    )
                    with urllib.request.urlopen(req, timeout=90) as response:
                        if (
                            response.status != 206
                            or response.headers.get("Content-Range")
                            != f"bytes {start}-{end - 1}/{size}"
                        ):
                            raise ValueError("invalid range")
                        data = response.read(end - start + 1)
                    if len(data) != end - start or os.pwrite(
                        out.fileno(), data, start
                    ) != len(data):
                        raise ValueError("short block")
                    return
                except Exception:
                    if attempt == 4:
                        raise
                    time.sleep(2**attempt)

        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(fetch, range(0, size, block)))
    if not valid(temporary, key):
        raise ValueError("shard checksum mismatch")
    os.replace(temporary, path)


def extract(source, ref):
    import pyarrow.parquet as pq

    key = ref["shard"]
    if not re.fullmatch("[0-9a-f]{64}", key):
        raise ValueError("invalid shard key")
    folder = Path.home() / ".data/raw/code_contests_plus_5x_hq_cpp"
    folder.mkdir(parents=True, exist_ok=True)
    if folder != folder.resolve() or any(
        p.stat().st_mode & 0o077 or (p / ".git").exists()
        for p in [folder, *list(folder.parents)[:2]]
    ):
        raise ValueError("unsafe cache root")
    path = folder / key
    with path.with_suffix(".lock").open("ab") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not valid(path, key):
            if path.exists():
                raise ValueError("corrupt shard")
            download(path, key, source)
        table = pq.ParquetFile(path, pre_buffer=False, buffer_size=4 * 1024**2)
        columns = ["test_cases", "checker", "time_limit", "memory_limit"]
        for i, batch in enumerate(
            table.iter_batches(batch_size=1, columns=columns, use_threads=False)
        ):
            if i == ref["row"]:
                row = batch.to_pylist()[0]
                if (
                    not row["test_cases"]
                    or hashlib.sha256(row["checker"].encode()).hexdigest()
                    != ref["checker_sha256"]
                ):
                    raise ValueError("publisher row mismatch")
                return gzip.compress(
                    json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode(),
                    mtime=0,
                )
    raise ValueError("missing publisher row")


if __name__ == "__main__":
    os.umask(0o077)
    sys.stdout.buffer.write(extract(*json.load(sys.stdin)))
