"""Independent tests for the deterministic, post-hoc methods."""
from __future__ import annotations

from fractions import Fraction as F
from itertools import combinations, product
import unittest

from sharecheck.certificate import _masks, _run_plan, certify, partition
from sharecheck.contract import reference
from sharecheck.data import snapshot
from sharecheck.probe import aggregate, oracle


def run(amounts, a, b, method="blocks"):
    reads = []

    def observe(ids):
        assert len(ids) == len(set(ids)) and set(ids) <= amounts.keys()
        reads.append(ids)
        return aggregate(a, {w: v + (w in ids) for w, v in amounts.items()})

    result = certify(amounts, observe, b, method=method, assume_nonnegative_linear=True)
    assert reads[0] == () and result["calls"] == len(reads)
    assert result["calls"] == 1 + result["rounds"] + result["steps"] + result["replays"]
    if result["witness"]:
        assert reads[-1] == (result["witness"]["work_id"],)
    return result


class CertificateTests(unittest.TestCase):
    def test_observe_every_small_nonnegative_allocation(self):
        # All 3^6 nonnegative candidates over two facts and three groups.
        amounts = {"a": 0, "b": 0}
        b = {("a", "x"): F(1, 2), ("b", "y"): F(1)}
        keys = tuple(product(amounts, "xyz"))
        for raw in product((0, 1, 2), repeat=len(keys)):
            a = {k: F(v, 2) for k, v in zip(keys, raw) if v}
            r = run(amounts, a, b)
            self.assertEqual(r["status"], "certified" if a == b else "counterexample")
            if a != b:
                wid = r["witness"]["work_id"]
                self.assertTrue(any(a.get((wid, g)) != b.get((wid, g)) for g in "xyz"))

    def test_cross_institution_leakage(self):
        amounts = {"a": 3, "b": 3}
        expected = {("a", "x"): F(1), ("b", "y"): F(1)}
        actual = {("a", "y"): F(1), ("b", "x"): F(1)}
        self.assertEqual(run(amounts, actual, expected, "all")["status"], "inconclusive")
        witness = run(amounts, actual, expected)
        self.assertEqual(witness["status"], "counterexample")
        self.assertEqual(witness["first_difference"]["mask"], "block/0/bit/0")

    def test_overlapping_support_needs_separate_blocks(self):
        amounts = {k: 1 for k in "abcde"}
        b = {(w, g): F(1, 2) for w in amounts for g in "xy"}
        a = {**b}
        for w, direction in zip("bcde", (1, -1, -1, 1)):
            a[w, "x"] += F(direction, 4)
            a[w, "y"] -= F(direction, 4)
        for method in ("all", "code"):
            trial = run(amounts, a, b, method)
            self.assertEqual(trial["status"], "inconclusive")
        self.assertEqual(run(amounts, a, b)["status"], "counterexample")
        self.assertEqual(run(amounts, b, b)["calls"], 6)

    def test_single_work_and_unsuccessful_screen(self):
        amounts = {"w": 0}
        b = {("w", "g"): F(1)}
        for method in ("code", "all", "blocks"):
            self.assertEqual(run(amounts, b, b, method)["calls"], 2)
            self.assertEqual(run(amounts, {}, b, method)["calls"], 3)
        self.assertEqual(run(amounts, b, b, "code")["status"], "inconclusive")

    def test_many_exposed_columns_one_block(self):
        amounts = {f"w{i}": 0 for i in range(129)}
        b = {(w, w): F(1) for w in amounts}
        self.assertEqual(run(amounts, b, b)["calls"], 10)
        for w in ("w1", "w128", "w55"):
            a = dict(b)
            a[w, w] = F(1, 5)
            self.assertEqual(run(amounts, a, b)["witness"]["work_id"], w)

    def test_global_codes_separate_every_pair(self):
        ids = tuple(f"w{i:03d}" for i in range(1, 256))
        masks = [set(m) for _, m in _masks(ids, "code", ())]
        self.assertEqual(len(masks), 8)
        codes = [tuple(w in mask for mask in masks) for w in ids]
        self.assertTrue(all(any(code) for code in codes))
        self.assertEqual(len(set(codes)), len(ids))
        data = {w: 0 for w in ids[:10]}
        b = {(w, "x"): F(1, 2) for w in data}
        for i, j in combinations(data, 2):
            a = {**b, (i, "x"): F(1, 4), (j, "x"): F(3, 4)}
            self.assertIsNotNone(run(data, a, b, "code")["witness"])

    def test_partition_consistency_and_cost(self):
        for split in ("dev", "holdout-cs", "holdout-econ", "holdout-eng"):
            data = snapshot(split)
            ids = tuple(sorted(data.ids))
            b = reference(data, "author")
            blocks = partition(ids, b)
            self.assertEqual(sorted(w for row in blocks for w in row), list(ids))
            for row in blocks:
                used = [g for w, g in b if w in row]
                self.assertEqual(len(used), len(set(used)))
            count = sum(1 + (len(row) - 1).bit_length() for row in blocks)
            self.assertLessEqual(count, len(ids))
            self.assertEqual(len(list(_masks(ids, "blocks", blocks))), count)

    def test_nonnegativity_is_necessary(self):
        # A signed perturbation on 00/01/10/11 is invisible to the entire plan.
        # This tests the premise, without ever passing a false promise to certify().
        amounts = dict.fromkeys("abcd", 1)
        b = {(w, w): F(1) for w in amounts}
        a = dict(b)
        for w, d in zip(amounts, (1, -1, -1, 1)):
            a[w, "a"] = a.get((w, "a"), 0) + F(d)
        self.assertTrue(any(v < 0 for v in a.values()))
        ids = tuple(amounts)
        masks = [()] + [m for _, m in _masks(ids, "blocks", partition(ids, b))]
        for mask in masks:
            self.assertEqual(oracle(a, amounts)(mask), oracle(b, amounts)(mask))
        with self.assertRaisesRegex(ValueError, "independent guarantee"):
            certify(amounts, oracle(a, amounts), b)

    def test_invalid_inputs(self):
        amounts = {"w": 1}
        b = {("w", "g"): F(1)}
        trusted = dict(assume_nonnegative_linear=True)
        for output in ({"g": 1.0}, {"g": -1}, {"g": True}):
            with self.assertRaises(ValueError):
                certify(amounts, lambda _: output, b, **trusted)
        for bad in ({}, {("w", "g"): 1.0}, {("u", "g"): F(1)}, {("w", "g"): -1}):
            with self.assertRaises(ValueError):
                certify(amounts, oracle(b, amounts), bad, **trusted)
        for callback in (lambda ids: {} if ids else {"g": 1},
                         lambda ids: {"g": 0 if ids else 1},
                         lambda ids: {"g": 3 if ids else 2}):
            with self.assertRaises(ValueError):
                certify(amounts, callback, b, **trusted)
        with self.assertRaisesRegex(ValueError, "invalid plan"):
            _run_plan(amounts, oracle(b, amounts), b, method="blocks", plan=[("bad", ("w", "w"))])

    def test_replay_must_agree(self):
        values = iter((1, 3, 4))
        with self.assertRaisesRegex(ValueError, "replay"):
            certify({"w": 1}, lambda _: {"x": next(values)}, {("w", "x"): F(1)},
                    assume_nonnegative_linear=True)


if __name__ == "__main__":
    unittest.main()
