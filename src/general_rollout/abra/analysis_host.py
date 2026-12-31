"""Run short, read-only Python programs at the authenticated Sessions mount."""

import atexit
import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

from general_rollout import config
from general_rollout.paths import SetupError

_bound = None
_control = None
_bind_lock = threading.Lock()

MOUNTS = """
import json, sys
from pathlib import Path
if sys.version_info < (3, 11):
    sys.exit(1)
env = None
paths = []
for line in (Path.home() / "MOUNTS.txt").read_text().splitlines():
    key, _, value = line.strip().partition(":")
    if key == "Environment":
        env = value.strip()
    if key == "Sessions" and env == "eval-pre":
        p = Path(value.strip())
        if p.is_absolute() and p.resolve() == p and p.is_dir():
            paths.append(str(p))
print(json.dumps(paths))
"""


def settings():
    cfg = config.analysis()
    if not (
        re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.-]*", cfg["host"])
        and re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_-]*", cfg["user"])
        and re.fullmatch(
            r"(?:ssh-(?:ed25519|rsa)|ecdsa-sha2-nistp(?:256|384|521)) [a-zA-Z0-9+/]+=*",
            cfg["host_key"],
        )
    ):
        raise SetupError("请核对 analysis 的主机、用户名和 SSH 主机公钥")
    return cfg


def resolve(owner):
    paths = json.loads(python(MOUNTS, timeout=45))
    matches = {
        Path(p)
        for p in paths
        if Path(p).is_absolute()
        and len(Path(p).parts) >= 4
        and Path(p).parts[-2:] == (owner, "sessions")
    }
    if len(matches) != 1:
        raise SetupError(
            "无法从分析机 MOUNTS.txt 唯一匹配当前 eval-pre 账号的 Sessions 目录"
        )
    path = matches.pop()
    public = settings()
    public.pop("password")
    result = dict(
        tenant=path.parents[1].name, analysis=dict(public, mount=str(path.parents[2]))
    )
    if sessions(dict(result, owner=owner)) != str(path):
        raise SetupError("分析机会话目录与当前账号不一致")
    return result


def check(c):
    identity = resolve(c["owner"])
    if any(c.get(k) != v for k, v in identity.items()):
        raise SetupError("当前分析机、挂载或租户与批次记录不符")


def sessions(config):
    root = config["analysis"]["mount"]
    parts = [config["tenant"], config["owner"]]
    if (
        not Path(root).is_absolute()
        or ".." in Path(root).parts
        or not all(re.fullmatch(r"[a-zA-Z0-9_-]+", v) for v in parts)
    ):
        raise ValueError("analysis identity")
    return str(Path(root, *parts, "sessions"))


def python(code, payload=b"", timeout=2400):
    return ssh("umask 077; python3 -ISB -c " + shlex.quote(code), payload, timeout)


def _close(control, login):
    try:
        subprocess.run(
            [
                "ssh",
                "-F",
                "/dev/null",
                "-S",
                control.name + "/mux",
                "-O",
                "exit",
                login,
            ],
            capture_output=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        pass
    control.cleanup()


def ssh(command, payload=b"", timeout=2400):
    global _bound, _control
    cfg = settings()
    if not shutil.which("ssh"):
        raise SetupError("请先安装 OpenSSH 客户端")
    host, key, user, password = (
        cfg[k] for k in ("host", "host_key", "user", "password")
    )
    with _bind_lock:
        if _bound is None:
            _control = tempfile.TemporaryDirectory(prefix="rollout-", dir="/tmp")
            atexit.register(_close, _control, f"{user}@{host}")
            _bound = cfg
    if cfg != _bound:
        raise SetupError("分析机配置已变更，请核对配置后重新启动")
    socket = Path(_control.name) / "mux"
    with (
        tempfile.TemporaryDirectory() as tmp,
        tempfile.TemporaryFile(dir="/dev/shm") as secret,
    ):
        secret.write(password.encode())
        secret.flush()
        known = Path(tmp) / "known_hosts"
        known.write_text(f"{host} {key}\n")
        helper = Path(tmp) / "askpass"
        helper.write_text('#!/bin/sh\nexec cat "$ABRA_SSH_KEY_FILE"\n')
        helper.chmod(0o700)
        env = {
            **os.environ,
            "SSH_ASKPASS": str(helper),
            "SSH_ASKPASS_REQUIRE": "force",
            "DISPLAY": ":0",
            "ABRA_SSH_KEY_FILE": f"/proc/{os.getpid()}/fd/{secret.fileno()}",
        }
        p = subprocess.run(
            [
                "ssh",
                "-T",
                "-F",
                "/dev/null",
                "-o",
                "IdentityAgent=none",
                "-o",
                "PreferredAuthentications=password,keyboard-interactive",
                "-o",
                "ControlMaster=auto",
                "-o",
                "ControlPersist=120",
                "-o",
                f"ControlPath={socket}",
                "-o",
                "GlobalKnownHostsFile=/dev/null",
                "-o",
                "StrictHostKeyChecking=yes",
                "-o",
                f"UserKnownHostsFile={known}",
                "-o",
                "ConnectTimeout=15",
                "-o",
                "ServerAliveInterval=30",
                "-o",
                "ServerAliveCountMax=3",
                "-o",
                "NumberOfPasswordPrompts=1",
                f"{user}@{host}",
                command,
            ],
            input=payload,
            capture_output=True,
            env=env,
            timeout=timeout,
        )
    if p.returncode:
        raise SetupError(
            f"分析机只读操作失败（退出码 {p.returncode}），请检查 SSH 配置、挂载与远端 Python"
        )
    return p.stdout
