"""Small synthetic checks. No SQL execution or inference."""
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import pair

SOURCE = ROOT.parent / "model"
if not (SOURCE / "collect.py").is_file():
    SOURCE = ROOT.parent / "sharecheck-model"
C = pair.load_collector(SOURCE)


class Pairing(unittest.TestCase):
    def setUp(self):
        self.jobs = [{"id": key, "policy": "equal", "style": "toy",
                      "messages": [{"role": "system", "content": "system"},
                                   {"role": "user", "content": key}]}
                     for key in ("p", "u", "f")]
        self.raw = [{"id": j["id"], "raw": "  initial-" + j["id"] + "\n"} for j in self.jobs]
        self.items = [{"id": j["id"], "sql": j["id"], "policy": "equal", "style": "toy"}
                      for j in self.jobs]
        self.scores = [dict(id=j["id"], policy="equal", split="dev", status=s,
                            sql_sha256=pair.text_hash(j["id"]))
                       for j, s in zip(self.jobs, ("pass", "unsupported", "fail"))]
        self.scores[1].update(error_code="sample", error="  literal text", forbidden="extra")
        self.scores[2].update(witness={
            "work_id": "w", "secret": "extra",
            "groups": [dict(institution_id="a", expected_delta="1", actual_delta="1/2", extra=True)]})
        self.data = {"id": "dev", "works": [{"work_id": "w", "byline": [[], ["a"]]}]}

    def plan(self):
        return dict(pair.build(C, {"requests": self.jobs}, self.raw, self.items,
                               self.scores, self.data), decode=C.DECODE)

    def fake(self, plan):
        return [dict(id=j["id"], raw="SELECT 1;", prompt=C.expected_prompt(j),
                     request_sha256=C.signature(j), finish="stop", output_tokens=2,
                     input_tokens=10, inference_ms=3)
                for j in plan["requests"]]

    def test_pairing_and_no_history_leak(self):
        plan = self.plan()
        self.assertEqual(plan["keep"], ["p"])
        jobs = plan["requests"]
        self.assertEqual([j["id"] for j in jobs], ["a__u", "b__u", "b__f", "a__f"])
        for j in jobs:
            i = 1 if j["parent"] == "u" else 2
            self.assertEqual(j["messages"][:-1], [*self.jobs[i]["messages"],
                                                  {"role": "assistant", "content": self.raw[i]["raw"]}])
            if j["arm"] == "a":
                self.assertEqual(j["messages"][-1]["content"], pair.SELF_CHECK)
            else:
                self.assertTrue(j["messages"][-1]["content"].startswith(pair.SELF_CHECK + "\n\n"))
        details = [json.loads(j["messages"][-1]["content"].split("\n\n")[-1]) for j in jobs[1:3]]
        self.assertEqual(details[0], dict(error_code="sample", error="  literal text"))
        self.assertEqual(details[1], dict(work_id="w", byline=[[], ["a"]],
                                          groups=[dict(institution_id="a", expected_delta="1", actual_delta="1/2")]))

    def test_reject_nondev(self):
        self.scores[1]["split"] = "elsewhere"
        with self.assertRaisesRegex(ValueError, "dev"):
            self.plan()
        self.scores[1]["split"] = "dev"
        self.data["id"] = "elsewhere"
        with self.assertRaisesRegex(ValueError, "development"):
            self.plan()

    def test_reject_nondev_witness(self):
        self.scores[2]["witness"]["work_id"] = "elsewhere"
        with self.assertRaisesRegex(ValueError, "dev"):
            self.plan()

    def test_reject_changed_or_incomplete_baseline(self):
        self.items[0]["sql"] += " "
        with self.assertRaisesRegex(ValueError, "different SQL"):
            self.plan()
        self.scores.pop()
        with self.assertRaisesRegex(ValueError, "missing"):
            self.plan()

    def test_cutoff_still_scored_and_kept_unchanged(self):
        plan = self.plan()
        fake = self.fake(plan)
        fake[0].update(finish="length", output_tokens=C.DECODE["max_tokens"])
        sheets, totals = pair.make_exports(C, plan, fake, self.items)
        for arm in ("a", "b"):
            sheet = sheets[f"candidates-{arm}.jsonl"]
            self.assertEqual([r["id"] for r in sheet], ["p", "u", "f"])
            self.assertEqual(sheet[0], dict(self.items[0], arm=arm, revision="retained", request_id="p"))
            self.assertEqual(sheet[1]["sql"], "" if arm == "a" else "SELECT 1")
            self.assertEqual(sheet[2]["request_id"], arm + "__f")
            self.assertEqual(totals[arm]["requests"], 2)
        self.assertEqual(totals["a"]["nonempty_candidates"], 1)
        self.assertEqual(totals["b"]["nonempty_candidates"], 2)

    def test_changed_prompt_or_request(self):
        plan = self.plan()
        for key in ("prompt", "request_sha256"):
            fake = self.fake(plan)
            fake[0][key] += " "
            with self.assertRaisesRegex(ValueError, "mismatch"):
                pair.make_exports(C, plan, fake, self.items)


if __name__ == "__main__":
    unittest.main()
