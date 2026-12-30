"""Tie the worked example to the original prompt ID and unchanged SQL bytes."""
from fractions import Fraction
from pathlib import Path
import unittest

from sharecheck import Candidate, audit, materialize, read_snapshot, reference
from sharecheck.data import load_candidates, load_splits, loads
from tools.extract_work import select

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"


class RecordedCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.items = load_candidates(EXAMPLES / "qwen.jsonl")
        cls.c = next(s for s in cls.items if s.id == "q3_english_author")
        cls.one = read_snapshot((EXAMPLES / "qwen-one.json").read_bytes())

    def test_exact_source(self):
        self.assertEqual(len(self.items), 16)
        self.assertEqual((EXAMPLES / "qwen.jsonl").read_bytes(),
                         (ROOT / "model/evidence/candidates.jsonl").read_bytes())
        self.assertEqual((EXAMPLES / "qwen-author.sql").read_bytes(), self.c.sql.encode())
        self.assertEqual(self.c.policy, "author")
        self.assertEqual(loads((EXAMPLES / "qwen-one.json").read_bytes()),
                         select("holdout-eng", "W4283583122"))

    def test_equal_current_but_wrong_institution_shares(self):
        row = audit(self.one, self.c)
        self.assertTrue(row["checks"]["combined"])
        self.assertFalse(row["checks"]["exact"])
        self.assertEqual(row["status"], "fail")
        self.assertEqual(row["witness"]["work_id"], "W4283583122")
        wanted = {"I110525433": "1/4", "I2801771032": "1/4", "I3123046734": "1/2"}
        self.assertEqual({g["institution_id"]: g["expected_delta"] for g in row["witness"]["groups"]},
                         wanted)
        self.assertTrue(all(g["actual_delta"] == "1/3" for g in row["witness"]["groups"]))

    def test_alternative_policy_does_not_change_primary_label(self):
        for s, n in zip(load_splits("all"), (26, 22, 21, 42)):
            with self.subTest(split=s.id):
                row = audit(s, self.c)
                self.assertEqual(row["status"], "fail")
                self.assertEqual(row["different_works"], n)
                self.assertFalse(row["checks"]["current"])
                self.assertTrue(row["checks"]["per_work"])
                self.assertTrue(row["checks"]["support"])
                self.assertEqual(materialize(s, self.c.sql), reference(s, "link"))

    def test_declared_policy_changes_which_answer_counts(self):
        row = audit(self.one, Candidate("different_question", "link", self.c.sql))
        self.assertEqual(row["status"], "pass")
        self.assertEqual(sum(reference(self.one, "author").values(), Fraction()), Fraction(1))


if __name__ == "__main__":
    unittest.main()
