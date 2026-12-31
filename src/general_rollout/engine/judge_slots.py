"""Share one batch's judge slots across current and archived answers."""

import fcntl
import json
import time
import uuid
from contextlib import contextmanager

from general_rollout.abra.abra import provider, require
from general_rollout.paths import SetupError

from .files import freeze
from .quota import QuotaPaused


def checked_provider(cfg, pool):
    try:
        return provider(cfg)
    except (ValueError, SetupError):
        freeze(pool / "identity-error", True)
        raise


def waiting(pool):
    for path in pool.glob("waiting-*.ready"):
        with path.open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return True
            path.unlink(missing_ok=True)
    return False


@contextmanager
def slot(pool, cfg, archived=False):
    pool.mkdir(mode=0o700, exist_ok=True, parents=True)
    freeze(pool / "identity.json", cfg)
    n = cfg["shared_workers"]
    require(type(n) is int and n > 0)
    marker = pool / ("waiting-" + uuid.uuid4().hex + ".ready")
    ticket = None
    if not archived:
        temp = marker.with_suffix(".tmp")
        ticket = temp.open("x")
        fcntl.flock(ticket, fcntl.LOCK_EX)
        temp.rename(marker)
    try:
        while True:
            if (pool / "identity-error").exists():
                raise QuotaPaused("judge identity")
            if not archived or not waiting(pool):
                for i in range(n):
                    with (pool / str(i)).open("a") as lock:
                        try:
                            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        except BlockingIOError:
                            continue
                        marker.unlink(missing_ok=True)
                        started = time.time_ns()
                        try:
                            yield checked_provider(cfg, pool)
                        finally:
                            with (pool / "usage.jsonl").open("ab") as out:
                                out.write(
                                    (
                                        json.dumps(
                                            [i, archived, started, time.time_ns()]
                                        )
                                        + "\n"
                                    ).encode()
                                )
                        return
            time.sleep(0.3)
    finally:
        if ticket:
            ticket.close()
            marker.unlink(missing_ok=True)
