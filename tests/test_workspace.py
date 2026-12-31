"""The file service is simulated here. No account, platform call or model required."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

from general_rollout.abra import platform, workspace
from general_rollout.engine import archive
from general_rollout.engine.errors import RolloutError
from general_rollout.engine.files import encoded, sha

SID = "ses_" + "0" * 26


class Workspace(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.spec = dict(
            instance_id="n",
            prompt_sha256=sha(b"test"),
            mode="verify",
            execution_env="dind",
        )
        self.request = dict(
            sessionId=SID,
            taskId="run_x",
            executionId="exe_one",
            runId="batch",
            root=str(self.root),
            spec=self.spec,
            files={},
        )
        self.logs = b"long test output\0" * 4096
        self.receipt = dict(
            self.spec, status="finished", verifier_files={"test.log": sha(self.logs)}
        )
        self.files = {
            "test.log": self.logs,
            "sandbox_receipt.json": encoded(self.receipt),
        }
        self.downloads = []
        self.uid = 1001

    def api(self, path):
        u = urlsplit(path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        self.assertTrue(u.path.startswith(f"sessions/{SID}/workspace/"))
        self.assertEqual(q["root"], "session")
        p = q.get("path", "")
        if u.path.endswith("/file"):
            self.assertEqual(q["mode"], "download")
            name = Path(p).name
            self.downloads.append(name)
            return self.files[name]
        self.assertEqual(q["depth"], "1")
        if p == "":
            return encoded(dict(entries=[dict(name=".attempts", type="dir")]))
        if p == ".attempts":
            return encoded(dict(entries=[dict(name="exe_one", type="dir")]))
        if p == ".attempts/exe_one":
            return encoded(dict(entries=[dict(name="work", type="dir")]))
        self.assertEqual(p, ".attempts/exe_one/work/outputs")
        page = q.get("after")
        if page:
            self.assertEqual(page, "page +/=")
        name = "test.log" if page else "sandbox_receipt.json"
        return encoded(
            dict(
                entries=[
                    dict(
                        name=name,
                        type="file",
                        size=len(self.files[name]),
                        uid=self.uid,
                        gid=1001,
                    )
                ],
                truncated=not page,
                nextAfter=None if page else "page +/=",
            )
        )

    def test_download_resume_audit_and_cache(self):
        def interrupt(path):
            if "test.log" in path:
                raise RolloutError("transport", "poll", status=503)
            return self.api(path)

        with patch.object(platform, "download", side_effect=interrupt):
            with self.assertRaises(RolloutError):
                archive.fetch(self.request)
        with patch.object(platform, "download", side_effect=self.api):
            result = archive.fetch(self.request)
        self.assertEqual(self.downloads, ["sandbox_receipt.json", "test.log"])
        self.assertEqual(result["owners"]["test.log"], [1001, 1001])
        self.assertEqual(result["receipt"], self.receipt)
        with patch.object(platform, "download", side_effect=AssertionError):
            self.assertEqual(result, archive.fetch(self.request))
            with self.assertRaises(ValueError):
                archive.fetch(dict(self.request, taskId="run_other"))
            for f in self.root.rglob("*"):
                self.assertEqual(
                    f.stat().st_mode & 0o777, 0o700 if f.is_dir() else 0o600
                )
            (log,) = self.root.rglob("test.log")
            log.write_bytes(b"changed")
            with self.assertRaises(ValueError):
                archive.fetch(self.request)

    def test_missing_metadata_and_bad_pages(self):
        self.uid = None
        with patch.object(platform, "download", side_effect=self.api):
            with self.assertRaises(workspace.MissingMetadata):
                archive.fetch(self.request)
        self.assertFalse((self.root / SID / "snapshot.json").exists())
        for page in [
            dict(entries=[dict(name="../bad")]),
            dict(entries=[], truncated=True),
            dict(entries=[], nextAfter="same"),
        ]:
            with patch.object(platform, "get", return_value=page):
                with self.assertRaises(ValueError):
                    workspace.directory(SID)
        with self.assertRaises(ValueError):
            workspace.checked(b"short", dict(size=54))

    def test_bounded_retry_and_no_auth_redirect(self):
        conn = Mock()

        def response(status):
            r = Mock(status=status)
            r.read.return_value = b"{}"
            r.getheader.return_value = "2"
            return r

        with (
            patch.object(platform._local, "connection", conn, create=True),
            patch.object(platform.time, "sleep") as delay,
        ):
            conn.getresponse.side_effect = [response(429), response(503), response(200)]
            self.assertEqual(platform._request("/path", {"bearerToken": "test"}), b"{}")
            self.assertEqual(conn.request.call_count, 3)
            self.assertEqual(delay.call_count, 2)
            self.assertEqual(
                conn.request.call_args.kwargs["headers"],
                {"Authorization": "Bearer test"},
            )
            conn.getresponse.side_effect = [response(404)]
            with self.assertRaises(RolloutError):
                platform._request("/path", {"cookie": "test"})
            self.assertEqual(conn.request.call_count, 4)

    def test_solve_journals_and_events(self):
        spec = dict(self.spec, mode="solve", execution_env="local")
        state = [
            dict(type="session", id="main"),
            dict(
                timestamp="2026-12-01T01:00:00Z",
                message=dict(
                    role="assistant",
                    content=[dict(type="text", text="final")],
                    stopReason="stop",
                ),
            ),
        ]
        raw = {
            "state/main.jsonl": b"".join(json.dumps(r).encode() + b"\n" for r in state),
            ".puck/journal/events.jsonl": json.dumps(
                dict(
                    event=dict(
                        runId="run_x",
                        type="answer",
                        data=dict(text="final", status="ready"),
                    )
                )
            ).encode(),
            "work/outputs/sandbox_receipt.json": encoded(
                dict(spec, status="finished", answer_finished_ms=20)
            ),
        }

        def directory(sid, path=""):
            if not path:
                return {"state": {"type": "dir"}}
            return {
                Path(k).name: dict(type="file", size=len(v))
                for k, v in raw.items()
                if str(Path(k).parent) == path
            }

        req = dict(self.request, spec=spec, executionId=None)
        with (
            patch.object(workspace, "directory", side_effect=directory),
            patch.object(
                workspace, "download", side_effect=lambda sid, path: raw[path]
            ),
        ):
            result = archive.fetch(req)
        self.assertTrue(result["ready_matches"])
        self.assertEqual(result["answer_sha256"], sha(b"final"))
        self.assertNotIn("answer", result)
        self.assertEqual(archive.fetch(dict(req, read_answer=True))["answer"], "final")
