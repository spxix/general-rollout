"""Pack the offline CPU dependencies with hidden tests, never with the shell."""

import ast
import base64
import io
import shlex
import zipfile
from pathlib import Path

from general_rollout.engine.files import sha
from general_rollout.engine.transport import pack_verification_files
from general_rollout.paths import RAW


def needs_torch(tests):
    try:
        code = ast.parse(base64.b64decode(tests["test_outputs.py"], validate=True))
    except SyntaxError:
        # pytest in the pinned image owns syntax/collection failures.
        return False
    for node in ast.walk(code):
        if isinstance(node, ast.Import):
            if any(item.name.split(".")[0] == "torch" for item in node.names):
                return True
        if (
            isinstance(node, ast.ImportFrom)
            and (node.module or "").split(".")[0] == "torch"
        ):
            return True
    return False


def install():
    """Run as verifier before loading any candidate code."""
    import io
    import zipfile
    from pathlib import Path

    root = Path("/tests")
    target = root / "cpu"
    target.mkdir(mode=0o755)
    with zipfile.ZipFile(root / "verification.zip") as archive:
        for name in archive.namelist():
            if name.endswith(".whl"):
                with zipfile.ZipFile(io.BytesIO(archive.read(name))) as wheel:
                    wheel.extractall(target)
            else:
                archive.extract(name, root)
    for path in (target, *target.rglob("*")):
        path.chmod(0o755 if path.is_dir() else 0o644)


def pack(private, post, lock):
    import inspect

    payload = io.BytesIO()
    with zipfile.ZipFile(payload, "w") as archive:
        for k, v in private.items():
            name = Path(post["files"][k]["path"]).name
            archive.writestr(zipfile.ZipInfo(name), v)
        for name, desc in lock["assets"].items():
            if name.startswith("cpu/"):
                raw = (RAW / lock["dataset_id"] / name).read_bytes()
                if sha(raw) != desc["sha256"]:
                    raise ValueError("CPU dependency drift")
                archive.writestr(zipfile.ZipInfo(Path(name).name), raw)
    blob = payload.getvalue()
    script = inspect.getsource(install) + "\ninstall()"
    entry = dict(path="/tests/verification.zip", sha256=sha(blob))
    spec = dict(
        post,
        command="python3 -IB -c " + shlex.quote(script) + " && " + post["command"],
        files={"verification.zip": entry},
    )
    # The prompt, invoker, guest initialization and task specification use six
    # of the ten attachment slots. The remaining four fit the pinned CPU wheels.
    return pack_verification_files(
        {"verification.zip": blob}, spec, part_size=45 * 1024**2
    )
