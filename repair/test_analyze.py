"""Independent, small synthetic cases for coverage, pairing and error accounting."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import analyze as a


class Analysis(unittest.TestCase):
    def setUp(self):
        self.policy = dict(kept="full", one="author", two="equal", three="link")
        self.keys = list(self.policy)
        self.snapshots = {k: k + "_hash" for k in a.SPLITS}
        self.original = ["pass", "unsupported", "unsupported", "fail"]
        self.branch_a = ["pass", "pass", "unsupported", "fail"]
        self.branch_b = ["pass", "fail", "pass", "unsupported"]
        self.report, self.items = self.fake(self.original)
        self.keep = ["kept"]

    def fake(self, status):
        items = [dict(id=k, policy=v, sql=k) for k, v in self.policy.items()]
        rows, summary = [], []
        for split in self.snapshots:
            for item, st in zip(items, status):
                rows.append(dict(
                    id=item["id"], policy=item["policy"], split=split, status=st, seed=1, budget=2,
                    sql_sha256=a.text_hash(item["sql"]),
                    different_works=None if st == "unsupported" else int(st == "fail"),
                    checks=None if st == "unsupported" else {"exact": st == "pass"},
                    error_code="id" if st == "unsupported" else None,
                    error="example" if st == "unsupported" else None,
                    witness={"work_id": "work", "groups": [dict(institution_id="org",
                              expected_delta="1", actual_delta="0")]} if st == "fail" else None))
            summary.append(dict(split=split, n=len(items), **{s: status.count(s) for s in a.MARK}))
        report = dict(schema="sharecheck.bench.v1", source="external", seed=1, budget=2,
                      snapshots=[dict(id=s, sha256=h) for s, h in self.snapshots.items()],
                      rows=rows, summary=summary)
        return report, items

    def bind(self, report, items):
        return a.bind(report, items, self.policy, self.snapshots, self.report)

    def index(self):
        return {arm: self.bind(*self.fake(values))
                for arm, values in zip(a.ARMS, (self.original, self.branch_a, self.branch_b))}

    def test_four_audits_are_not_four_requests(self):
        idx = self.index()
        for split in self.snapshots:
            c = a.compare(idx, self.keys, self.keep, split)
            self.assertEqual(sum(c["pairs"].values()), 3)
            self.assertEqual(sum(c["transitions"]["a"].values()), 4)
            self.assertEqual(sum(c["transitions"]["b"].values()), 4)
            self.assertEqual(c["pass"], {(True, False): 1, (False, True): 1, (False, False): 1})
            self.assertEqual(c["pairs"]["pass", "fail"], 1)
            self.assertEqual(c["transitions"]["b"]["unsupported", "fail"], 1)
            self.assertEqual(c["transitions"]["b"]["fail", "unsupported"], 1)

    def test_retained_status_drift(self):
        idx = self.index()
        idx["a"]["kept", "dev"]["status"] = "fail"
        with self.assertRaisesRegex(ValueError, "Retained"):
            a.compare(idx, self.keys, self.keep, "dev")

    def test_same_counts_do_not_hide_query_drift(self):
        self.items[1]["sql"] += " "
        with self.assertRaisesRegex(ValueError, "another query"):
            self.bind(self.report, self.items)

    def test_missing_or_duplicate_rows(self):
        last = self.report["rows"].pop()
        with self.assertRaisesRegex(ValueError, "Missing judgment"):
            self.bind(self.report, self.items)
        self.report["rows"].extend([last, last])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.bind(self.report, self.items)

    def test_unmatched_snapshots_or_summary(self):
        self.report["snapshots"][0]["sha256"] = "other"
        with self.assertRaisesRegex(ValueError, "snapshots"):
            self.bind(self.report, self.items)
        self.report["snapshots"][0]["sha256"] = self.snapshots["dev"]
        self.report["summary"][0]["fail"] += 1
        with self.assertRaisesRegex(ValueError, "Count mismatch"):
            self.bind(self.report, self.items)

    def test_recompute_agreement(self):
        self.report["rows"][0]["checks"]["exact"] = False
        with self.assertRaisesRegex(ValueError, "Status"):
            self.bind(self.report, self.items)

    def test_report_contains_correct_pair_and_transition_counts(self):
        arm = dict(requests=3, input_tokens=100, output_tokens=4, inference_ms=2345,
                   finish_reasons={"stop": 3}, nonempty_candidates=3)
        receipt = dict(arms={"a": arm, "b": dict(arm, input_tokens=113)}, wall_ms=5000, load_ms=200)
        report = a.generate_report(self.index(), self.keys, self.keep, receipt, a.ARMS,
                                   first={"id": "a__toy", "inference_ms": 1000})
        for text in ("仅 A 通过 1 份，仅 B 通过 1 份", "均未通过 1 份", "多用 13 个输入 token",
                     "第一条请求 `a__toy` 本身用时 1.0 秒", "| A | 1 | 0 | 0 | 1 |",
                     "| dev | B | 不支持 | 1 | 1 | 0 |", "| B | `one` | `work` | `org` | 1 | 0 |"):
            self.assertIn(text, report)

    def test_current_totals_can_agree_on_a_failed_allocation(self):
        idx = self.index()
        for split in a.SPLITS:
            item = idx["b"]["one", split]
            item["checks"]["current"] = split == "holdout-econ"
            if split == "holdout-cs":
                item.update(status="pass", different_works=0, witness=None,
                            checks={"exact": True, "current": True})
        arm = dict(requests=3, input_tokens=100, output_tokens=4, inference_ms=2345,
                   finish_reasons={"stop": 3}, nonempty_candidates=3)
        receipt = dict(arms={"a": arm, "b": arm}, wall_ms=5000, load_ms=200)
        empty = {s: int(s != "holdout-cs") for s in a.SPLITS}
        report = a.generate_report(idx, self.keys, self.keep, receipt, a.ARMS, empty=empty)
        self.assertIn("| B `one` | holdout-cs | 0 | 0 | 一致 | — |", report)
        self.assertIn("| B `one` | holdout-econ | 1 | 1 | 一致 | `work` `org` 1 → 0 |", report)


if __name__ == "__main__":
    unittest.main()
