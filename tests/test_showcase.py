"""Offline viewer contract tests. Fixtures are synthetic and never used in the demo."""
from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
import importlib.util
from itertools import combinations
import json
from pathlib import Path
import re
import unittest
from unittest.mock import patch


# No installation of the repository or third-party packages is needed.
ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("build_showcase", ROOT / "tools" / "build_showcase.py")
builder = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(builder)


def tiny_export() -> dict:
    query = ("SELECT work_id, CASE work_id WHEN 'W1' THEN 'I1' ELSE 'I2' END AS institution_id, "
             "1 AS num, CASE work_id WHEN 'W1' THEN 2 ELSE 1 END AS den FROM works")
    byline = [["I1"], ["I1", "I2"], ["I1"]]
    weights = {
        "author": {"I1": "5/6", "I2": "1/6"},
        "equal": {"I1": "1/2", "I2": "1/2"},
        "full": {"I1": "1", "I2": "1"},
        "link": {"I1": "3/4", "I2": "1/4"},
    }
    story = {
        "work_id": "W1", "citations": 0, "title": "fixture", "note": "",
        "byline": byline, "topics": [], "weights": weights,
    }
    score = {
        "n": 1, "pass": 0, "fail": 1, "unsupported": 0, "split": "dev", "source": "hand",
        "miss_current": 1, "miss_total": 1, "miss_per_work": 0, "miss_support": 0,
        "miss_probe": 0, "miss_combined": 0,
    }
    snap = {
        "id": "dev", "year": 2024, "field_id": "17", "n_works": 2, "n_byline": 4,
        "n_missing": 0, "n_multi": 1, "n_zero": 2, "sha256": "a" * 64,
        "source_url": "https://api.openalex.org/works",
    }
    ex = {
        "id": "demo", "name": "synthetic", "note": "", "split": "dev", "source": "hand",
        "status": "fail", "sql": query, "policy": "author", "sql_sha256": sha256(query.encode()).hexdigest(),
        "checks": {"exact": False, "current": True, "total": True, "support": False, "per_work": False},
        "probe": {"sets": [{"different": True, "size": 2}], "rounds": 1, "steps": 1,
                  "path": [{"left": 1, "right": 1, "keep": "right"}], "replays": 1,
                  "calls": 4, "found": True},
        "witness_source": "probe",
        "witness": {"work_id": "W1", "citations": 0, "groups": [
            {"institution_id": "I1", "actual_before": "0", "actual_after": "1/2",
             "actual_delta": "1/2", "expected_before": "0", "expected_after": "5/6",
             "expected_delta": "5/6", "actual_present": True, "expected_present": True},
            {"institution_id": "I2", "actual_before": "0", "actual_after": "0",
             "actual_delta": "0", "expected_before": "0", "expected_after": "1/6",
             "expected_delta": "1/6", "actual_present": True, "expected_present": True},
        ]},
    }
    return {
        "schema": "sharecheck.showcase.v1", "budget": 8,
        "policies": [{"id": p, "name": p, "description": p} for p in weights],
        "stories": [story], "snapshots": [snap], "summary": [score], "examples": [ex],
        "reference_sql": {"author": "SELECT * FROM fixture_reference"},
    }


def payload(page: str) -> dict:
    return json.loads(re.search(r'<script id="bundle" type="application/json">(.*?)</script>', page, re.S)[1])


class ViewerTest(unittest.TestCase):
    def setUp(self):
        self.data = tiny_export()
        self.ex = self.data["examples"][0]
        self.story = self.data["stories"][0]
        self.score = self.data["summary"][0]

    def test_deterministic_standalone_html(self):
        page = builder.render(self.data)
        self.assertEqual(page, builder.render(self.data))
        self.assertEqual(payload(page)["audit"], self.data)
        self.assertIn("-SELECT work_id", payload(page)["diffs"][0])
        self.assertNotIn('script src=', page)
        self.assertNotIn('.innerHTML', page)
        self.assertIn("connect-src 'none'", page)
        self.assertEqual(page.count("</script>"), 2)

    def test_candidate_raw_text_stays_inert(self):
        text = "</script><script>alert(1)</script> & \u2028 '\u2029' < >"
        self.ex["sql"] = text
        self.ex["sql_sha256"] = sha256(text.encode()).hexdigest()
        page = builder.render(self.data, text)
        self.assertEqual(page.count("</script>"), 2)
        self.assertNotIn(text, page)
        self.assertEqual(payload(page)["audit"]["examples"][0]["sql"], text)
        self.assertEqual(payload(page)["externalLabel"], text)
        self.assertIn("</script>", payload(page)["diffs"][0])

    def test_totals_can_be_right_while_group_shares_are_wrong(self):
        self.story["weights"]["author"].update(I1="1/6", I2="5/6")
        with self.assertRaisesRegex(ValueError, "wrong author share"):
            builder.render(self.data)

    def test_missing_and_empty_byline_retained(self):
        for rows in ([], [[]], [[], []]):
            with self.subTest(rows=rows):
                story = dict(self.story, byline=rows,
                             weights={p: {"__UNKNOWN__": "1"} for p in builder.POLICIES})
                builder._check_story(story)
        self.story["byline"][0].append("I1")
        with self.assertRaisesRegex(ValueError, "distinct"):
            builder.validate(self.data)

    def test_zero_is_not_absence(self):
        absent = self.ex["witness"]["groups"][1]
        absent["actual_present"] = False
        self.ex["checks"]["current"] = False
        self.score["miss_current"] = 0
        read_back = payload(builder.render(self.data))["audit"]["examples"][0]["witness"]["groups"]
        self.assertIs(read_back[1]["actual_present"], False)
        self.assertEqual(read_back[1]["actual_delta"], "0")
        self.assertIs(read_back[0]["actual_present"], True)
        absent["actual_present"] = "false"
        with self.assertRaisesRegex(ValueError, "presence"):
            builder.validate(self.data)

    def test_invalid_or_approximate_rationals_rejected(self):
        for value in ("1/0", "0.5", "1/2 + 1", 0.5, True):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.story["weights"]["equal"]["I1"] = value
                builder.validate(self.data)

    def test_witness_delta_matches_both_after_and_story(self):
        group = self.ex["witness"]["groups"][0]
        group["expected_after"] = "2/3"
        with self.assertRaisesRegex(ValueError, "before/after"):
            builder.validate(self.data)
        group["expected_delta"] = "2/3"
        with self.assertRaisesRegex(ValueError, "increment"):
            builder.validate(self.data)

    def test_six_claimed_policy_pairs_use_actual_shares(self):
        pairs = list(combinations(self.story["weights"], 2))
        self.data["clarification"] = {
            "n_works": 1, "cost": 4,
            "evidence": [{"work_id": self.story["work_id"], "separates": pairs}],
        }
        builder.validate(self.data)
        pairs[0] = pairs[1]
        with self.assertRaisesRegex(ValueError, "policy pairs"):
            builder.validate(self.data)

    def test_no_probe_credit_when_exact_witness_is_used(self):
        self.ex["probe"] = {
            "found": False, "rounds": 1, "sets": [{"size": 1, "different": False}],
            "path": [], "steps": 0, "replays": 0, "calls": 2,
        }
        self.score["miss_probe"] = 1
        with self.assertRaisesRegex(ValueError, "Probe miss"):
            builder.validate(self.data)
        self.ex["witness_source"] = "exact"
        builder.validate(self.data)

    def test_inconsistent_trace_or_hash(self):
        for update in ({"calls": 5}, {"path": [{"left": 1, "right": 2, "keep": "left"}]}):
            with self.subTest(update=update), self.assertRaises(ValueError):
                data = deepcopy(self.data)
                data["examples"][0]["probe"].update(update)
                builder.validate(data)
        self.ex["sql"] += " "
        with self.assertRaisesRegex(ValueError, "SQL hash"):
            builder.validate(self.data)

    def test_counters_are_per_source(self):
        for key in ("miss_probe", "miss_total", "miss_combined", "n", "unsupported"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                data = deepcopy(self.data)
                data["summary"][0][key] = 2
                builder.validate(data)
        score = dict(self.score, source="external", fail=0, unsupported=1,
                     miss_total=0, miss_current=0)
        ext = dict(self.ex, source="external", status="unsupported", witness=None,
                   checks=None, probe=None, witness_source=None, error="Bad output")
        self.data["examples"].append(ext)
        self.data["summary"].append(score)
        self.assertEqual(len(payload(builder.render(self.data))["audit"]["summary"]), 2)

    def test_supplement_does_not_change_denominators(self):
        supplement = {
            "schema": "sharecheck.supplement.v1",
            "examples": [dict(self.ex, id="another_seed", scenario="replay", seed=2)],
            "stories": [], "snapshots": deepcopy(self.data["snapshots"]),
        }
        main = deepcopy(self.data)
        merged = builder.add_supplement(self.data, supplement)
        builder.validate(merged)
        self.assertEqual(merged["summary"], main["summary"])
        self.assertEqual(len(merged["examples"]), 2)
        self.assertEqual(self.data, main)
        supplement["snapshots"][0]["sha256"] = "b" * 64
        with self.assertRaisesRegex(ValueError, "snapshot mismatch"):
            builder.add_supplement(self.data, supplement)

    def test_bundled_page_can_be_rebuilt_if_present(self):
        output = ROOT / "reports" / "showcase.html"
        if output.exists():
            page = output.read_text(encoding="utf-8")
            data = payload(page)
            self.assertEqual(page, builder.render(data["audit"], data["externalLabel"],
                                                  data["run"], data["posthoc"]))
            archived = ROOT / "experiments"
            if data["posthoc"] and (archived / "anchor.json").exists():
                self.assertEqual(data["posthoc"], builder.read_posthoc(
                    archived, data["audit"], include_model=data["run"] is not None))
            model = ROOT / "model"
            if data["run"] and (model / "evidence" / "receipt.json").exists():
                self.assertEqual(data["run"], builder.read_model_run(model, data["audit"]))

    def test_archived_result_omission_and_status_changes_are_rejected(self):
        frozen = {"rows": [{"id": "one", "status": "pass"}, {"id": "two", "status": "fail"}]}
        hashes = {"anchor.json": builder._digest(frozen)}
        for changed in ({"rows": frozen["rows"][:1]},
                        {"rows": [frozen["rows"][0], {"id": "two", "status": "pass"}]}):
            with patch.object(Path, "read_bytes", return_value=json.dumps(changed).encode()), \
                    patch.object(builder, "POSTHOC_V1", hashes):
                with self.assertRaisesRegex(ValueError, "published v1"):
                    builder.read_posthoc(Path("fixture"), self.data)

    def test_original_model_text_binds_to_the_submitted_query(self):
        self.score["source"] = self.ex["source"] = "external"
        job = {"id": self.ex["id"], "policy": self.ex["policy"], "style": "brief",
               "messages": [{"role": "system", "content": "System question"},
                            {"role": "user", "content": "用户提问"}]}
        request_hash = sha256(json.dumps(job, ensure_ascii=False, sort_keys=True,
                                         separators=(",", ":")).encode()).hexdigest()
        plan = {"protocol": "sharecheck-mlx-v1", "requests": [job],
                "decode": {"max_tokens": 768, "temperature": 0.0}}
        raw = {"id": job["id"], "input_tokens": 50, "output_tokens": 100, "finish": "stop",
               "request_sha256": request_hash, "raw": self.ex["sql"] + " -- </script>"}
        submitted = {"id": job["id"], "policy": self.ex["policy"], "style": "brief",
                     "sql": self.ex["sql"], "extract": "fixture"}
        folder = Path("fixture")
        root = folder / "evidence"
        files = {
            folder / "freeze.json": json.dumps(plan).encode(),
            root / "raw.jsonl": json.dumps(raw).encode(),
            root / "candidates.jsonl": json.dumps(submitted).encode(),
        }

        def receipt():
            record = {"plan_sha256": sha256(files[folder / "freeze.json"]).hexdigest(),
                      "files": {key.name: sha256(content).hexdigest() for key, content in files.items()
                                if key.suffix == ".jsonl"}}
            files[root / "receipt.json"] = json.dumps(record).encode()

        receipt()
        with patch.object(Path, "read_bytes", lambda path: files[path]):
            run = builder.read_model_run(folder, self.data)
            self.assertEqual(run["records"]["demo"]["user"], "用户提问")
            page = builder.render(self.data, "test-only", run)
            self.assertEqual(page.count("</script>"), 2)
            self.assertEqual(payload(page)["run"]["records"]["demo"]["raw"], raw["raw"])
            changed = deepcopy(self.data)
            changed["examples"][0]["status"] = "unsupported"
            with self.assertRaisesRegex(ValueError, "statuses"):
                builder.read_model_run(folder, changed)
            changed["examples"].clear()
            with self.assertRaisesRegex(ValueError, "jobs differ"):
                builder.read_model_run(folder, changed)
            files[root / "raw.jsonl"] += b"\n"
            with self.assertRaisesRegex(ValueError, "receipt"):
                builder.read_model_run(folder, self.data)
            receipt()
            files[root / "candidates.jsonl"] = json.dumps(dict(submitted, sql="wrong")).encode()
            receipt()
            with self.assertRaisesRegex(ValueError, "evaluated SQL"):
                builder.read_model_run(folder, self.data)


if __name__ == "__main__":
    unittest.main()
