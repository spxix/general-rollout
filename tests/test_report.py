import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from general_rollout.benchmarks.aa_omniscience_public_v1_1.adapter import verdict
from general_rollout.engine import archive, decisions, ledger
from general_rollout.engine.files import encoded, freeze, read, sha, write
from general_rollout.paths import BASE, SetupError
from general_rollout.reporting import report


class Reports(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name) / "fixture"
        # Rendering fixtures have no transport. Receipt accounting has its own tests.
        audit = patch(
            "general_rollout.engine.accounting.audit",
            return_value={"answer": {"submitted": 1, "peak": 1, "open": 0}},
        )
        audit.start()
        self.addCleanup(audit.stop)

    def seal(self, labels):
        root = self.root
        freeze(
            root / "config.json",
            dict(
                service="lab",
                model="synthetic <test>",
                recipe="demo",
                protocol_sha256="protocol",
                index_sha256="index",
                repo="abralite",
                image="synthetic",
                commit="a" * 40,
            ),
        )
        freeze(
            root / "schedule.json",
            dict(order=["aa_omniscience_public_v1_1"], samples_per_case=1),
        )
        freeze(root / "alignment.json", dict(count=len(labels)))
        ledger.check(
            root,
            BASE,
            [],
            dict(
                aa_omniscience_public_v1_1={
                    str(i): dict(backend="local") for i in range(len(labels))
                }
            ),
        )
        values = []
        for s, label in zip(ledger.manifest(root, BASE), labels, strict=True):
            result = verdict(label) if label else None
            values.append(
                dict(
                    protocol=read(root / "manifest.sha256"),
                    sample_sha256=sha(encoded(vars(s))),
                    review={} if label else dict(issue="missing"),
                    result=result,
                    score=result and result["score"],
                    evidence=decisions.evidence(root, s),
                    archive_verified=False,
                    state="scored" if result else "audited_pending",
                )
            )
        freeze(root / "decisions.json", values)
        freeze(root / "decisions.sha256", sha(encoded(values)))

    def test_archived_dataset_is_identified_only_by_unique_materials(self):
        sample = ledger.Sample("archived", "item", 1)
        rows = {sample: {"reference": "synthetic", "files": {}}}
        info = dict(materials_sha256=sha(encoded(list(rows.values()))))
        name = "aa_omniscience_public_v1_1"
        inv = {"datasets": {name: info}}
        with patch.object(report, "read", return_value=inv):
            self.assertEqual(
                report.report_packages("demo", ["archived"], rows), {"archived": name}
            )
            with self.assertRaises(SetupError):
                report.report_packages(
                    "demo", ["archived"], {sample: {"reference": "other"}}
                )
            inv["datasets"]["another_version"] = info
            with self.assertRaises(SetupError):
                report.report_packages("demo", ["archived"], rows)

    def test_negative_scores_and_offline_comparison(self):
        self.seal("ABBCD")
        with patch("general_rollout.abra.abra.cli", side_effect=AssertionError):
            report.generate(self.root)
            base = self.root / "report.json"
            self.assertEqual(read(base)["repo"], "abralite")
            self.assertEqual(read(base)["provider"], "lab")
            self.assertEqual(read(base)["model"], "synthetic <test>")
            for name in ("analysis.md", "feishu.md", "summary.html"):
                page = (self.root / name).read_text()
                self.assertIn("abralite", page)
                self.assertIn("lab / synthetic", page)
                self.assertNotIn("AbraNext", page)
            g = read(base)["groups"]["aa_omniscience_public_v1_1"]
            self.assertEqual(g["percent"]["score"], -20)
            report.generate(self.root, base)
            self.assertEqual(
                read(base)["groups"]["aa_omniscience_public_v1_1"]["delta"], 0
            )
        self.assertIn(
            "synthetic &lt;test&gt;", (self.root / "summary.html").read_text()
        )
        page = (self.root / "summary.html").read_text()
        self.assertIn("净分 -20.00%", page)
        self.assertIn("-1 / 5", page)
        self.assertEqual(page.count("知识与推理"), 2)
        self.assertEqual(len(read(self.root / "report-samples.json")), 5)
        self.assertNotIn("identity", (self.root / "report-samples.json").read_text())
        other = self.root / "other.json"
        freeze(other, dict(read(base), index_sha256="different"))
        before = base.read_bytes()
        with self.assertRaises(SetupError):
            report.generate(self.root, other)
        self.assertEqual(before, base.read_bytes())

    def test_pending_keeps_fixed_denominator(self):
        self.seal(["A", None])
        report.generate(self.root)
        g = read(self.root / "report.json")["groups"]["aa_omniscience_public_v1_1"]
        self.assertEqual((g["planned"], g["pending"], g["scored"]), (2, 1, 1))
        self.assertIsNone(g["percent"])
        self.assertIn("待定", (self.root / "summary.html").read_text())
        write(self.root / "decisions.json", b"[]", replace=True)
        with self.assertRaises(ValueError):
            report.generate(self.root)

    def test_token_count_fallback_and_digest(self):
        s = ledger.Sample("aa_omniscience_public_v1_1", "synthetic", 1)
        record = dict(
            assistants=[dict(model="test", thinkingLevel="max", usage=dict(output=40))]
            * 2,
            wire=[
                ["abra.response", dict(prompt_tokens=12, completion_tokens=25)],
                ["abra.response", dict(prompt_tokens=30)],
            ],
        )
        row = dict(
            archive_verified=True,
            identity=dict(run="r"),
            teacher=dict(model="test"),
            archive_sha256=sha(encoded(record)),
        )
        path = archive.packet(self.root, s, "answer") / "r/archive.json"
        freeze(path, record)
        self.assertEqual(report.output_tokens(self.root, s, row), 65)
        self.assertEqual(
            report.lengths([65, None, 0]),
            dict(count=2, total=65, missing=1, mean=32.5, median=32.5, p95=65),
        )
        write(path, b"{}", replace=True)
        with self.assertRaises(SetupError):
            report.output_tokens(self.root, s, row)

    def test_selected_model_usage_and_unreported_turns(self):
        sample = ledger.Sample("aa_omniscience_public_v1_1", "synthetic", 1)
        path = archive.packet(self.root, sample, "answer") / "r/archive.json"

        def count(wire, usage, model="candidate"):
            record = dict(
                assistants=[dict(model=model, thinkingLevel="max", usage=usage)],
                wire=[["abra.response", wire]],
            )
            write(path, encoded(record), replace=True)
            return report.output_tokens(
                self.root,
                sample,
                dict(
                    archive_verified=True,
                    identity=dict(run="r"),
                    teacher=dict(model="candidate"),
                    archive_sha256=sha(encoded(record)),
                ),
            )

        self.assertEqual(count(dict(completion_tokens=12), dict(output=30)), 12)
        self.assertEqual(count({}, dict(output=9)), 9)
        self.assertEqual(count(dict(prompt_tokens=12, completion_tokens=0), {}), 0)
        self.assertIsNone(
            count(dict(prompt_tokens=0, completion_tokens=0), dict(output=0))
        )
        self.assertIsNone(count({}, {}))
        self.assertIsNone(report.lengths([None])["total"])
        with self.assertRaises(SetupError):
            count(dict(completion_tokens=12), {}, model="judge")
