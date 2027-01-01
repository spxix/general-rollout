"""Use an artificial project with a gitlink and no nested repository."""

import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from general_rollout.paths import BASE


class CheckoutTests(unittest.TestCase):
    def test_gitlink_without_history(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)

            def git(*args):
                return subprocess.check_output(["git", *args], cwd=root).strip()

            git("init", "-q")
            (root / "test\tfile").write_text("a")
            git("add", ".")
            git(
                "-c",
                "user.name=Test",
                "-c",
                "user.email=test@localhost",
                "commit",
                "-qm",
                "old",
            )
            parent = git("rev-parse", "HEAD")
            git(
                "update-index",
                "--add",
                "--cacheinfo",
                "160000," + parent.decode() + ",module",
            )
            git(
                "-c",
                "user.name=Test",
                "-c",
                "user.email=test@localhost",
                "commit",
                "-qm",
                "new",
            )
            tree = git("write-tree")
            mod = root / "module"
            mod.mkdir()
            nested = mod / "file"
            nested.write_text("must not copy")
            script = BASE / "benchmarks/_repair/reset.sh"
            self.assertNotEqual(
                subprocess.run(
                    ["bash", script], cwd=root, capture_output=True
                ).returncode,
                0,
            )
            nested.unlink()
            subprocess.run(["bash", script], cwd=root, check=True, capture_output=True)
            self.assertEqual(git("write-tree"), tree)
            self.assertEqual(git("rev-list", "--count", "--all"), b"1")
            self.assertFalse(git("remote"))
            self.assertNotEqual(
                subprocess.run(
                    ["git", "cat-file", "-e", parent], cwd=root, capture_output=True
                ).returncode,
                0,
            )
