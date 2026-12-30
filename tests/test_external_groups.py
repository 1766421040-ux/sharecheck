"""Reporting keys are observable even when a whole coefficient row is zero."""
from fractions import Fraction as F
import unittest

from sharecheck.anchor import certify as anchor
from sharecheck.certificate import certify
from sharecheck.probe import oracle

AMOUNTS = {"W1": 3}
TARGET = {("W1", "I1"): F(1)}
TRUST = {"assume_nonnegative_linear": True}


def evaluate(method, read):
    if method == "anchor":
        return anchor(AMOUNTS, read, TARGET, **TRUST)
    return certify(AMOUNTS, read, TARGET, method=method, **TRUST)


class ExternalGroupTests(unittest.TestCase):
    def test_fixed_extra_zero_row_is_reported_not_certified(self):
        def read(ids):
            return {"I1": 3 + len(ids), "__UNKNOWN__": 0}

        for method in ("all", "code", "blocks", "anchor"):
            with self.subTest(method=method):
                row = evaluate(method, read)
                self.assertEqual(row["status"], "current_disagreement")
                self.assertFalse(row["current_agreement"])
                self.assertEqual(row["current_key_difference"],
                                 {"candidate_only": ["__UNKNOWN__"], "contract_only": []})
                self.assertEqual(row["calls"], 2)
                self.assertEqual(row["replays"], 0)
                self.assertIsNone(row["witness"])
                if method == "anchor":
                    self.assertEqual(row["method"], "blocks")
                    self.assertTrue(row["anchor_fallback"])

    def test_extra_zero_rows_on_native_anchor_plan(self):
        counts = {"a": 3, "b": 0, "c": 0, "d": 1, "e": 1}
        expected = {("a", "X"): 1, ("b", "X"): 1, ("c", "X"): 1,
                    ("d", "Y"): 1, ("e", "Z"): 1}
        base = oracle(expected, counts)
        row = anchor(counts, lambda ids: {**base(ids), "Q": F(0), "P": 0}, expected, **TRUST)
        self.assertEqual((row["method"], row["status"]), ("anchor", "current_disagreement"))
        self.assertEqual(row["current_key_difference"]["candidate_only"], ["P", "Q"])
        self.assertEqual(row["calls"], 4)
        self.assertIsNone(row["witness"])

    def test_offset_is_not_mistaken_for_a_zero_key_difference(self):
        for method in ("blocks", "anchor"):
            for offset, extra in ((1, {}), (1, {"tag": 0}), (0, {"tag": 1})):
                def read(ids):
                    return {"I1": 3 + len(ids) + offset, **extra}

                with self.subTest(method=method, offset=offset, extra=extra):
                    with self.assertRaisesRegex(ValueError, "intercept"):
                        evaluate(method, read)

    def test_an_intermittent_zero_group_is_invalid(self):
        def read(ids):
            return {"I1": 3 + len(ids), **({"extra": 0} if ids else {})}

        for method in ("all", "code", "blocks", "anchor"):
            with self.subTest(method=method), self.assertRaisesRegex(ValueError, "group universe"):
                evaluate(method, read)

    def test_omitted_group_of_a_zero_citation_work_has_a_real_witness(self):
        row = certify({"W1": 0}, lambda ids: {}, TARGET, **TRUST)
        self.assertEqual(row["status"], "counterexample")
        g, = row["witness"]["groups"]
        self.assertFalse(g["actual_present"])
        self.assertTrue(g["expected_present"])
        self.assertEqual((g["actual_delta"], g["expected_delta"]), ("0", "1"))

    def test_legitimate_zero_group_matches_if_keys_and_responses_match(self):
        row = certify({"W1": 0}, lambda ids: {"I1": len(ids)}, TARGET, **TRUST)
        self.assertEqual(row["status"], "certified")
        self.assertNotIn("current_key_difference", row)


if __name__ == "__main__":
    unittest.main()
