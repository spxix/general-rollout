"""Separate queues so slow submissions and grading cannot hold up retrieval."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager

LOCAL_GRADERS = 16


@contextmanager
def pools(config):
    with ExitStack() as stack:
        workers = {
            name: stack.enter_context(
                ThreadPoolExecutor(max_workers=count, thread_name_prefix=name)
            )
            for name, count in dict(
                submit=4,
                archive=16,
                fast_grade=LOCAL_GRADERS,
            ).items()
            if count is not None
        }

        def resize(count):
            previous = workers.pop("judge", None)
            if previous:
                # The controller counts running work across both generations.
                previous.shutdown(wait=False)
            if count is not None:
                workers["judge"] = stack.enter_context(
                    ThreadPoolExecutor(max_workers=count, thread_name_prefix="judge")
                )

        resize(config["judge_slots"])
        yield workers, resize
