"""Re-parse hash-verified journals from the private local batch archive."""

import inspect
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

from general_rollout.abra import collect
from general_rollout.engine.files import encoded, freeze, read, sha

from . import reader


@lru_cache
def version():
    return sha(
        (inspect.getsource(reader) + inspect.getsource(collect.join_sessions)).encode()
    )


def rows(source):
    return reader.source_rows(source, collect.join_sessions)


def verify(sources, cache):
    v = version()
    paths = {k: cache / (sha(encoded([v, s])) + ".json") for k, s in sources.items()}
    pending = [k for k, p in paths.items() if not p.exists()]

    def chunk(keys):
        for k in keys:
            value = reader.review(*rows(sources[k]))
            freeze(
                paths[k],
                dict(**value, version=v, source_sha256=sha(encoded(sources[k]))),
            )

    with ThreadPoolExecutor(3) as pool:
        list(pool.map(chunk, (pending[i : i + 40] for i in range(0, len(pending), 40))))
    for k, p in paths.items():
        item = read(p)
        if item["version"] != v or item["source_sha256"] != sha(encoded(sources[k])):
            raise ValueError("journal drift")
        yield k, item
