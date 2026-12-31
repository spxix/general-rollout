import hashlib
import os
import re
import subprocess
import tempfile
from pathlib import Path

from general_rollout import config
from general_rollout.paths import CONFIG

_settings = {}


def configure(config):
    global _settings
    _settings = dict(config.get("analysis", {}))


def sessions(config):
    root = config.get("analysis", {}).get("mount", "/mnt/agenticfs/eval-pre")
    parts = [config["tenant"], config["owner"]]
    if (
        not Path(root).is_absolute()
        or ".." in Path(root).parts
        or not all(re.fullmatch(r"[a-zA-Z0-9_-]+", v) for v in parts)
    ):
        raise ValueError("analysis identity")
    return str(Path(root, *parts, "sessions"))


def ssh(command, payload=b"", timeout=2400):
    host = _settings["host"]
    key = _settings["host_key"]
    user = _settings["user"]
    if config.analysis() != _settings:
        raise ValueError("analysis host changed")
    password = config.required(config.load()["analysis"], "password")
    if (
        not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.-]*", host)
        or not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_-]*", user)
        or "\n" in key
    ):
        raise ValueError("analysis configuration")
    control = Path("/tmp") / ("abra-ssh-" + str(os.getuid()))
    control.mkdir(mode=0o700, exist_ok=True)
    if (
        control.resolve() != control
        or control.stat().st_uid != os.getuid()
        or control.stat().st_mode & 0o077
    ):
        raise ValueError("unsafe SSH socket directory")
    socket = (
        control
        / hashlib.sha256(repr((host, key, user, str(CONFIG))).encode()).hexdigest()[:32]
    )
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
        raise RuntimeError(f"Analysis host command failed (exit {p.returncode})")
    return p.stdout
