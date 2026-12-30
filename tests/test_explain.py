from __future__ import annotations

from contextlib import redirect_stdout
import io
from pathlib import Path
import unittest
from unittest.mock import patch

from sharecheck import Snapshot, Work, materialize, read_snapshot, snapshot
from sharecheck.catalogue import canonical
from sharecheck.explain import explain, format_text, main

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
SQL = (EXAMPLES / "qwen-author.sql").read_text()
ONE = read_snapshot((EXAMPLES / "qwen-one.json").read_bytes())


class ExplainTests(unittest.TestCase):
    def test_single_example_cannot_identify_implementation(self):
        result = explain(ONE, SQL, policy="author")
        self.assertEqual(result["status"], "fail")
        self.assertEqual(result["matches"], ["equal", "link"])
        self.assertEqual(result["witness"]["source"], "direct_comparison")
        self.assertTrue(result["comparisons"]["author"]["checks"]["combined"])
        self.assertIn("无法区分", format_text(result))

    def test_single_materialization_disambiguates_on_full_snapshot(self):
        with patch("sharecheck.explain.materialize", wraps=materialize) as run:
            result = explain(snapshot("holdout-eng"), SQL, policy="author")
        self.assertEqual(run.call_count, 1)
        self.assertEqual(result["matches"], ["link"])
        self.assertEqual(result["comparisons"]["author"]["different_works"], 42)
        self.assertEqual(result["witness"]["work_id"], "W4283583122")
        self.assertIn("合同要求增加 1/2", format_text(result))

    def test_no_business_rule_is_inferred(self):
        result = explain(snapshot(), canonical("author"))
        self.assertEqual(result["matches"], ["author"])
        self.assertEqual(result["status"], "policy_required")
        self.assertEqual(result["clarification"]["n_works"], 1)
        self.assertIn("W4401683907", format_text(result))
        self.assertIsNone(result["witness"])

    def test_all_rules_indistinguishable(self):
        s = Snapshot("one", (Work("W1", 1, ()),), {})
        result = explain(s, canonical("full"))
        self.assertEqual(len(result["matches"]), 4)
        self.assertEqual(len(result["clarification"]["unresolved"]), 6)
        self.assertEqual(result["status"], "policy_required")
        self.assertEqual(explain(s, canonical("full"), policy="link")["status"], "pass")

    def test_outside_catalogue_and_unsupported(self):
        s = Snapshot("one", (Work("W1", 1, ()),), {})
        missing = explain(s, canonical("full") + " WHERE 0", policy="author")
        self.assertEqual(missing["matches"], [])
        self.assertEqual(missing["status"], "fail")
        self.assertIn("缺组", format_text(missing))
        invalid = explain(ONE, "SELECT 1", policy="author")
        self.assertEqual(invalid["status"], "unsupported")
        self.assertIn("work_id", format_text(invalid))
        self.assertFalse(invalid["comparisons"])
        with self.assertRaises(ValueError):
            explain(ONE, SQL, policy="guess")

    def test_cli_codes_and_machine_output(self):
        args = ["--data", str(EXAMPLES / "qwen-one.json"), "--sql-file",
                str(EXAMPLES / "qwen-author.sql")]
        for policy, code in (("author", 1), ("link", 0), (None, 3)):
            buf = io.StringIO()
            with redirect_stdout(buf):
                status = main([*args, "--json", *(["--policy", policy] if policy else [])])
            self.assertEqual(status, code)
            self.assertIn("sharecheck.explain.v1", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
