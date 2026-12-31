"""Import a pinned file from an explicit snapshot or fetch it from its publisher."""

import hashlib
import os
import shutil
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

from general_rollout import config
from general_rollout.paths import DATA, LOCAL, RAW, SetupError, secure


def fingerprint(p, git=False):
    with p.open("rb") as stream:
        if not git:
            return hashlib.file_digest(stream, "sha256").hexdigest()
        h = hashlib.sha1(f"blob {p.stat().st_size}\0".encode())
        for block in iter(lambda: stream.read(1024**2), b""):
            h.update(block)
        return h.hexdigest()


def authorized(p, expected):
    if p.is_symlink() or not p.is_file() or p.stat().st_mode & 0o777 != 0o600:
        raise SetupError("缓存须为 0600 普通文件")
    if fingerprint(p, len(expected) == 40) != expected:
        raise SetupError("缓存摘要不符，请隔离损坏文件后重新准备")


def github(repo, rev, file):
    return f"https://raw.githubusercontent.com/{repo}/{rev}/{quote(file)}"


def hf(repo, rev, file):
    return f"https://huggingface.co/datasets/{repo}/resolve/{rev}/{quote(file)}"


class Fetch:
    def __init__(self, source=None, offline=False, *, raw=RAW):
        self.raw = raw
        self.source = Path(source).resolve() if source else None
        self.offline = offline

    def get(self, dest, expected, url=None, *, origin=None):
        dest = Path(dest)
        root = DATA if dest.is_relative_to(DATA) else LOCAL
        rel = dest.relative_to(root)
        if ".." in rel.parts:
            raise ValueError("unsafe source")
        secure(dest.parent)
        key = f"{root.name}/{rel.as_posix()}"
        if dest.exists():
            try:
                authorized(dest, expected)
            except SetupError as exc:
                raise SetupError(f"{key} 校验失败，{exc}") from None
            return dest
        source = self.source / key if self.source else None
        if source and not source.resolve().is_relative_to(self.source):
            raise SetupError("导入路径越界")
        with tempfile.NamedTemporaryFile(dir=dest.parent) as tmp:
            if source and source.is_file():
                with source.open("rb") as src:
                    shutil.copyfileobj(src, tmp, 1024**2)
            elif origin is not None:
                shutil.copyfileobj(origin, tmp, 1024**2)
            elif self.offline or not url:
                raise SetupError(f"缺少授权文件 {key}")
            else:
                self.download(url, tmp, key)
            tmp.flush()
            try:
                authorized(Path(tmp.name), expected)
            except SetupError:
                raise SetupError(f"导入或下载的文件与版本清单不符 {key}") from None
            try:
                os.link(tmp.name, dest)
            except FileExistsError:
                authorized(dest, expected)
        return dest

    def download(self, url, tmp, key):
        import requests
        from requests.adapters import HTTPAdapter
        from urllib3.util.retry import Retry

        headers = {}
        if url.startswith("https://huggingface.co/") and config.CONFIG.exists():
            data = config.load()["data"]
            if data.get("hf_token"):
                headers["Authorization"] = "Bearer " + config.required(data, "hf_token")
        try:
            with requests.Session() as client:
                client.mount(
                    "https://",
                    HTTPAdapter(
                        max_retries=Retry(
                            total=3,
                            backoff_factor=1,
                            status_forcelist=[429, 500, 502, 503, 504],
                        )
                    ),
                )
                with client.get(
                    url, headers=headers, stream=True, timeout=(20, 150)
                ) as response:
                    if response.status_code != 200:
                        raise SetupError(
                            f"下载失败 HTTP {response.status_code}，请核对授权或导入 {key}"
                        )
                    for block in response.iter_content(1024**2):
                        tmp.write(block)
        except requests.RequestException:
            raise SetupError(f"下载失败，请核对网络或导入 {key}") from None

    def many(self, jobs):
        with ThreadPoolExecutor(5) as pool:
            return list(pool.map(lambda args: self.get(*args), jobs))

    def hub(self, lock):
        repo, rev = lock["repo"], lock["revision"]
        return self.many(
            (self.raw / repo / n, h, hf(repo, rev, n))
            for n, h in sorted(lock["files"].items())
        )

    def published(self, lock):
        jobs = []
        for n, x in lock.items():
            make = github if n.endswith((".py", ".yaml")) else hf
            jobs.append(
                (self.raw / n, x["sha256"], make(x["source"], x["revision"], x["path"]))
            )
        return self.many(jobs)


def columns(path, keys):
    import pyarrow.parquet as pq

    for batch in pq.ParquetFile(path).iter_batches(
        columns=keys, batch_size=128, use_threads=False
    ):
        yield from batch.to_pylist()
