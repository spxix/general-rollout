"""Synthetic records only. No credentials, publisher files or online access."""

import hashlib
import struct
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from general_rollout.data import fetch, snapshot
from general_rollout.engine.files import encoded, sha
from general_rollout.paths import SetupError


def export(rows):
    data = bytearray()
    index = bytearray()
    for row in rows:
        line = encoded(row)
        index.extend(
            struct.pack(
                ">QQ32s32s",
                len(data),
                len(line),
                hashlib.sha256(line).digest(),
                hashlib.sha256(row["id"].encode()).digest(),
            )
        )
        data.extend(line)
    return (
        data,
        index,
        dict(
            count=len(rows), bytes=len(data), sha256=sha(data), index_sha256=sha(index)
        ),
    )


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name).resolve()
        data = root / "work" / ".data"
        raw, pools = data / "raw", data / "pools"
        for target in (
            patch("general_rollout.paths.WORK", root),
            patch.object(fetch, "DATA", data),
            patch.object(snapshot, "RAW", raw),
            patch.object(snapshot, "POOLS", pools),
        ):
            target.start()
            self.addCleanup(target.stop)
        self.name = "dr_tulu2_web"
        orig = root / "source"
        self.access = fetch.Fetch(orig, offline=True, raw=raw / self.name)
        self.ids = pools / self.name / "ids.json"
        rows = [dict(id="f", split="finance"), dict(id="w", split="web")]
        data, index, full = export(rows)
        self.source = orig / ".data/processed/records/dr_tulu2.bin"
        self.table = orig / ".data/pools/dr_tulu2" / (full["sha256"] + ".idx")
        for path, content in [(self.source, data), (self.table, index)]:
            path.parent.mkdir(parents=True)
            path.write_bytes(content)
            path.chmod(0o600)
        _, _, selected = export(rows[1:])
        self.lock = dict(
            dataset_id=self.name,
            pool="dr_tulu2",
            assets={},
            ids_sha256=sha(encoded(["w"])),
            pool_index=dict(
                selected, source=full, rescan_hits=0, audit_sha256="f" * 64
            ),
        )

    def test_build_and_load_without_source(self):
        self.assertEqual(snapshot.prepare(self.access, self.lock, dict(count=1)), ["w"])
        self.access.source = None
        self.assertEqual(snapshot.inventory(self.access, self.lock), ["w"])
        self.assertEqual(
            list(snapshot.records("dr_tulu2", self.lock, ["w"])),
            [encoded(dict(id="w", split="web"))],
        )
        with self.assertRaises(ValueError):
            list(snapshot.records("dr_tulu2", self.lock, ["f"]))
        self.lock["pool_index"]["rescan_hits"] = 1
        with self.assertRaises(ValueError):
            snapshot.inventory(self.access, self.lock)

    def test_wrong_record_in_unselected_split(self):
        self.source.write_bytes(b"X" + self.source.read_bytes()[1:])
        with self.assertRaises(ValueError):
            snapshot.inventory(self.access, self.lock)
        self.assertFalse(self.ids.exists())

    def test_wrong_index_or_permissions(self):
        self.table.chmod(0o644)
        with self.assertRaises(SetupError):
            snapshot.inventory(self.access, self.lock)
        self.table.chmod(0o600)
        self.table.write_bytes(b"")
        with self.assertRaises(SetupError):
            snapshot.inventory(self.access, self.lock)
        self.assertFalse(self.ids.exists())
