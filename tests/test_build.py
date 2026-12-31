import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from general_rollout import cli
from general_rollout.abra import abra, agenticfs, build, checks, registry
from general_rollout.data import recipe
from general_rollout.engine.files import read, sha
from general_rollout.paths import RECIPES, SetupError


class Build(unittest.TestCase):
    def setUp(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch("general_rollout.paths.WORK", path))
        self.enterContext(patch.object(build, "LOCAL", path / ".local"))
        self.enterContext(patch.object(recipe, "RECIPES", path / "recipes"))
        self.enterContext(patch.object(cli, "initialize"))
        shutil.copytree(RECIPES, path / "recipes")
        self.recipe = recipe.Recipe("general_eval_v2")
        self.old = self.recipe.protocol["builds"].copy()
        self.sha = "f" * 40
        self.flags = [
            "build",
            "--repo",
            "abralite",
            "--recipe",
            self.recipe.name,
            "--commit",
            self.sha,
            "--provider",
            "example",
            "--model",
            "actual-id",
        ]
        provider = dict(
            baseUrl="https://example.invalid/v1",
            apiKey="never-freeze",
            models=[dict(id="actual-id", thinkingLevelMap={"max": "max"})],
        )
        self.enterContext(patch.object(abra, "provider", return_value=provider))
        self.enterContext(
            patch.object(
                build,
                "source_defaults",
                return_value=self.recipe.protocol["tool_limits"],
            )
        )
        self.enterContext(patch.object(registry, "connect"))
        self.enterContext(patch.object(registry, "token"))
        self.enterContext(
            patch.object(agenticfs, "sessions", return_value=["/sessions"])
        )
        self.verify = self.enterContext(patch.object(registry, "verify"))
        self.answer = self.enterContext(
            patch.object(agenticfs, "python", return_value=b"true")
        )
        self.enterContext(
            patch.object(build, "quota", return_value=Mock(paused=lambda: False))
        )
        self.send = self.enterContext(patch.object(abra, "send", return_value=True))
        ref = registry.REGISTRY + "/spx-sandbox/abralite@sha256:" + "a" * 64
        self.item = dict(
            state="completed",
            id="arithmetic",
            image=ref,
            sessionId="ses_example",
            taskId="run_task",
        )
        self.agent = dict(model=dict(baseUrl=provider["baseUrl"]), env={}, secretEnv={})

        def platform(command, *args):
            if command == "profile":
                return dict(revision="rev", agentConfig=self.agent, image=ref)
            self.assertEqual(command, "status")
            return dict(status="COMPLETED", runId=args[0], result=[self.item])

        self.enterContext(patch.object(abra, "cli", side_effect=platform))

    def invoke(self):
        return cli.perform(cli.parser().parse_args(self.flags))

    def test_verified_lock_and_no_duplicate_submission(self):
        result = self.invoke()
        self.assertEqual(result, self.invoke())
        self.send.assert_called_once()
        root, rec, body, _ = self.send.call_args.args
        self.assertNotIn(b"never-freeze", body)
        self.assertNotIn(b"never-freeze", (root / "config.json").read_bytes())
        self.assertEqual(json.loads(body)["commit"], self.sha)
        new = recipe.Recipe(self.recipe.name, repo="abralite", commit=self.sha)
        self.assertEqual(
            new.protocol["builds"], dict(self.old, abralite=result["sha256"])
        )
        proof = checks.build(new)
        self.assertTrue(proof["answer_verified"])
        self.assertEqual(proof["run"], rec["run_id"])
        self.assertEqual(sha((root / "build.json").read_bytes()), result["sha256"])

    def test_fail_closed_on_image_source_or_answer_mismatch(self):
        self.verify.side_effect = SetupError("revision")
        with self.assertRaises(SetupError):
            self.invoke()
        self.verify.side_effect = None
        self.answer.return_value = b"false"
        with self.assertRaises(ValueError):
            self.invoke()
        self.item["image"] = "other"
        with self.assertRaises(ValueError):
            self.invoke()
        self.send.assert_called_once()
        self.assertEqual(read(self.recipe.folder / "recipe.json")["builds"], self.old)
        self.assertEqual(
            sha((self.recipe.folder / "builds/abralite.json").read_bytes()),
            self.old["abralite"],
        )

    def test_unknown_submit_not_repeated(self):
        self.send.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            self.invoke()
        self.invoke()
        self.send.assert_called_once()
