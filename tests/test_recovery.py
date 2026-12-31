import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from general_rollout.engine import controller, ledger, recovery
from general_rollout.engine.files import freeze, read
from general_rollout.engine.progress import Progress


class InterruptedStream(unittest.TestCase):
    def delivered(
        self, content, *, reason="error", error="terminated", events=("run.failed",)
    ):
        rows = [
            {
                "message": {
                    "role": "assistant",
                    "content": content,
                    "stopReason": reason,
                    "errorMessage": error,
                }
            }
        ]
        return recovery.delivery_error(rows, [{"type": event} for event in events])

    def test_no_delivery_after_gateway_disconnect(self):
        partial = [{"type": "thinking", "thinking": "fixture"}]
        self.assertTrue(self.delivered(partial))
        self.assertTrue(self.delivered([], error="TypeError: terminated"))
        self.assertTrue(self.delivered([], error="stream interrupted"))
        for content in [
            None,
            "unknown",
            [None],
            partial + [{"type": "text", "text": "fixture"}],
            [{"type": "toolCall"}],
        ]:
            with self.subTest(content=content):
                self.assertFalse(self.delivered(content))
        for reason in ["stop", "length", "aborted", "content_filter"]:
            self.assertFalse(self.delivered(partial, reason=reason))
        for error in [
            "quota",
            "refusal",
            "context length",
            "content_filter",
            "terminated by user",
            "unknown",
        ]:
            self.assertFalse(self.delivered(partial, error=error))
        for events in [(), ("answer", "run.failed"), ("run.completed", "run.failed")]:
            self.assertFalse(self.delivered(partial, events=events))

    def test_verified_transport_never_reopens_first_answer_or_rule_zero(self):
        response = {
            "answer": "",
            "ready_matches": False,
            "receipt": {"stop_reason": "error"},
            "stops": [],
            "wire": [("abra.response", {"finish_reason": None})],
            "assistants": [{"stopReason": "error"}],
            "http_attempts": [{"call": 1, "status": 200}],
            "source": {"verified": True},
        }
        failed = {"state": "failed"}
        with patch.object(
            recovery, "verified_interruption", return_value=True
        ) as verify:
            self.assertEqual(recovery.cause(response, {}, failed), "stream_interrupted")
            self.assertIsNone(recovery.cause(response, {"patch": b""}, failed))
            self.assertIsNone(recovery.cause(response, {}, {"state": "completed"}))
            for change in [
                {"answer": "fixture"},
                {"ready_matches": True},
                {"ready_conflict": True},
                {"stops": ["stop"]},
                {"wire": [("abra.response", {"finish_reason": "refusal"})]},
                {"wire": [("abra.response", {"finish_reason": "content_filter"})]},
                {"receipt": {"stop_reason": "length"}},
            ]:
                self.assertIsNone(recovery.cause(response | change, {}, failed))
            verify.assert_called_once()


def archive(status=503):
    return {
        "answer": "",
        "ready_matches": False,
        "ready_conflict": False,
        "stops": [],
        "assistants": [{"stopReason": "error"}],
        "receipt": {"stop_reason": "error"},
        "wire": [("abra.response", {"finish_reason": None})],
        "http_attempts": [{"status": status, "call": 1}],
    }


class Recovery(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.b = b = Path(tmp.name)
        self.s = s = ledger.Sample("source", "case", 1)
        self.r = r = b / "runs" / "first"
        freeze(b / "manifest.sha256", "frozen")
        ident = {
            "run": "first",
            "session": "session",
            "task": "task",
            "execution": "execution",
        }
        proof = {
            "identity": ident,
            "platform": "failed",
            "stop": "error",
            "archive_sha256": "hash",
        }
        ledger.record_answer(b, s, ident, proof, "error")
        freeze(r / "id.validated.json", proof)
        freeze(
            r / "observed.json",
            {
                "status": "COMPLETED",
                "cases": [
                    {
                        "id": "id",
                        "state": "failed",
                        "sessionId": "session",
                        "taskId": "task",
                    }
                ],
            },
        )
        freeze(r / "settled.json", {})
        self.rec = rec = {
            "run_id": "first",
            "kind": "answer",
            "inputs": {"id": {"sample": vars(s), "files": {}, "backend": "local"}},
        }
        freeze(r / "receipt.json", rec)
        self.rows = {s: {"backend": "local", "files": {}}}
        self.recs = {"first": rec}
        self.used = controller.owners(b, self.recs, self.rows)
        self.schedule = {"order": ["source"]}
        self.progress = Progress(
            b,
            self.rows,
            self.schedule,
            self.recs,
            self.used,
            {"isolation_threshold": 1},
        )
        self.progress.isolate(s, {"stage": "grade", "key": ["grade", str(s.path)]})

    def collect(self):
        with patch(
            "general_rollout.engine.grade.original", return_value=(archive(), {})
        ):
            return recovery.recover(
                self.b, self.rows, self.recs, self.used, self.progress, set(), {}
            )

    def test_requeue_and_restart(self):
        self.assertEqual(self.collect(), [self.s])
        self.assertFalse(self.progress.quarantine)
        self.assertFalse(self.used)
        self.assertFalse((self.b / "answer-holds" / self.s.dataset).exists())
        self.assertTrue((self.r / "id.quarantine.json").exists())
        self.assertEqual(
            read(self.r / "id.superseded.json")["identity"]["run"], "first"
        )
        self.assertEqual(self.progress.take("source", 1), [self.s])
        self.assertEqual(self.collect(), [])
        self.assertEqual(read(self.r / "receipt.json"), self.rec)
        rec = dict(self.rec, run_id="second")
        self.recs["second"] = rec
        self.progress.reserve(rec, self.used)
        self.assertEqual(controller.owners(self.b, self.recs, self.rows), self.used)
        self.assertEqual(self.used, {("answer", self.s): "second"})
        attempts = recovery.counts(self.recs)
        self.assertEqual((len(attempts), sum(attempts.values())), (1, 2))
        restart = Progress(self.b, self.rows, self.schedule, self.recs, self.used)
        self.assertEqual(restart.take("source", 1), [])
        self.assertIn(self.s, restart.unfinished)

    def test_restart_interrupted_release(self):
        with (
            patch("general_rollout.engine.recovery.commit", side_effect=OSError),
            self.assertRaises(OSError),
        ):
            self.collect()
        recovery.pending(self.b)
        recovery.pending(self.b)
        self.assertEqual(controller.owners(self.b, self.recs, self.rows), {})
        self.assertTrue((self.r / "id.superseded.json").exists())

    def test_active_valid_and_exhausted(self):
        self.progress.active["first"] = self.rec
        self.assertEqual(self.collect(), [])
        self.progress.active.clear()
        for rid in ("pre1", "pre2"):
            self.recs[rid] = dict(self.rec, run_id=rid)
        self.assertEqual(self.collect(), [])
        self.recs = {"first": self.rec}
        freeze(self.b / self.s.path / "score.json", {"result": {"score": 0}})
        self.assertEqual(self.collect(), [])
        self.assertTrue((self.b / self.s.path / "answer.json").exists())

    def test_failed_poll_preserves_terminal_capacity(self):
        item = {"state": "failed", "sessionId": "session", "taskId": "task"}
        self.assertFalse(controller.case_finished(item, False))
        self.assertTrue(controller.case_finished(item, True))
        self.assertTrue(
            controller.case_finished({**item, "stats": {"runMs": 8}}, False)
        )
        self.assertFalse(controller.case_finished({"state": "queued"}, True))
        prior = {"id": item}
        released = controller.previously_finished
        self.assertFalse(released(self.r, "id", prior))
        item["finished"] = True
        self.assertTrue(released(self.r, "id", prior))
        self.assertFalse(released(self.r, "sibling", prior))
        freeze(self.r / "id.archive.json", read(self.r / "id.validated.json"))
        del item["finished"]
        self.assertTrue(released(self.r, "id", prior))
        item["taskId"] = "different"
        self.assertFalse(released(self.r, "id", prior))
        self.assertFalse(released(self.r, "id", {}))

    def test_active_sibling_does_not_release_a_failed_case(self):
        from general_rollout.engine.files import encoded, write

        (self.r / "settled.json").unlink()
        state = read(self.r / "observed.json")
        state["status"] = "RUNNING"
        state["cases"][0]["finished"] = True
        write(self.r / "observed.json", encoded(state), replace=True)
        q = self.b / "quarantine" / self.s.path / "incident.json"
        row = read(q)
        row["incident"]["error"] = "ValueError"
        write(q, encoded(row), replace=True)
        with patch(
            "general_rollout.engine.grade.original", return_value=(archive(), {})
        ):
            self.assertEqual(
                recovery.isolated_trigger(self.b, self.s, self.rec, "id")["issue"],
                "http_503",
            )
            self.assertEqual(self.collect(), [])
        with patch(
            "general_rollout.engine.grade.original",
            return_value=(dict(archive(), answer="valid"), {}),
        ):
            self.assertIsNone(recovery.isolated_trigger(self.b, self.s, self.rec, "id"))
        self.assertEqual(self.used, {("answer", self.s): "first"})
        self.assertFalse((self.r / "id.released.json").exists())

    def test_judge_format_trigger_does_not_requeue_answer(self):
        from general_rollout.engine.files import encoded, write

        q = self.b / "quarantine" / self.s.path / "incident.json"
        row = read(q)
        row["incident"]["error"] = "JudgeExhausted"
        write(q, encoded(row), replace=True)
        p = self.b / self.s.path / "answer.json"
        doc = read(p)
        doc["termination"] = doc["artifacts"]["stop"] = "stop"
        doc["artifacts"]["platform"] = "completed"
        write(p, encoded(doc), replace=True)
        write(self.r / "id.validated.json", encoded(doc["artifacts"]), replace=True)
        self.assertEqual(
            recovery.isolated_trigger(self.b, self.s, self.rec, "id")["issue"],
            "judge_format",
        )
        self.assertEqual(self.collect(), [])
        row["incident"]["error"] = "unknown"
        write(q, encoded(row), replace=True)
        self.assertIsNone(recovery.isolated_trigger(self.b, self.s, self.rec, "id"))

    def test_exhausted_hold_only_restores_eligible_retries(self):
        import copy

        from general_rollout.engine.files import encoded, sha

        for rid in ("before", "previous"):
            self.recs[rid] = dict(self.rec, run_id=rid)
        self.assertEqual(self.collect(), [])
        self.assertTrue((self.r / "id.exhausted.json").exists())
        self.assertFalse((self.r / "id.released.json").exists())
        hold = self.b / "answer-holds/source"
        self.assertTrue(hold.is_file())
        other = ledger.Sample("source", "retry", 1)
        rec = copy.deepcopy(self.rec)
        rec["run_id"] = "another"
        rec["inputs"]["id"]["sample"] = vars(other)
        self.recs["another"] = rec
        folder = self.b / "runs/another"
        proof = {
            "attempt": 1,
            "infra_confirmed": True,
            "no_valid_answer": True,
            "sample": vars(other),
        }
        waiting = self.progress.waiting["source"]
        waiting[other] = None
        self.assertEqual(self.collect(), [])
        self.assertTrue(hold.is_file())
        freeze(folder / "id.infra.json", proof)
        freeze(folder / "id.released.json", dict(proof, sha256=sha(encoded(proof))))
        fresh = ledger.Sample("source", "fresh", 1)
        waiting[fresh] = None
        self.assertEqual(self.collect(), [])
        self.assertTrue(hold.is_file())
        self.assertEqual(self.progress.take("source", 5), [other])
        del waiting[fresh]
        self.assertEqual(self.collect(), [])
        self.assertFalse(hold.exists())
        self.assertEqual(len(list((self.b / "recovery").glob("*.hold.json"))), 1)
        self.assertEqual(self.progress.take("source", 5), [other])
        self.assertIn(self.s, self.progress.quarantine)
        self.assertEqual(self.used, {("answer", self.s): "first"})

    def test_dind_pull_timeout_preserves_failed_archive(self):
        from general_rollout.engine.files import encoded, sha, write

        b, r, s = self.b, self.r, self.s
        spec = dict(
            execution_env="dind", image="pinned", instance_id="i", prompt_sha256="p"
        )
        inputs = b / "input"
        freeze(inputs / "task_spec.json", spec)
        meta = dict(backend="dind", files={"task_spec.json": sha(encoded(spec))})
        self.rows[s] = meta
        self.rec["inputs"]["id"].update(meta)
        write(r / "receipt.json", encoded(self.rec), replace=True)
        proof = dict(
            read(r / "id.validated.json"), stop="unknown", usage={"calls": 0}, files={}
        )
        freeze(r / "id.archive.json", proof)
        (r / "id.validated.json").unlink()
        (b / s.path / "answer.json").unlink()
        q = b / "quarantine" / s.path / "incident.json"
        row = read(q)
        row["incident"] = dict(stage="audit", key=["audit", "first/id", "source"])
        write(q, encoded(row), replace=True)
        receipt = dict(
            spec,
            pull_started_ms=1,
            answer_finished_ms=600001,
            kill_ok=True,
            status="finished",
            stop_reason="unknown",
        )
        a = dict(
            archive(),
            receipt=receipt,
            calls=[],
            wire=[],
            http_attempts=[],
            assistants=[],
        )
        for forbidden in (
            {"pull_finished_ms": 5},
            {"network": "none"},
            {"kill_ok": False},
            {"answer_finished_ms": 600000},
            {"image": "other"},
        ):
            self.assertIsNone(
                recovery.pull_failure(
                    dict(a, receipt=receipt | forbidden),
                    {},
                    proof,
                    {"state": "failed"},
                    spec,
                )
            )
        for forbidden in (
            {"answer": "already answered"},
            {"wire": [1]},
            {"assistants": [{}]},
            {"http_attempts": [{}]},
        ):
            self.assertIsNone(
                recovery.pull_failure(
                    a | forbidden, {}, proof, {"state": "failed"}, spec
                )
            )
        with (
            patch("general_rollout.engine.archive.inputs", return_value=inputs),
            patch("general_rollout.engine.grade.original", return_value=(a, {})),
        ):
            self.assertEqual(
                recovery.recover(
                    b, self.rows, self.recs, self.used, self.progress, set(), {}
                ),
                [],
            )
        self.assertEqual(read(r / "id.archive.json"), proof)
        self.assertFalse((b / s.path / "answer.json").exists())
        self.assertEqual(
            read(r / "id.pull-timeout.json")["failure"], "image_pull_timeout"
        )
        self.assertFalse((r / "id.released.json").exists())
        self.assertEqual(self.progress.take("source", 2), [])
