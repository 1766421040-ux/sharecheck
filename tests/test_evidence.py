"""Guard denominators and archived fields against partial or edited records."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from unittest.mock import patch
import unittest

from sharecheck import Candidate, Snapshot, Work, bench
from sharecheck.catalogue import canonical
from sharecheck.data import dumps, loads
from sharecheck.evidence import require_report
from tools.deterministic import run

ROOT = Path(__file__).resolve().parents[1]


class EvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = [Snapshot("tiny", (Work("W1", 0, (("I1",), ("I2",))),), {})]
        cls.suite = [Candidate("ref", "equal", canonical("equal")),
                     Candidate("diff", "equal", canonical("full")),
                     Candidate("invalid", "equal", "")]
        cls.original = bench(cls.data, cls.suite, source="hand")

    def check(self, candidate):
        require_report(candidate, self.data, self.suite, source="hand")

    def test_unmodified(self):
        self.check(self.original)

    def test_wrong_settings(self):
        for k, value in (("schema", "other"), ("budget", 1), ("seed", 33),
                         ("source", "external"), ("snapshots", []), ("unknown", True)):
            with self.subTest(k=k), self.assertRaises(ValueError):
                self.check({**self.original, k: value})

    def test_deletion_duplication_order(self):
        rows = self.original["rows"]
        for changed in (rows[:-1], [], rows + rows, rows[::-1], [rows[0]] * len(rows), None):
            with self.assertRaises(ValueError):
                self.check({**self.original, "rows": changed})

    def test_edited_values(self):
        for path, value in (
            (("rows", 0, "id"), "other"),
            (("rows", 1, "policy"), "author"),
            (("rows", 1, "sql_sha256"), "0" * 64),
            (("rows", 1, "status"), "pass"),
            (("rows", 1, "status"), "unsupported"),
            (("rows", 2, "error"), "a different error"),
            (("rows", 1, "different_works"), 0),
            (("rows", 0, "checks", "exact"), 1),
            (("rows", 1, "witness", "work_id"), "W999"),
            (("rows", 1, "probe", "calls"), 0),
            (("summary", 0, "miss_current"), 0),
            (("summary", 0, "fail"), 0),
            (("summary", 0, "n"), 0),
            (("snapshots", 0, "n_zero"), 2),
        ):
            altered = deepcopy(self.original)
            cursor = altered
            for k in path[:-1]:
                cursor = cursor[k]
            self.assertNotEqual(dumps(cursor[path[-1]]), dumps(value))
            cursor[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.check(altered)

    def test_posthoc_entry_point_rejects_empty_or_partial(self):
        for field in ("snapshots", "rows"):
            bad = {**self.original, field: []}
            with patch("tools.deterministic.load_splits", return_value=self.data):
                with self.assertRaises(ValueError):
                    run(bad, self.suite)

    def test_frozen_hand_inventory_cannot_shrink(self):
        from sharecheck.catalogue import hand
        report = loads((ROOT / "experiments/hand-scores.json").read_bytes())
        report["rows"].pop()
        with self.assertRaisesRegex(ValueError, "incomplete"):
            run(report, hand())


if __name__ == "__main__":
    unittest.main()
