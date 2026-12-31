import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from general_rollout.abra.audit import check_params, fingerprint
from general_rollout.engine import archive
from general_rollout.engine.files import freeze, sha
from general_rollout.engine.ledger import Sample


class InitialWindow(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.sample = Sample("aa_lcr_v1_1", "fixture", 1)
        # 560,001 UTF-16 code units, including one surrogate pair.
        prompt = ("A" * 559999 + "😀").encode()
        self.path = self.root / "instruction.md"
        self.path.write_bytes(prompt)
        freeze(self.root / "task_spec.json", dict(prompt_sha256=sha(prompt), tools=[]))
        self.a = dict(
            context_estimates=[None],
            users=[sha(prompt)],
            images=[],
            receipt=dict(active_tools=[]),
        )

    def estimate(self):
        with patch.object(archive, "inputs", return_value=self.root):
            archive.supplement(self.root, self.sample, {}, self.a)
        return self.a["context_estimates"][0]

    def test_declared_output_limit_must_match_the_wire(self):
        entry = dict(
            id="fixture",
            maxTokens=65536,
            contextWindow=360000,
            thinkingLevelMap={"max": "high"},
        )
        params = dict(
            model="fixture",
            stream=True,
            reasoning_effort="high",
            max_completion_tokens=65536,
        )
        wire = {k: fingerprint(v) for k, v in params.items()}
        for lite in (True, False):
            check_params(wire, entry, 65536, lite=lite)
            for value in (None, True, 0, -1, 65535, 65537):
                with (
                    self.subTest(lite=lite, limit=value),
                    self.assertRaises(ValueError),
                ):
                    check_params(wire, entry, value, lite=lite)

    def test_first_request_uses_exact_pi_limit(self):
        tokens = self.estimate()
        self.assertEqual(tokens, 140001)
        entry = dict(
            id="fixture",
            contextWindow=400000,
            maxTokens=262144,
            thinkingLevelMap={"max": "high"},
        )

        def check(limit):
            params = dict(
                max_completion_tokens=limit,
                model="fixture",
                stream=True,
                reasoning_effort="high",
            )
            check_params(
                {k: fingerprint(v) for k, v in params.items()}, entry, limit, tokens
            )

        check(255903)
        with self.assertRaises(ValueError):
            check(255904)

    def test_wrong_input_rejected_and_non_text_or_existing_estimates_preserved(self):
        self.path.write_bytes(b"altered")
        with self.assertRaises(ValueError):
            self.estimate()
        self.a["images"] = ["image"]
        self.assertIsNone(self.estimate())
        self.a.update(images=[], context_estimates=[342])
        self.assertEqual(self.estimate(), 342)
