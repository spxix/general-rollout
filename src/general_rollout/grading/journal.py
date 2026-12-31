"""Check original journals on the analysis host without copying their contents."""

import inspect
import json
import shlex
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

from general_rollout.abra import analysis_host, collect
from general_rollout.engine.files import encoded, freeze, read, sha

from . import reader

REVIEW = """
import traceback
for item in json.load(sys.stdin):
    try:
        output = review(*source_rows(item, join_sessions))
    except Exception as exc:
        output = dict(error=type(exc).__name__, lines=[f.lineno for f in traceback.extract_tb(exc.__traceback__)])
    print(json.dumps(output))
"""


@lru_cache
def program():
    # Use the same session rotation rules as the archive collector.
    return "import sys\n" + "\n".join(
        inspect.getsource(part)
        for part in (reader, collect.require, collect.sha, collect.join_sessions)
    )


def version():
    return sha((program() + REVIEW).encode())


def execute(script, payload, timeout):
    return analysis_host.ssh(
        "umask 077; python3 -ISB -c " + shlex.quote(program() + "\n" + script),
        encoded(payload),
        timeout=timeout,
    )


def run(items):
    reply = execute(REVIEW, items, timeout=1800)
    results = [json.loads(line) for line in reply.splitlines()]
    if len(results) != len(items):
        raise ValueError("partial response")
    return results


def verify(sources, cache):
    v = version()
    paths = {k: cache / (sha(encoded([v, s])) + ".json") for k, s in sources.items()}
    pending = [k for k, p in paths.items() if not p.exists()]

    def chunk(keys):
        for k, value in zip(keys, run([sources[k] for k in keys]), strict=True):
            if "error" in value:
                raise ValueError(
                    "journal",
                    sha(encoded(sources[k]))[:12],
                    value["error"],
                    value["lines"],
                )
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
