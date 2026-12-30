"""Tests for the post-hoc anchored measurements and their proof obligations."""
from fractions import Fraction as F
from itertools import product
import unittest

from sharecheck.anchor import NoPlan, Plan, certify, make_plan, verify_plan
from sharecheck.contract import reference
from sharecheck.data import POLICIES, snapshot
from sharecheck.probe import oracle


C = {"a": 3, "b": 0, "c": 0, "d": 1, "e": 1}
B = {("a", "X"): 1, ("b", "X"): 1, ("c", "X"): 1, ("d", "Y"): 1, ("e", "Z"): 1}
P = Plan("X", (("a", "d", "e"), ("b", "d"), ("c", "e")))


def compare(amounts, candidate, expected, **kwargs):
    return certify(amounts, oracle(candidate, amounts), expected,
                   assume_nonnegative_linear=True, **kwargs)


def blind(amounts, plan, a, b):
    left, right = oracle(a, amounts), oracle(b, amounts)
    return all(left(mask) == right(mask) for mask in ((), *plan.rows))


class AnchorTests(unittest.TestCase):
    def test_valid_plan_and_exact_call_count(self):
        self.assertEqual(make_plan(C, B), P)
        check = verify_plan(C, B, P)
        self.assertEqual(check["anchors"], 3)
        self.assertEqual(check["min_margin"], 2)
        self.assertEqual(check["isolation_pairs"], 4)
        seen = []
        respond = oracle(B, C)
        def observed(ids):
            seen.append(ids)
            return respond(ids)
        row = certify(C, observed, B, assume_nonnegative_linear=True)
        self.assertEqual(row["status"], "certified")
        self.assertEqual(row["calls"], 4)
        self.assertEqual(seen, [(), *P.rows])

    def test_exhaustive_logical_rows(self):
        # Four possible group rows, including one absent in the reference.
        # Use half-unit integers and a direct dot product, independent of oracle().
        vectors = [tuple(C.values())] + [tuple(int(i in row) for i in C) for row in P.rows]
        def readings(x):
            return tuple(sum(i * j for i, j in zip(x, direction)) for direction in vectors)
        images = [(x, readings(x)) for x in product(range(4), repeat=len(C))]
        for group in ("X", "Y", "Z", "absent"):
            expected = tuple(2 * B.get((i, group), 0) for i in C)
            matches = [x for x, y in images if y == readings(expected)]
            self.assertEqual(matches, [expected])

    def test_false_agreement_without_separation(self):
        swapped = {k: v for k, v in B.items() if k[1] == "X"}
        swapped.update({("d", "Z"): 1, ("e", "Y"): 1})
        broken = Plan("X", (P.rows[0], ("b",), ("c",)))
        self.assertTrue(blind(C, broken, swapped, B))
        with self.assertRaisesRegex(ValueError, "isolating"):
            verify_plan(C, B, broken)
        result = compare(C, swapped, B)
        self.assertTrue(result["current_agreement"])
        self.assertEqual(result["status"], "counterexample")
        self.assertIn(result["witness"]["work_id"], ("d", "e"))
        self.assertEqual(result["calls"], 2 + result["rounds"] + result["steps"])

    def test_zero_margin_alias_and_fallback(self):
        counts = {"a": 1, "b": 0, "c": 1}
        target = {("a", "X"): 1, ("b", "X"): 1, ("c", "Y"): 1}
        trial = {("a", "X"): F(1, 2), ("b", "X"): F(1, 2), ("c", "X"): F(1, 2),
                 ("c", "Y"): 1}
        plan = Plan("X", (("a", "c"), ("b", "c")))
        self.assertTrue(blind(counts, plan, trial, target))
        with self.assertRaisesRegex(ValueError, "margin"):
            verify_plan(counts, target, plan)
        result = compare(counts, trial, target)
        self.assertEqual((result["method"], result["status"]), ("blocks", "counterexample"))
        # With a strictly positive margin only the baseline distinguishes them.
        counts["a"] = 2
        row = compare(counts, trial, target, plan=plan)
        self.assertEqual(row["status"], "current_disagreement")
        self.assertIsNone(row["witness"])
        self.assertTrue(all(oracle(trial, counts)(mask)["X"] - oracle(trial, counts)(())["X"]
                            == 1 for mask in plan.rows))

    def test_nonnegativity_is_an_external_assumption(self):
        signed = dict(B)
        for i, v in zip(C, (0, -1, 1, 1, -1)):
            signed[i, "X"] = B.get((i, "X"), 0) + F(v, 2)
        self.assertEqual(signed["e", "X"], F(-1, 2))
        self.assertTrue(blind(C, P, signed, B))
        with self.assertRaisesRegex(ValueError, "independent guarantee"):
            certify(C, oracle(signed, C), B)

    def test_wrong_masks_rejected_before_observing(self):
        def forbidden(ids):
            self.fail("queried a candidate before validating this plan")
        for bad in (Plan("Y", P.rows), Plan("absent", P.rows), Plan("X", P.rows[:1]),
                    Plan("X", (("d", "e"), *P.rows[1:])),
                    Plan("X", (("a", "a", "d", "e"), *P.rows[1:])),
                    Plan("X", (("a", "f"), *P.rows[1:])),
                    Plan("X", (("a", "d", "e"), ("b",), ("c",)))):
            with self.subTest(plan=bad), self.assertRaises(ValueError):
                certify(C, forbidden, B, plan=bad, assume_nonnegative_linear=True)

    def test_small_degenerate_and_no_available_rows(self):
        for counts, expected in [({"a": 1}, {("a", "X"): 1}),
                                 (dict.fromkeys(C, 0), B),
                                 ({"a": 5, "b": 0}, {("a", "X"): 1, ("b", "X"): 1}),
                                 ({**C, "b": 1, "c": 1}, B)]:
            with self.subTest(amounts=counts):
                with self.assertRaises(NoPlan):
                    make_plan(counts, expected)
                row = compare(counts, expected, expected)
                self.assertEqual((row["method"], row["status"]), ("blocks", "certified"))
                self.assertTrue(row["anchor_fallback"])

    def test_checker_accepts_other_valid_plans(self):
        counts = {"a": 3, "b": 3, "c": 0, "d": 0}
        expected = {("a", "X"): 1, ("b", "X"): 1, ("c", "Y"): 1, ("d", "Z"): 1}
        with self.assertRaises(NoPlan):
            make_plan(counts, expected)
        alternate = Plan("X", (("a", "c"), ("b", "d")))
        self.assertEqual(compare(counts, expected, expected, plan=alternate)["status"], "certified")

    def test_all_snapshots_and_calibration_boundary(self):
        for name, n, slack in (("dev", 60, 203), ("holdout-cs", 65, 345),
                               ("holdout-econ", 68, 5), ("holdout-eng", 52, 132)):
            split = snapshot(name)
            plan = make_plan(split.citations, reference(split, "full"))
            for policy in POLICIES:
                checks = verify_plan(split.citations, reference(split, policy), plan)
                self.assertEqual((checks["anchors"], checks["min_margin"]), (n, slack))
        econ = snapshot("holdout-econ")
        expected = reference(econ, "author")
        counts = econ.citations
        plan = make_plan(counts, expected)
        biggest = max((w for w in counts if (w, plan.group) not in expected), key=counts.get)
        counts[biggest] += 5
        with self.assertRaisesRegex(ValueError, "margin"):
            verify_plan(counts, expected, plan)
        row = compare(counts, expected, expected)
        self.assertEqual((row["method"], row["status"]), ("blocks", "certified"))
