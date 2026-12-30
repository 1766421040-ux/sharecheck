"""Deterministic local tests only. No model or database is opened."""
import copy
from contextlib import redirect_stdout
import io
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import collect as c
from prompts import DECODE, FORMATS, POLICIES, requests


def sample():
    jobs = requests()
    plan = {"requests": jobs, "decode": DECODE}
    rows = [{"id": j["id"], "request_sha256": c.signature(j),
             "prompt": c.expected_prompt(j), "input_tokens": 100, "output_tokens": 2,
             "finish": "stop", "raw": "Select 1;", "inference_ms": 40} for j in jobs]
    return plan, rows


class Collect(unittest.TestCase):
    def test_grid_and_no_history(self):
        jobs = requests()
        self.assertEqual(len(jobs), 16)
        self.assertEqual(len({j["id"] for j in jobs}), 16)
        self.assertEqual({(j["style"], j["policy"]) for j in jobs},
                         {(f, p) for f in FORMATS for p in POLICIES})
        for j in jobs:
            self.assertEqual([m["role"] for m in j["messages"]], ["system", "user"])
            self.assertNotIn("cited_by_count", j["messages"][0]["content"])
            self.assertIn("__UNKNOWN__", j["messages"][1]["content"])
            self.assertEqual(j["messages"][0]["content"].count("CREATE TABLE "), 4)

    def test_plain_and_single_fence(self):
        self.assertEqual(c.extract(" seLect 1;\n", "stop"), ("seLect 1", "plain"))
        f = "`" * 3
        for language in ["", "sql", "SQLITE"]:
            content = f + language + "\r\nWITH x AS (SELECT 3) SELECT * FROM x;\r\n" + f
            self.assertEqual(c.extract(content, "stop"), ("WITH x AS (SELECT 3) SELECT * FROM x", "fence"))
            self.assertEqual(c.extract(content + "\n" + content, "stop"), ("", "envelope"))
            self.assertEqual(c.extract("SQL:\n" + content, "stop"), ("", "envelope"))

    def test_data_retention(self):
        plan, rows = sample()
        rows[0].update(finish="length", output_tokens=768)
        rows[1].update(raw="")
        rows[2].update(raw="SELECT 1; SELECT 2;")
        copy_before = copy.deepcopy(rows)
        out = c.validate(plan, rows)
        self.assertEqual(rows, copy_before)
        self.assertEqual([r["extract"] for r in out[:3]], ["cutoff", "empty", "semicolon"])
        self.assertEqual([r["sql"] for r in out[:3]], [""] * 3)
        self.assertEqual(c.summary(rows, out)["nonempty_candidates"], 13)
        self.assertEqual(len(out), len(rows))

    def test_syntax_is_not_repaired(self):
        self.assertEqual(c.extract("SELECT xx FROM", "stop"), ("SELECT xx FROM", "plain"))
        self.assertEqual(c.extract("SELECTED", "stop"), ("", "prefix"))
        self.assertEqual(c.extract("SELECT ';'", "stop"), ("", "semicolon"))
        self.assertEqual(c.extract("SELECT 1;;", "stop"), ("", "semicolon"))

    def test_order_and_prompt(self):
        plan, rows = sample()
        for changes in ({"id": "other"}, {"request_sha256": "bad"}, {"prompt": "changed"},
                        {"finish": "length"}, {"output_tokens": 769}, {"input_tokens": True}):
            changed = copy.deepcopy(rows)
            changed[2].update(changes)
            with self.assertRaises(ValueError):
                c.validate(plan, changed)
        with self.assertRaises(ValueError):
            c.validate(plan, rows[:-1])
        with self.assertRaises(ValueError):
            c.validate(plan, list(reversed(rows)))

    def test_file_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            plan, rows = sample()
            plan = c.specification()
            c.write(folder / "plan.json", plan)
            candidates = c.validate(plan, rows)
            c.export(folder / "raw.jsonl", rows)
            c.export(folder / "candidates.jsonl", candidates)
            files = {n: c.digest(folder / n) for n in ("raw.jsonl", "candidates.jsonl")}
            c.write(folder / "receipt.json",
                    {"plan_sha256": c.digest(folder / "plan.json"), "files": files,
                     "summary": c.summary(rows, candidates)})
            with redirect_stdout(io.StringIO()):
                c.verify(folder / "plan.json", folder)
                c.verify(folder / "plan.json", folder, folder / "rebuilt.jsonl")
            self.assertEqual(c.digest(folder / "rebuilt.jsonl"), files["candidates.jsonl"])
            with self.assertRaises(FileExistsError):
                c.export(folder / "raw.jsonl", [])
            with (folder / "raw.jsonl").open("a", encoding="utf-8") as f:
                f.write(" ")
            with self.assertRaises(ValueError):
                c.verify(folder / "plan.json", folder)


if __name__ == "__main__":
    unittest.main()
