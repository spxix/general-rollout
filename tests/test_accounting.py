import unittest
import uuid
from pathlib import Path
from tempfile import TemporaryDirectory

from general_rollout.engine import accounting, archive, ledger, recovery
from general_rollout.engine.files import encoded, freeze, read, sha, write


class Attempts(unittest.TestCase):
    def test_unknown_end_stays_charged_and_equal_times_release_first(self):
        recs = {
            n: dict(
                kind="answer", prepared=f"2026-01-01T00:00:0{n}+00:00", inputs={"x": {}}
            )
            for n in range(4)
        }
        archives = {
            (n, "x"): {"observation": {"receipt": {"answer_finished_ms": end}}}
            for n, end in [(0, 1767225601000), (1, None), (3, 1767225605000)]
        }
        self.assertEqual(
            accounting.answer_concurrency(recs, archives),
            dict(submitted=4, peak=3, unreturned=1, missing_end=1, finished=2, open=2),
        )

    def test_reconcile_full_history_and_detect_tampering(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        sample = ledger.Sample("test", "case", 1)
        meta = dict(backend="local", files={})
        common = dict(repo="abralite", commit="a" * 40, image="pinned", revision="v")
        freeze(root / "config.json", dict(common, service="svc", model="model"))
        freeze(root / "answer-endpoint.sha256", "endpoint")
        freeze(root / "manifest.sha256", "frozen")
        final = {}
        first = None
        for attempt in range(2):
            rid = str(uuid.uuid4())
            folder = root / "runs" / rid
            rec = dict(
                common,
                run_id=rid,
                kind="answer",
                ids=["x"],
                provider="svc",
                model="model",
                experiment=root.name,
                prepared=f"2026-01-01T00:00:0{attempt}+00:00",
                endpoint_sha256="endpoint",
                inputs={"x": dict(meta, sample=vars(sample))},
            )
            freeze(folder / "receipt.json", rec)
            state = "completed" if attempt else "failed"
            freeze(
                folder / "observed.json",
                dict(
                    status="COMPLETED",
                    cases=[dict(id="x", state=state, sessionId=rid, taskId="task")],
                ),
            )
            freeze(folder / "settled.json", {})
            stop = "stop" if attempt else "error"
            raw = dict(
                receipt=dict(
                    stop_reason=stop, answer_finished_ms=1767225601000 + 1000 * attempt
                ),
                answer="",
                ready_matches=False,
                ready_conflict=False,
                wire=[],
                assistants=[],
                stops=[],
                http_attempts=[dict(status=503, call=1)],
            )
            dest = archive.packet(root, sample, "answer") / rid / "archive.json"
            freeze(dest, raw)
            ident = dict(run=rid, session=rid, task="task", execution="execution")
            proof = dict(
                identity=ident,
                stop=stop,
                platform=state,
                archive_sha256=sha(encoded(raw)),
                observation=raw,
                files={},
            )
            freeze(folder / "x.validated.json", proof)
            freeze(folder / "x.archive.json", proof)
            ledger.record_answer(root, sample, ident, proof, stop)
            if not attempt:
                first = folder
                first_raw = dest
                freeze(
                    root / "quarantine" / sample.path / "incident.json",
                    dict(sample=vars(sample), incident=dict(stage="grade")),
                )
                row = recovery.classify(root, sample, rec, meta, 1)
                plan = root / "recovery" / (sha(encoded(row)) + ".pending")
                freeze(plan, row)
                recovery.pending(root)
            else:
                final[sample] = dict(
                    result=dict(score=0), archive_sha256=proof["archive_sha256"]
                )

        def audit():
            return accounting.audit(root, {sample: meta}, final)

        result = audit()
        self.assertEqual(result["repeat_attempts"], 1)
        self.assertEqual(result["failures"], {"http_503": 1})
        self.assertEqual(result["answer"]["peak"], 1)
        receipt = folder / "receipt.json"
        original = receipt.read_bytes()
        for key in ("repo", "provider", "model"):
            modified = read(receipt)
            del modified[key]
            write(receipt, encoded(modified), replace=True)
            with self.subTest(missing=key), self.assertRaises(KeyError):
                audit()
            write(receipt, original, replace=True)
        for path, field, value in (
            (receipt, "repo", "other"),
            (receipt, "provider", "other"),
            (receipt, "model", "other"),
            (first / "x.released.json", "failure", "stream_interrupted"),
            (first / "x.infra.json", "attempt", 3),
            (first / "x.superseded.json", "termination", "stop"),
            (first_raw, "receipt", {}),
            (
                folder / "receipt.json",
                "inputs",
                {"x": dict(meta, sample=vars(sample), files={"extra": "hash"})},
            ),
            (folder / "receipt.json", "prepared", "2025-12-31T00:00:00+00:00"),
            (
                root / sample.path / "answer.json",
                "identity",
                dict(ident, run=first.name),
            ),
        ):
            with self.subTest(field=field):
                original = path.read_bytes()
                write(path, encoded(read(path) | {field: value}), replace=True)
                with self.assertRaises((ValueError, KeyError)):
                    audit()
                write(path, original, replace=True)
