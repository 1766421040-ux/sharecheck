from __future__ import annotations
import itertools
import unittest
from fractions import Fraction as F
from pathlib import Path

from sharecheck import (Candidate, Snapshot, Unsupported, Work, audit, clarify, load_candidates,
                        materialize, reference, shares, snapshot)
from sharecheck.catalogue import canonical, hand, stress
from sharecheck.data import POLICIES, UNKNOWN as X, dumps, loads, read_snapshot
from sharecheck.evaluate import replay, weak_checks
from sharecheck.probe import aggregate

ROOT = Path(__file__).resolve().parents[1]
A, B = "I10", "I20"
DEMO = Snapshot("fixture", (
    Work("W1", 2, ((A,), (B,), (A, B)), (("T1", "17"), ("T2", "17"))),
    Work("W2", 0, ((), (A,))),
    Work("W3", 4, ()),
), {})


class InputChecks(unittest.TestCase):
    def test_bad_work(self):
        for raw in [("WX", 0, ()), ("W1", True, ()), ("W1", 1.5, ()), ("W1", -1, ()),
                    ("W1", 2**63, ()), ("W1", 1, ((A, A),)), ("W1", 1, ((X,),)),
                    ("W1", 0, (), (("T1", "17"), ("T1", "18")))]:
            with self.subTest(row=raw), self.assertRaises(ValueError):
                Work(*raw)

    def test_bad_inputs(self):
        with self.assertRaises(ValueError):
            Snapshot("dup", DEMO.works * 2, {})
        with self.assertRaises(ValueError):
            Snapshot("empty", (), {})
        with self.assertRaises(ValueError):
            Candidate("a b", "full", "")
        with self.assertRaises(ValueError):
            Candidate("x", "guess", "")
        with self.assertRaises(ValueError):
            loads('{"id": "a", "id": "b"}')
        with self.assertRaises(ValueError):
            loads('{"v": NaN}')

    def test_read(self):
        doc = {"schema": "sharecheck.data.v1", "id": DEMO.id, "source": {},
               "works": [w.record() for w in DEMO.works]}
        self.assertEqual(read_snapshot(dumps(doc).encode()).works, DEMO.works)
        with self.assertRaises(ValueError):
            read_snapshot(dumps(doc).encode(), expected_id="another")
        doc["works"][0]["byline"] = ["I1"]
        with self.assertRaises(ValueError):
            read_snapshot(dumps(doc).encode())


class PolicyTests(unittest.TestCase):
    def test_witness(self):
        work = Work("W1", 0, ((A,), (A, B), (A,)))
        self.assertEqual(shares(work, "full"), {A: 1, B: 1})
        self.assertEqual(shares(work, "equal"), {A: F(1, 2), B: F(1, 2)})
        self.assertEqual(shares(work, "author"), {A: F(5, 6), B: F(1, 6)})
        self.assertEqual(shares(work, "link"), {A: F(3, 4), B: F(1, 4)})
        with self.assertRaises(ValueError):
            shares(work, "unused")

    def test_missing(self):
        w = Work("W1", 0, ((), (), (A,)))
        self.assertEqual(shares(w, "author"), {X: F(2, 3), A: F(1, 3)})
        self.assertEqual(shares(w, "equal"), {X: F(1, 2), A: F(1, 2)})
        for p in POLICIES:
            self.assertEqual(shares(Work("W1", 1, ()), p), {X: 1})

    def test_all_small_relations(self):
        # 1 + 4 + 16 + 64 distinct ordered byline patterns, including blanks.
        positions = [(), (A,), (B,), (A, B)]
        shapes = [seq for n in range(4) for seq in itertools.product(positions, repeat=n)]
        data = Snapshot("enumerate", tuple(Work(f"W{i+1}", i, v) for i, v in enumerate(shapes)), {})
        self.assertEqual(len(data.works), 85)
        for p in POLICIES:
            with self.subTest(p=p):
                w = materialize(data, canonical(p))
                self.assertEqual(w, reference(data, p))
                for work in data.works:
                    spec = shares(work, p)
                    self.assertEqual(sum(spec.values()), len(spec) if p == "full" else 1)

    def test_data_and_examples(self):
        dev = snapshot()
        self.assertEqual(dev.summary()["n_works"], 200)
        self.assertEqual(dev.summary()["n_empty"], 2)
        self.assertEqual(load_candidates(ROOT / "examples" / "hand.jsonl"), hand())
        for entry in stress():
            row = audit(dev, entry)
            self.assertTrue(row["checks"]["current"])
            self.assertFalse(row["checks"]["exact"])
            self.assertTrue(row["probe"]["found"])
            self.assertEqual(row["witness_source"], "probe")


class SQLChecks(unittest.TestCase):
    def test_folds_repeats(self):
        sql = ("SELECT work_id, '__UNKNOWN__' AS institution_id, 1 AS num, 3 AS den FROM works "
               "UNION ALL SELECT work_id, '__UNKNOWN__', 2, 3 FROM works;")
        self.assertEqual(materialize(DEMO, sql), {(k, X): 1 for k in DEMO.ids})

    def test_table_level_read(self):
        rows = materialize(DEMO, "SELECT work_id, '__UNKNOWN__' AS institution_id, 1 AS num, "
                                 "(SELECT COUNT(*) FROM works) AS den FROM works")
        self.assertEqual(set(rows.values()), {F(1, 3)})

    def test_invalid_rows(self):
        for fields in [("'W7'", "'I10'", "1", "1"), ("'W1'", "'I333'", "1", "1"),
                       ("NULL", "'I10'", "1", "1"), ("'W1'", "NULL", "1", "1"),
                       ("'W1'", "'I10'", "1", "0"), ("'W1'", "'I10'", "1", "1.0"),
                       ("'W1'", "'I10'", "'1'", "2"), ("'W1'", "'I10'", "0", "1"),
                       ("'W1'", "'I10'", "1", "-1")]:
            sql = "SELECT %s work_id, %s institution_id, %s num, %s den" % fields
            with self.subTest(sql=sql), self.assertRaises(Unsupported):
                materialize(DEMO, sql)

    def test_refuse_access_outside_contract(self):
        for query in ["", "SELECT 1", "SELECT work_id, citations FROM works",
                      "SELECT 1; SELECT 2", "PRAGMA schema_version", "DELETE FROM works",
                      "SELECT name FROM sqlite_master", "SELECT random()",
                      "SELECT current_timestamp", "SELECT 'a'" + " " * 17000]:
            with self.subTest(sql=query[:40]):
                row = audit(DEMO, Candidate("bad", "full", query))
                self.assertEqual(row["status"], "unsupported")
                self.assertTrue(row["error"])
                self.assertIsNone(row["checks"])
        self.assertEqual(materialize(DEMO, canonical("link")), reference(DEMO, "link"))

    def test_finite_empty_not_refused(self):
        sql = "SELECT work_id, '__UNKNOWN__' institution_id, 1 num, 1 den FROM works WHERE 1=0"
        row = audit(DEMO, Candidate("none", "full", sql))
        self.assertEqual(row["status"], "fail")
        self.assertFalse(row["witness"]["groups"][0]["actual_present"])

    def test_missing_group_not_zero(self):
        data = Snapshot("fixture", (Work("W1", 0, ((A,),)),), {})
        exact = reference(data, "author")
        self.assertEqual(aggregate(exact, data.citations), {A: 0})
        checks = weak_checks(data, {}, exact)
        self.assertFalse(checks["current"])
        self.assertTrue(checks["total"])
        self.assertFalse(replay(data, {}, exact, "W1")["groups"][0]["actual_present"])

    def test_false_member_of_global_dictionary_is_a_wrong_allocation(self):
        sql = "SELECT work_id, 'I20' institution_id, 1 num, 1 den FROM works"
        self.assertEqual(audit(DEMO, Candidate("drift", "full", sql))["status"], "fail")


class ClarificationTests(unittest.TestCase):
    def test_all_bindings_unresolved(self):
        data = Snapshot("one", (Work("W1", 0, ((A,),)),), {})
        result = clarify(data)
        self.assertEqual(result["n_works"], 0)
        self.assertEqual(len(result["unresolved"]), 6)
        self.assertEqual(clarify(data, ["author"])["unresolved"], [])
        for selection in ([], ["bad"], ["full", "full"]):
            with self.assertRaises(ValueError):
                clarify(data, selection)

    def test_single_minimum_and_tiebreak(self):
        result = clarify(snapshot())
        self.assertEqual((result["n_works"], result["cost"]), (1, 4))
        self.assertEqual(result["evidence"][0]["work_id"], "W4401683907")
        self.assertEqual(len(result["evidence"][0]["separates"]), 6)

    def test_against_enumeration(self):
        shapes = [((A,),), ((A,), (B,)), ((A,), (A,), (B,)), ((A, B), (A,), ()),
                  ((A,), (A, B), (A,)), ((A,), (B, B + "1")), ((A,), (A,), (B,))]
        for width in range(1, len(shapes) + 1):
            data = Snapshot("tiny", tuple(Work(f"W{wid+1}", 0, r)
                                            for wid, r in enumerate(shapes[:width])), {})
            for n in range(1, 5):
                for ps in itertools.combinations(POLICIES, n):
                    def separated(subset):
                        return {(a, b) for a, b in itertools.combinations(ps, 2)
                                if any(shares(w, a) != shares(w, b) for w in subset)}
                    target = separated(data.works)
                    truth = min((k, sum(w.reading_cost for w in subset),
                                 sorted(w.work_id for w in subset)) for k in range(width + 1)
                                for subset in itertools.combinations(data.works, k)
                                if separated(subset) == target)
                    result = clarify(data, ps)
                    self.assertEqual((result["n_works"], result["cost"],
                                      [e["work_id"] for e in result["evidence"]]), truth)
