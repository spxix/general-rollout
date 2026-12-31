import json
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from general_rollout.abra import collect
from general_rollout.engine import archive, recovery
from general_rollout.engine.files import sha
from general_rollout.grading import journal, reader


class TraceValidation(unittest.TestCase):
    def setUp(self):
        self.first = dict(
            role="assistant",
            stopReason="error",
            interrupted_stream=True,
            usage={"totalTokens": 0},
            content=[dict(type="toolCall", id="call", name="search")],
        )
        self.retry = dict(role="assistant", stopReason="stop", content=[])
        self.result = dict(role="toolResult", toolCallId="call", toolName="search")

    def validate(self, *messages):
        session = dict(
            id="primary",
            parent=None,
            sha256="a" * 64,
            contexts=[{"hash": "test"}],
            requests=[{"context": "test"}],
            messages=list(messages),
        )
        collect.validate(dict(sessions=[session], events={"journal": "b" * 64}))

    def test_only_discard_partial_calls_before_a_retry(self):
        self.validate(self.first, self.retry)
        self.validate(self.first, self.result, self.retry)
        for changes in (
            dict(interrupted_stream=False),
            dict(stopReason="toolUse"),
            dict(usage={}),
            dict(usage={"totalTokens": 1}),
        ):
            with self.assertRaises(ValueError):
                self.validate(self.first | changes, self.retry)
        with self.assertRaises(ValueError):
            self.validate(self.first)
        with self.assertRaises(ValueError):
            self.validate(self.first, self.retry, self.result)
        with self.assertRaises(ValueError):
            self.validate(self.first, self.first, self.retry)

    def test_reverification_requires_unchanged_source_and_cannot_regress(self):
        ref = dict(verified=False, session="session", sources={"journal": "original"})
        checked = dict(ref, verified=True)
        self.assertTrue(archive.same_source(ref, checked))
        self.assertTrue(archive.same_source(checked, checked))
        self.assertFalse(archive.same_source(checked, ref))
        self.assertFalse(
            archive.same_source(ref, dict(checked, sources={"journal": "different"}))
        )
        self.assertFalse(archive.same_source(ref, dict(checked, session="different")))

    def test_isolated_journal_review_and_interruption(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()

            def fixture(path, rows):
                path = root / path
                path.parent.mkdir(parents=True)
                data = b"".join(json.dumps(row).encode() + b"\n" for row in rows)
                path.write_bytes(data)
                return {path.name: sha(data)}

            context = dict(messages=[dict(role="user", content="fixture")], tools=[])
            context["hash"] = reader.fingerprint(context)
            source = dict(
                verified=True,
                session=root.name,
                path=str(root),
                task="test",
                sources=fixture(
                    "state/log.jsonl",
                    [
                        dict(type="session", id="root"),
                        dict(customType="abra.context", data=context),
                        dict(customType="abra.request"),
                        dict(customType="abra.response", data={}),
                        dict(
                            message=dict(
                                role="assistant",
                                stopReason="error",
                                errorMessage="terminated",
                                content=[],
                            )
                        ),
                    ],
                ),
                events=fixture(
                    ".puck/journal/log.jsonl",
                    [
                        dict(event=dict(type="run.failed", runId="test")),
                        dict(event=dict(type="answer", runId="other")),
                    ],
                ),
            )

            def local(command, payload, timeout):
                args = shlex.split(command.split("; ", 1)[1])
                return subprocess.check_output(
                    [sys.executable, *args[1:]],
                    input=payload,
                    timeout=timeout,
                    cwd=root,
                    env={"HOME": folder},
                )

            with patch.object(journal.analysis_host, "ssh", side_effect=local) as ssh:
                cache = root / "cache"
                rows = dict(journal.verify({0: source}, cache))
                self.assertEqual(rows[0]["delivery"], ["run.failed"])
                self.assertEqual(rows[0]["trace"]["turns"], 1)
                self.assertEqual(
                    set(rows[0]),
                    {
                        "trace",
                        "delivery",
                        "projection_sha256",
                        "version",
                        "source_sha256",
                    },
                )
                self.assertEqual(dict(journal.verify({0: source}, cache)), rows)
                ssh.assert_called_once()
                self.assertTrue(recovery.verified_interruption(source))
                (root / "state/log.jsonl").write_text("{}")
                with self.assertRaises(ValueError):
                    dict(journal.verify({0: source}, root / "fresh"))
