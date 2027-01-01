"""NeMo science questions with one persistent interpreter per isolated guest."""

import json
from functools import partial
from pathlib import Path

from general_rollout.engine.files import encoded, sha

from .._collection import selected_pool
from ..nemotron_rl_science_v1_so_openq_no_tools import adapter as science

judge_payload = partial(science.judge_payload, dataset=__package__.split(".")[-1])
verdict = partial(science.verdict, dataset=__package__.split(".")[-1])

backend = "dind"
allow_internet = False
tools = ["stateful_python_code_exec"]


def material(row):
    (tool,) = row["tools"]
    if (
        tool["type"] != "function"
        or tool["name"] != tools[0]
        or tool["parameters"]["required"] != ["code"]
    ):
        raise ValueError("unexpected science tool")
    if row.get("system_prompt"):
        raise ValueError("unexpected science system prompt")
    # Explicit empty attachment suppresses the default Pi system prompt.
    files = {
        "instruction.md": row["prompt"].encode(),
        "system_prompt.md": b"",
        "tools.json": encoded([tool]),
        "bridge.py": Path(__file__).with_name("bridge.py").read_bytes(),
    }
    invoke = "python3 /tmp/abra-guest/bridge.py"
    guest = dict(
        mounts={
            "bridge.py": dict(
                name="bridge.py", mode="400", sha256=sha(files["bridge.py"])
            )
        },
        exports={},
        custom_tools=dict(
            file="tools.json",
            sha256=sha(files["tools.json"]),
            init=invoke + " init",
            invoke=invoke,
        ),
    )
    spec = dict(
        artifact_mode="final_message",
        tools=[],
        timeout_sec=10800,
        guest=guest,
        system_prompt_sha256=sha(files["system_prompt.md"]),
    )
    return files, spec, encoded(dict(row["reference"], question=row["prompt"]))


def prepare(src, lock, wanted=None):
    stream = selected_pool(lock["pool"], lock, wanted)
    for row in map(json.loads, stream):
        if wanted is None or row["id"] in wanted:
            yield row["id"], material(row)
