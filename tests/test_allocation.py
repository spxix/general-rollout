import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from general_rollout import cli
from general_rollout.engine import allocation, dispatch, ledger, run
from general_rollout.engine.files import encoded, freeze, read, write
from general_rollout.engine.workers import pools
from general_rollout.paths import SetupError


class Capacity(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())) / "example"
        self.c = dict(slots=400, judge_slots=16, verification_slots=16)
        freeze(self.root / "manifest.sha256", "frozen")
        freeze(self.root / "config.json", self.c)
        freeze(self.root / "request.json", self.c)
        self.enterContext(patch.object(cli, "initialize"))
        self.enterContext(patch.object(run, "RUNS", self.root.parent))

    def scale(self, *flags):
        args = cli.parser().parse_args(["scale", self.root.name, *flags])
        return cli.perform(args)["after"]

    def test_live_scale_preserves_reservations_and_protocol(self):
        with ledger.locked(self.root):
            cap = self.scale("--slots", "200")
            self.assertEqual(dispatch.capacities(cap), (200, 16, 216))
            cap = self.scale("--verification-slots", "4", "--judge-slots", "5")
            self.assertEqual(dispatch.capacities(cap), (200, 4, 204))
            self.assertEqual(
                dispatch.service_capacity(dict(cap, service="p"), {"service": "p"}),
                (True, 205),
            )

            def available(n, m):
                a, v = dispatch.dispatch(
                    [("a", list(range(1500)))],
                    list(range(50)),
                    dispatch.capacities(cap),
                    n,
                    m,
                )
                return sum(len(g) for _, g in a), len(v)

            self.assertEqual(available(380, 14), (0, 0))
            self.assertEqual(available(199, 3), (1, 1))
            cap = self.scale("--slots", "1000")
            self.assertEqual(available(380, 14), (620, 0))
        self.assertEqual(
            allocation.current(self.root, read(self.root / "config.json")), cap
        )
        for f in ("config", "request"):
            self.assertEqual((self.root / (f + ".json")).read_bytes(), encoded(self.c))
        paths = sorted((self.root / "scaling").glob("*.json"))
        self.assertEqual(len(paths), 3)
        paths[1].unlink()
        with self.assertRaises(ValueError):
            allocation.current(self.root, self.c)

    def test_reject_no_change_inactive_lane_invalid_values_and_sealed(self):
        with self.assertRaises(SetupError):
            self.scale()
        for n in (False, -5, 0, "100", 0.1):
            with self.assertRaises(SetupError):
                allocation.scale(self.root, slots=n)
        write(
            self.root / "config.json",
            encoded(dict(self.c, judge_slots=None)),
            replace=True,
        )
        with self.assertRaises(SetupError):
            self.scale("--judge-slots", "3")
        freeze(self.root / "decisions.json", [])
        with self.assertRaises(SetupError):
            self.scale("--slots", "701")

    def test_judge_resize_does_not_cancel_existing_work(self):
        gate = threading.Event()
        with pools(self.c) as (workers, resize):
            running = workers["judge"].submit(gate.wait, 4)
            resize(1)
            self.assertFalse(running.done())
            self.assertEqual(workers["judge"]._max_workers, 1)
            resize(701)
            self.assertEqual(workers["judge"]._max_workers, 701)
            gate.set()
            self.assertTrue(running.result())
