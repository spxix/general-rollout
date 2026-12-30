import unittest

from general_rollout.abra import collect
from general_rollout.engine import archive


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
