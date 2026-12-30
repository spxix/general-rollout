import unittest
from unittest.mock import patch

from general_rollout.engine import recovery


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
