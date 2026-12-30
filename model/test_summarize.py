"""Test score aggregation on synthetic labels only. Does not run any SQL."""
import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from prompts import requests
from summarize import index_scores, report, SPLITS, bind_scores
from hashlib import sha256


def example():
    jobs = requests()
    def record(j, split):
        return {"id": j["id"], "policy": j["policy"], "split": split, "status": "pass",
                "checks": {k: True for k in ("exact", "current", "total", "per_work", "support")},
                "probe": {"found": False}}
    scores = {"rows": [record(j, s) for s in SPLITS for j in jobs]}
    scores["rows"][0]["status"] = "fail"
    scores["rows"][0]["checks"].update(exact=False, total=False)
    scores["rows"][1]["status"] = "unsupported"
    receipt = {"summary": {"input_tokens": 32, "output_tokens": 16, "inference_ms": 1000,
                           "nonempty_candidates": 15}, "wall_ms": 2000, "load_ms": 600}
    return jobs, scores, receipt


class Summary(unittest.TestCase):
    def test_snapshot_counts(self):
        jobs, scores, receipt = example()
        result = report(jobs, scores, receipt, "not-a-real-digest")
        self.assertIn("14 条在四份快照上都通过", result)
        self.assertIn("有 2 条候选", result)
        self.assertIn("| dev | 14 | 1 | 1 | 0 | 1 | 1 | 1 | 1 |", result)

    def test_full_grid(self):
        jobs, scores, _ = example()
        self.assertEqual(len(index_scores(jobs, scores)), len(jobs) * len(SPLITS))
        with self.assertRaises(ValueError):
            index_scores(jobs, {"rows": scores["rows"][1:]})
        with self.assertRaises(ValueError):
            index_scores(jobs, {"rows": scores["rows"] + [scores["rows"][0]]})

    def test_sql_changed_with_same_ids(self):
        jobs, scores, _ = example()
        candidates = [{"id": j["id"], "sql": j["id"]} for j in jobs]
        for row in scores["rows"]:
            row["sql_sha256"] = sha256(row["id"].encode()).hexdigest()
        bind_scores(jobs, scores, candidates)
        candidates[0]["sql"] += " "
        with self.assertRaises(ValueError):
            bind_scores(jobs, scores, candidates)

    def test_disagreements(self):
        jobs, scores, _ = example()
        for change in ({"id": "unregistered"}, {"policy": "another"}, {"status": "pass"},
                       {"status": "maybe"}, {"split": "unseen"}):
            changed = copy.deepcopy(scores)
            changed["rows"][0].update(change)
            with self.assertRaises(ValueError):
                index_scores(jobs, changed)


if __name__ == "__main__":
    unittest.main()
