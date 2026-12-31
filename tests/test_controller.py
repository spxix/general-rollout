import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from general_rollout.abra import abra
from general_rollout.abra.audit import fingerprint
from general_rollout.engine import archive, ledger, reconcile, run
from general_rollout.engine import controller as ctl
from general_rollout.engine.files import encoded, freeze, read, sha, write
from general_rollout.engine.prepare import dependencies
from general_rollout.paths import BASE


class Run(unittest.TestCase):
    repo = "abranext"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "experiment"
        self.c = dict(
            repo=self.repo,
            tool_limits=dict(
                contextWindow=360000, maxTokens=65536, reserveTokens=32768
            ),
            single_turn_context_window=400000,
            single_turn_max_tokens=262144,
            commit="a" * 40,
            image="image",
            revision="revision",
            slots=1,
            judge_slots=None,
            verification_slots=None,
            thinking_level="max",
            sampling_params={},
            service="fixture",
            model="test",
            quota="test",
        )
        if self.repo == "abralite":
            self.c["lite_defaults"] = self.c["tool_limits"].copy()
        self.model = dict(
            id="test",
            maxTokens=262144,
            contextWindow=400000,
            thinkingLevelMap={"max": "max"},
        )
        self.provider = dict(
            apiKey="private-fixture",
            baseUrl="https://invalid.invalid",
            models=[self.model],
        )
        self.clear = dict(env={"A": None}, secretEnv={"B": None})
        self.q = Mock()
        self.q.paused.return_value = False
        for name, value in [
            (
                "general_rollout.abra.abra.provider",
                lambda c: self.provider,
            ),
            ("general_rollout.engine.controller.quota", lambda c: self.q),
            ("general_rollout.abra.abra.preflight", lambda c: self.clear),
            ("general_rollout.engine.controller.activity", lambda *a: None),
        ]:
            p = patch(name, value)
            p.start()
            self.addCleanup(p.stop)
        freeze(self.root / "config.json", self.c)
        freeze(
            self.root / "schedule.json",
            dict(order=["apex_2025"], samples_per_case=2),
        )
        self.spec = dict(
            execution_env="local",
            instance_id="1",
            mode="solve",
            timeout_sec=10800,
            artifact_mode="final_message",
            prompt_sha256=sha(b"fixture"),
            tools=[],
        )
        self.files = {
            "instruction.md": b"fixture",
            "task_spec.json": encoded(self.spec),
        }
        ref = encoded(dict(gold="A"))
        dest = archive.material(self.root, ledger.Sample("apex_2025", "1", 1))
        write(dest / "reference.json", ref)
        for n, v in self.files.items():
            write(dest / "inputs" / n, v)
        cases = {
            "apex_2025": {
                "1": dict(
                    backend="local",
                    reference=sha(ref),
                    files={n: sha(v) for n, v in self.files.items()},
                )
            }
        }
        ledger.check(self.root, BASE, dependencies(), cases)
        self.rows = ledger.manifest(self.root, BASE)

    def test_terminal_quota(self):
        from general_rollout.abra.collect import collect
        from general_rollout.engine.quota import Quota

        s = next(iter(self.rows))
        rec = dict(
            run_id="r",
            kind="answer",
            inputs={"c": dict(sample=vars(s), backend="local", files={})},
        )
        item = dict(id="c", sessionId="ses_test", taskId="run_test")
        q = Quota(self.root / "quotas", "shared", self.provider)
        log = self.root / "ses_test/state/pi.jsonl"

        def fetch(request):
            return collect(dict(request, roots=[str(self.root)]))

        with patch("general_rollout.engine.archive.fetch", fetch):
            for message, expected in [
                ("403 forbidden", False),
                ("insufficient_quota", True),
            ]:
                write(
                    log,
                    json.dumps(
                        dict(message=dict(role="assistant", errorMessage=message))
                    ).encode()
                    + b"\n",
                    replace=True,
                )
                with self.assertRaises(RuntimeError):
                    archive.capture(self.root, rec, item, q)
                self.assertEqual(
                    Quota(self.root / "quotas", "shared", self.provider).paused(),
                    expected,
                )
        self.assertTrue((self.root / "runs/r/ses_test.quota").exists())
        # The same signal survives successful collection without exposing the error text.
        freeze(
            self.root / "ses_test/work/outputs/sandbox_receipt.json",
            dict(self.spec, status="finished", answer_finished_ms=0),
        )
        row = collect(
            dict(
                item,
                roots=[str(self.root)],
                files={},
                spec=self.spec,
                quota_pattern=ctl.EXHAUSTED,
            )
        )
        self.assertTrue(row["quota_exhausted"])
        self.assertNotIn("collection_error", row)
        self.assertNotIn("insufficient_quota", json.dumps(row))

    def test_resume(self):
        group = [next(iter(self.rows))]
        meta, data = ctl.request(
            self.root,
            self.rows,
            group,
            "answer",
            self.c,
            self.clear,
        )
        rec = abra.reserve(self.root, self.c, "answer", meta, data)
        rid = rec["run_id"]
        self.assertNotIn("private-fixture", json.dumps(rec))
        self.assertNotIn(b"private-fixture", data)
        from general_rollout.abra.checks import route

        cfg = dict(self.c, route=route(self.c))
        wire = json.loads(abra.authorize(data, cfg))
        self.assertEqual(
            json.loads(wire["env"]["ABRA_MODELS_JSON"])["providers"]["fixture"][
                "apiKey"
            ],
            self.provider["apiKey"],
        )
        with patch.dict(self.provider, baseUrl="https://changed.invalid"):
            with self.assertRaises(ValueError):
                abra.authorize(data, cfg)
        self.assertEqual(
            ctl.owners(self.root, ctl.receipts(self.root), self.rows)[
                ("answer", group[0])
            ],
            rid,
        )
        with (
            patch("general_rollout.abra.abra.subprocess.run") as run,
            patch("general_rollout.abra.abra.cli", return_value=[]),
            patch("general_rollout.abra.abra.send", return_value=True) as send,
            patch("general_rollout.engine.reconcile.quota", return_value=self.q),
        ):
            run.return_value = Mock(returncode=1, stderr=b"timeout")
            with self.assertRaises(ValueError):
                reconcile.resume(self.root, rid)
            send.assert_not_called()
            run.return_value.stderr = f"GET api/lab/runs/{rid}: 404 not_found".encode()
            reconcile.resume(self.root, rid)
            self.assertEqual(send.call_args.args[1:3], (rec, data))

    def test_controller_uses_last_scale_on_restart(self):
        from general_rollout.engine import allocation

        original = (self.root / "config.json").read_bytes()
        allocation.scale(self.root, slots=200)
        allocation.scale(self.root, slots=1000)
        submitted = {}
        self.pipeline(False, full_concurrency_out=submitted)
        self.assertEqual(len(submitted), 1)
        self.assertEqual(len(next(iter(submitted.values()))["ids"]), 2)
        self.assertEqual(
            read(self.root / "status.json")["applied_capacity"]["slots"], 1000
        )
        self.assertEqual((self.root / "config.json").read_bytes(), original)

    def test_live_scale_after_first_submission(self):
        from general_rollout.engine import allocation

        self.pipeline(False, scale=lambda: allocation.scale(self.root, slots=200))
        self.assertEqual(
            read(self.root / "status.json")["applied_capacity"]["slots"], 200
        )

    def test_full_concurrency(self):
        self.c.update(slots=4)
        write(self.root / "config.json", encoded(self.c), replace=True)
        old = read(self.root / "manifest.json")
        for name in ("manifest.json", "manifest.sha256"):
            (self.root / name).unlink()
        ledger.check(
            self.root,
            BASE,
            dependencies(),
            {"apex_2025": {"1": old["cases"][0]["inputs"]}},
        )
        self.rows = ledger.manifest(self.root, BASE)
        submitted = {}
        self.pipeline(False, full_concurrency_out=submitted)
        self.assertEqual(len(submitted), 1)
        self.assertEqual(len(next(iter(submitted.values()))["ids"]), 2)

    def test_quarantine_is_isolated(self):
        self.c["isolation_mode"] = "sample"
        write(self.root / "config.json", encoded(self.c), replace=True)
        old = read(self.root / "manifest.json")
        for name in ("manifest.json", "manifest.sha256"):
            (self.root / name).unlink()
        ledger.check(
            self.root,
            BASE,
            dependencies(),
            {"apex_2025": {"1": old["cases"][0]["inputs"]}},
        )
        self.pipeline(True)

    def pipeline(self, isolate, *, full_concurrency_out=None, scale=None):
        submitted = {} if full_concurrency_out is None else full_concurrency_out
        inventories = []
        original = ctl.validate

        def validate(root, rec, item, proof):
            if isolate and rec["run_id"] == next(iter(submitted)):
                raise ValueError("fixture drift")
            return original(root, rec, item, proof)

        def send(root, r, data, q):
            self.assertEqual(r["repo"], self.repo)
            self.assertEqual(json.loads(data)["repo"], self.repo)
            self.assertEqual(read(root / "runs" / r["run_id"] / "receipt.json"), r)
            submitted[r["run_id"]] = r
            if scale and len(submitted) == 1:
                scale()

        def cli(cmd, *args):
            if cmd == "list":
                inventories.append(1)
                return [dict(runId=k, status="COMPLETED") for k in submitted]
            if cmd == "profile":
                return dict(
                    image="image",
                    agentConfig=dict(
                        model=self.provider, harnessSettings=self.provider
                    ),
                )
            rid = args[0]
            r = submitted[rid]
            return dict(
                runId=rid,
                status="COMPLETED",
                result=[
                    dict(
                        id=cid,
                        sample=1,
                        state="completed",
                        image="image",
                        sessionId="ses_x",
                        taskId="run_x",
                        executionId="exe_x",
                    )
                    for cid in r["ids"]
                ],
            )

        def fetch(request):
            receipt = dict(
                self.spec,
                compaction=dict(enabled=True, reserveTokens=32768),
                runtime=dict(contextWindow=400000, maxTokens=262144),
                uid=1001,
                active_tools=[],
                status="finished",
                stop_reason="stop",
            )
            request = dict(tools=0, output_limit=262144)
            if self.repo == "abralite":
                receipt["runtime"].update(memory=False, spill=False)
                request.update(harness=self.repo)
            params = {
                k: fingerprint(v)
                for k, v in dict(
                    model="test",
                    stream=True,
                    max_completion_tokens=262144,
                    reasoning_effort="max",
                ).items()
            }
            return dict(
                execution="exe_x",
                receipt=receipt,
                files={},
                owners={},
                inputs=None,
                journals=1,
                users=[sha(b"fixture")],
                images=[],
                source={"verified": True},
                ready_matches=True,
                assistants=[dict(model="test", thinkingLevel="max", stopReason="stop")],
                tools=[],
                wire=[
                    ["abra.request", dict(params=params, **request)],
                    ["abra.http", dict(status=200)],
                ],
                stops=["stop"],
                tool_events=0,
            )

        deadline = time.monotonic() + 30

        def sleep(_):
            if time.monotonic() > deadline:
                raise AssertionError("controller stalled")
            real_sleep(0.01)

        real_sleep = time.sleep

        with (
            patch("general_rollout.engine.controller.validate", validate),
            patch("general_rollout.abra.abra.send", send),
            patch("general_rollout.abra.abra.cli", cli),
            patch("general_rollout.engine.archive.fetch", fetch),
            patch.object(archive, "read_source", return_value="Answer: B"),
            patch(
                "general_rollout.benchmarks.apex_2025.adapter.score_answer",
                return_value=dict(score=0, label="incorrect"),
            ),
            patch("general_rollout.engine.controller.time.sleep", sleep),
        ):
            if isolate:
                ctl.run(self.root)
                ctl.run(self.root)
                self.assertEqual(inventories, [])
                self.assertEqual(len(submitted), 2)
                metrics = {"apex_2025": {"score": (0, 1)}}
                summary = ledger.summary(self.root, BASE, metrics)
                self.assertFalse(summary["scored_all"])
                self.assertFalse(run.ready_for_review(self.root, self.rows))
                self.assertEqual(summary["groups"]["apex_2025"]["pending"], 1)
                with self.assertRaises(ValueError):
                    reconcile.retire(self.root, metrics)
                return
            if full_concurrency_out is not None:
                ctl.run(self.root)
                reconcile.retire(self.root, {"apex_2025": {"score": (0, 1)}})
                return

            ctl.run(self.root)
            ctl.run(self.root)
            self.assertEqual(len(submitted), 2)
            reconcile.retire(self.root, {"apex_2025": {"score": (0, 1)}})
            self.assertEqual(
                read(self.root / "retirement.json")["cloud_delete_calls"], 0
            )

    def test_finished_run_resumes_without_submission(self):
        self.assertFalse(run.ready_for_review(self.root, self.rows))
        self.pipeline(False)
        self.assertTrue(run.ready_for_review(self.root, self.rows))
        score = self.root / next(iter(self.rows)).path / "score.json"
        score.unlink()
        self.assertFalse(run.ready_for_review(self.root, self.rows))

    def test_independent_verifier_has_no_model_access(self):
        from general_rollout.data.recipe import Recipe

        self.c["dind"] = Recipe("general_eval_v2").config["dind"]
        spec = dict(
            self.spec,
            mode="verify",
            execution_env="dind",
            tools=[],
            limits=self.c["dind"]["inner_container"],
        )
        folder = self.root / "synthetic"
        files = {"task_spec.json": encoded(spec), "model.patch": b"test patch"}
        for name, data in files.items():
            write(folder / name, data)
        payload = abra.payload(
            self.c,
            self.clear,
            "deepswe_v1_1",
            "dind",
            {"synthetic": (folder, {k: sha(v) for k, v in files.items()})},
            verify=True,
        )
        request = json.loads(payload)
        self.assertEqual(request["repo"], self.repo)
        self.assertEqual(request["commit"], self.c["commit"])
        self.assertNotIn(self.provider["apiKey"].encode(), payload)
        routes = json.loads(request["env"]["ABRA_MODELS_JSON"])["providers"]
        self.assertEqual(list(routes), ["offline"])
        self.assertEqual(routes["offline"]["baseUrl"], abra.OFFLINE)
        self.assertEqual(request["config"]["agentConfig"], self.clear)

    def test_freeze_execution_and_scoring_without_report_templates(self):
        versions = {p.relative_to(BASE).as_posix() for p in dependencies()}
        self.assertIn("engine/grade.py", versions)
        self.assertIn("abra/abra.py", versions)
        self.assertIn("benchmarks/aa_omniscience_public_v1_1/adapter.py", versions)
        self.assertFalse(any(p.startswith("reporting/") for p in versions))

    def test_frozen_schedule_cannot_change_on_resume(self):
        write(
            self.root / "schedule.json",
            encoded(dict(order=["apex_2025"], samples_per_case=1)),
            replace=True,
        )
        with self.assertRaises(ValueError):
            ledger.manifest(self.root, BASE)

    def test_truncation_and_missing_patch_are_not_retries(self):
        from general_rollout.benchmarks.deepswe_v1_1 import adapter
        from general_rollout.engine import grade

        trace = dict(
            receipt=dict(stop_reason="length"), wire=[], assistants=[], answer="text"
        )
        self.assertEqual(grade.stop(trace, require_complete=True), "length")
        self.assertEqual(
            adapter.grade(0, {"reward": 0}, empty=True)["label"], "empty_patch"
        )
        self.assertEqual(
            adapter.grade(0, {"reward": 0, "apply_failed": True})["label"],
            "apply_failed",
        )


class LiteRun(Run):
    repo = "abralite"
