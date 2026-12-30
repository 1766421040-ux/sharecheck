from __future__ import annotations
from contextlib import redirect_stdout, redirect_stderr
from fractions import Fraction as F
import io
import itertools
from pathlib import Path
import tempfile
import unittest

from sharecheck import Candidate, Snapshot, Work, audit, bench, probe, snapshot
from sharecheck.catalogue import canonical, hand, stress
from sharecheck.cli import main
from sharecheck.data import dumps, loads, save
from sharecheck.probe import oracle
from sharecheck.sensitivity import sweep

SAME = Snapshot("cancel", (
    Work("W1", 17, (("I1",), ("I1",), ("I2",))),
    Work("W2", 17, (("I1",), ("I2",), ("I2",))),
), {})
SWAP = Candidate("cancel", "author", canonical("equal"))


class InterventionTests(unittest.TestCase):
    def test_all_weak_checks_miss(self):
        row = audit(SAME, SWAP)
        self.assertTrue(row["checks"]["combined"])
        self.assertFalse(row["checks"]["exact"])
        self.assertEqual(row["different_works"], 2)
        self.assertEqual(row["status"], "fail")
        self.assertTrue(row["probe"]["found"])
        self.assertEqual(row["witness_source"], "probe")
        for entry in row["witness"]["groups"]:
            self.assertEqual(entry["actual_before"], entry["expected_before"])
            self.assertNotEqual(entry["actual_after"], entry["expected_after"])
            self.assertEqual(abs(F(entry["actual_delta"]) - F(entry["expected_delta"])), F(1, 6))

    def test_zero_budget_no_false_pass(self):
        row = audit(SAME, SWAP, budget=0, probe_only=True)
        self.assertEqual(row["status"], "inconclusive")
        self.assertIsNone(row["witness"])
        exact = audit(SAME, SWAP, budget=0)
        self.assertEqual(exact["witness_source"], "exact")
        self.assertFalse(exact["probe"]["found"])
        self.assertTrue(exact["witness"])
        self.assertIsNone(audit(SAME, SWAP, budget=0, probe_only=True)["checks"])

    def test_positive_budget_can_miss(self):
        explored = [audit(SAME, SWAP, seed=i, budget=1, probe_only=True) for i in range(16)]
        self.assertEqual({x["status"] for x in explored}, {"counterexample", "inconclusive"})

    def test_no_false_alarm_and_costs(self):
        counts = {"W1": 0, "W2": 1}
        seen = []
        def obs(ids):
            seen.append(ids)
            return {"A": F(5 + len(ids), 2)}
        record = probe(counts, obs, obs, budget=5)
        self.assertFalse(record["found"])
        self.assertEqual(record["calls"], 6)
        self.assertEqual(len(seen), 2 * record["calls"])
        self.assertEqual(record["replays"], 0)

    def test_aggregate_access_only_and_bisection(self):
        counts = {f"W{i}": i for i in range(1, 31)}
        for wrong in counts:
            calls = []
            def near(keys):
                calls.append(keys)
                return {"A": 9 + len(keys) + int(wrong in keys)}
            def truth(keys):
                return {"A": 9 + len(keys)}
            record = probe(counts, near, truth, budget=24)
            self.assertTrue(record["found"])
            self.assertEqual(record["witness"]["work_id"], wrong)
            self.assertLessEqual(record["steps"], (len(counts) - 1).bit_length())
            self.assertEqual(record["calls"], len(calls))
            self.assertEqual(record["calls"], 2 + record["steps"] + record["rounds"])
            self.assertEqual(calls[-1], (wrong,))

    def test_oracle_guard_conditions(self):
        good = lambda ids: {"G": F(1, 2)}
        bad = lambda ids: {"G": 0.5}
        with self.assertRaises(ValueError):
            probe({"w": 0}, bad, good)
        with self.assertRaises(ValueError):
            probe({"w": 0}, good, good, budget=-1)
        with self.assertRaises(ValueError):
            probe({"w": 0}, lambda ids: {"G": 0} if not ids else {}, good)
        with self.assertRaises(ValueError):
            probe({}, good, good)
        o = oracle({}, {"w": 0})
        with self.assertRaises(ValueError):
            o(("w", "w"))

    def test_nonlinear_replay_is_rejected(self):
        # This oracle has no changes on any singleton, but a hit on a set of 2.
        # The solver must not claim that a singleton explains the pair.
        with self.assertRaises(ValueError):
            probe({"a": 0, "b": 0}, lambda s: {"A": int(len(s) == 2)},
                  lambda s: {"A": 0}, seed=1, budget=64)

    def test_one_draw_bound_by_enumeration(self):
        for vector in itertools.product((-2, -1, 0, 1, 2), repeat=4):
            if not any(vector):
                continue
            missed = sum(sum(v * r for v, r in zip(vector, mask)) == 0
                         for mask in itertools.product((0, 1), repeat=4))
            self.assertLessEqual(missed, 8)

    def test_sweep(self):
        data = [SAME]
        suite = [SWAP, Candidate("ok", "equal", canonical("equal"))]
        report = bench(data, suite)
        result = sweep(data, suite, report)
        self.assertEqual(len(result["rows"]), 8)
        hits = [r["probe_hit"] for r in result["rows"] if r["id"] == "cancel"]
        self.assertEqual(hits, sorted(hits))
        self.assertEqual(sum(r["probe_hit"] for r in result["rows"] if r["id"] == "ok"), 0)
        for seed in range(64):
            row = audit(SAME, SWAP, seed=seed, budget=1)
            self.assertEqual(row["point"]["first"], 1)
        report["rows"][0]["probe"]["sets"] = []
        with self.assertRaises(AssertionError):
            sweep(data, suite, report)

    def test_default_projection_matches_independent_simulator(self):
        data = [snapshot()]
        suite = stress() + hand()
        report = bench(data, suite)
        result = sweep(data, suite, report)
        self.assertEqual(len(result["rows"]), len(suite) * 4)


class CommandTests(unittest.TestCase):
    def run_cli(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            status = main(list(map(str, argv)))
        return status, out.getvalue(), err.getvalue()

    def test_cli_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            sql = root / "x.sql"
            jsonl = root / "items.jsonl"
            sql.write_text(canonical("author"), encoding="utf-8")
            self.assertEqual(self.run_cli(["audit", "--policy", "author", "--sql-file", sql])[0], 0)
            self.assertEqual(self.run_cli(["audit", "--policy", "equal", "--sql-file", sql])[0], 1)
            self.assertEqual(self.run_cli(["probe", "--policy", "author", "--sql-file", sql])[0], 3)
            sql.write_text("SELECT bad", encoding="utf-8")
            self.assertEqual(self.run_cli(["audit", "--policy", "author", "--sql-file", sql])[0], 2)
            raw = dumps({"id":"ok", "policy":"author", "sql":canonical("author")})
            raw += "\n" + dumps({"id":"bad", "policy":"full", "sql":""}) + "\n"
            jsonl.write_text(raw, encoding="utf-8")
            result = root / "results.json"
            args = ["bench", "--split", "dev", "--out", result, "--candidates", jsonl]
            self.assertEqual(self.run_cli(args)[0], 0)
            self.assertEqual(self.run_cli(args)[0], 2)
            rows = loads(result.read_bytes())
            self.assertEqual(rows["summary"][0]["unsupported"], 1)
            verify = ["verify", "--report", result, "--candidates", jsonl]
            self.assertEqual(self.run_cli(verify)[0], 0)
            rows["rows"][0]["status"] = "fail"
            result.write_text(dumps(rows), encoding="utf-8")
            self.assertEqual(self.run_cli(verify)[0], 2)
            jsonl.write_text(raw * 2, encoding="utf-8")
            self.assertEqual(self.run_cli(["bench", "--split", "dev", "--candidates", jsonl])[0], 2)

    def test_cli_custom(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "custom.json"
            save(p, {"schema":"sharecheck.data.v1", "id":"fixture", "source":{},
                     "works":[w.record() for w in SAME.works]})
            status, stdout, _ = self.run_cli(["clarify", "--data", p])
            self.assertEqual(status, 0)
            self.assertEqual(loads(stdout)["split"], "fixture")
            self.assertEqual(self.run_cli(["demo"])[0], 0)
