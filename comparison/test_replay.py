"""Checks on the archived v1 replay only. Never start a model or a SQL engine."""
from __future__ import annotations

import argparse
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("comparison_build", ROOT / "build.py")
build = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(build)
PROJECT, REPAIR = ROOT.parent, ROOT.parent / "repair"


class ReplayTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = build.bind(PROJECT, REPAIR)
        cls.cases = {c["id"]: c for c in cls.data["cases"]}
        cls.b = json.loads((REPAIR / "evidence/scores-b.json").read_bytes())
        cls.sql = {key: {"policy": c["policy"], "sql": c["versions"]["b"]["sql"]}
                   for key, c in cls.cases.items()}

    def test_shipped_bytes_and_no_remote_loading(self):
        page = build.render(self.data)
        self.assertEqual(page.encode(), (ROOT / "replay.html").read_bytes())
        self.assertNotIn("script src=", page)
        self.assertNotIn(".innerHTML", page)
        self.assertIn("connect-src 'none'", page)

    def test_two_denominators(self):
        self.assertEqual(len(self.cases), 16)
        retained = [k for k, c in self.cases.items() if c["retained"]]
        self.assertEqual(retained, ["q3_english_full"])
        for v in ("a", "b"):
            self.assertIsNone(self.cases[retained[0]]["versions"][v]["usage"])
            paired = [c["versions"][v] for c in self.cases.values() if not c["retained"]]
            self.assertEqual(len(paired), 15)
            self.assertEqual(sum(x["scores"]["dev"]["status"] == "pass" for x in paired), 0)
            self.assertEqual(sum(x["scores"]["dev"]["status"] == "fail" for x in paired),
                             1 if v == "a" else 3)

    def test_changed_and_unchanged_rows(self):
        arms = self.cases["q3_example_link"]["versions"]
        self.assertEqual(arms["a"]["sql"], arms["base"]["sql"])
        self.assertEqual(arms["b"]["diff"], [[0], [0]])
        self.assertEqual([arms["b"]["scores"][s]["different_works"] for s in build.SPLITS], [2, 0, 1, 2])
        self.assertEqual([s["n_empty"] for s in self.data["snapshots"]], [2, 0, 1, 2])
        self.assertIn("WHERE institution_id != '__UNKNOWN__' OR pos IS NOT NULL", arms["b"]["sql"])

    def test_feedback_corresponds_to_development_witness(self):
        case = self.cases["q3_english_author"]
        row = {"split": "dev", **case["versions"]["base"]["scores"]["dev"]}
        checked = build.check_feedback(case["extra"], row)
        self.assertEqual(checked["work_id"], "W4392263700")
        self.assertEqual(case["versions"]["b"]["scores"]["dev"]["status"], "unsupported")
        checked["groups"][0]["actual_delta"] = "0"
        with self.assertRaises(ValueError):
            build.check_feedback(build.canonical(checked), row)
        with self.assertRaises(ValueError):
            build.check_feedback(case["extra"], {**row, "split": "holdout-eng"})

    def test_missing_or_changed_scores_fail(self):
        for reason in ("missing", "duplicate", "status", "hash", "delta", "counter"):
            with self.subTest(reason=reason), self.assertRaises(ValueError):
                bad = deepcopy(self.b)
                row = next(r for r in bad["rows"] if r["status"] == "fail")
                if reason == "missing":
                    bad["rows"].pop()
                elif reason == "duplicate":
                    bad["rows"].append(row)
                elif reason == "status":
                    row["status"] = "pass"
                elif reason == "hash":
                    row["sql_sha256"] = "a" * 64
                elif reason == "delta":
                    row["witness"]["groups"][0]["actual_delta"] = "1000"
                else:
                    bad["summary"][0]["pass"] += 1
                build.align_scores(bad, self.sql, self.data["snapshots"], "b")

    def test_text_is_not_markup(self):
        fixture = {"text": "</script><script>1</script>\u2028&"}
        page = build.render(fixture)
        self.assertNotIn(fixture["text"], page)
        self.assertEqual(page.count("</script>"), 2)
        self.assertIn("\\u003c/script\\u003e", page)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", type=Path, default=ROOT.parent)
    parser.add_argument("--repair", type=Path)
    args = parser.parse_args()
    PROJECT, REPAIR = args.project, args.repair or args.project / "repair"
    unittest.main(argv=["test_replay"])
