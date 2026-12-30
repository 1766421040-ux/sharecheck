"""Run the supplementary deterministic comparisons. Does not change v1 scores."""
from __future__ import annotations

from collections import Counter
from pathlib import Path
import argparse
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sharecheck.catalogue import hand, stress
from sharecheck.certificate import METHODS, certify
from sharecheck.contract import reference
from sharecheck.data import (Candidate, Snapshot, Work, load_candidates, loads,
                             save, snapshot)
from sharecheck.evaluate import audit, replay
from sharecheck.evidence import require_report
from sharecheck.data import load_splits, SPLITS
from sharecheck.probe import oracle
from sharecheck.sqlite_runner import materialize, Unsupported


def compare(s, c, row):
    if (row["id"], row["split"], row["sql_sha256"], row["policy"]) != (
            c.id, s.id, c.sha256, c.policy):
        raise ValueError("wrong SQL, policy, split or row order")
    item = {"split": s.id, "id": c.id, "status": row["status"], "policy": c.policy,
            "by_method": {}, "sql_sha256": c.sha256}
    try:
        a = materialize(s, c.sql)
    except Unsupported as exc:
        if row["status"] != "unsupported" or exc.code != row["error_code"]:
            raise AssertionError("changed refusal")
        item["error_code"] = exc.code
        return item
    b = reference(s, c.policy)
    if row["status"] != ("pass" if a == b else "fail"):
        raise AssertionError("changed exact outcome")
    for method in METHODS:
        seen = []
        get = oracle(a, s.citations)

        def query(subset):
            seen.append(subset)
            return get(subset)

        trial = certify(s.citations, query, b, method=method, assume_nonnegative_linear=True)
        if len(seen) != trial["calls"] or seen[0] or any(not u for u in seen[1:]):
            raise AssertionError("wrong number of calls or empty intervention")
        if trial["current_agreement"] != row["checks"]["current"]:
            raise AssertionError("changed baseline")
        witness = trial["witness"]
        if witness:
            if (row["status"] != "fail" or replay(s, a, b, witness["work_id"]) != witness or
                    seen[-1] != (witness["work_id"],)):
                raise AssertionError("false positive or failed independent replay")
        if method == "blocks" and trial["status"] != ("certified" if a == b else "counterexample"):
            raise AssertionError("block certificate differs from exact answer")
        if method == "code" and a != b and row["different_works"] <= 2 and not witness:
            raise AssertionError("code missed an error in at most two works")
        item["by_method"][method] = trial
    return item


def summarize(s, rows):
    summary = {"split": s.id, "n": len(rows),
               "max_support": max(Counter(g for _, g in reference(s, "full")).values()),
               "basis_calls": 1 + len(s.works), "by_method": {}}
    for key in ("pass", "fail", "unsupported"):
        summary[key] = sum(r["status"] == key for r in rows)
    for method in METHODS:
        good = [r["by_method"][method] for r in rows if r["status"] == "pass"]
        bad = [r["by_method"][method] for r in rows if r["status"] == "fail"]
        cases = good + bad
        counts = {k: sum(t[k] for t in cases) for k in ("calls", "rounds", "steps", "replays")}
        if counts["calls"] != len(cases) + sum(counts[k] for k in ("rounds", "steps", "replays")):
            raise AssertionError("call accounting")
        summary["by_method"][method] = {
            **counts, "pass_calls": sum(t["calls"] for t in good),
            "fail_calls": sum(t["calls"] for t in bad),
            "miss_witness": sum(t["witness"] is None for t in bad),
            "miss_both": sum(t["current_agreement"] and t["witness"] is None for t in bad),
            "false_positive": sum(bool(t["witness"]) for t in good),
            "max_screens": cases[0]["planned_screens"] if cases else None,
        }
    return summary


def run(report, candidates, *, source="hand", split="all"):
    require_report(report, load_splits(split), candidates, source=source)
    result = {"schema": "sharecheck.deterministic_comparison.v1", "post_hoc": True,
              "source": report["source"], "snapshots": report["snapshots"], "rows": [], "summary": []}
    if len(report["rows"]) != len(report["snapshots"]) * len(candidates):
        raise ValueError("unexpected row count")
    for metadata in report["snapshots"]:
        s = snapshot(metadata["id"])
        if metadata != s.summary():
            raise ValueError("snapshot changed")
        offset = len(result["rows"])
        rows = [compare(s, c, report["rows"][offset + i]) for i, c in enumerate(candidates)]
        result["rows"].extend(rows)
        result["summary"].append(summarize(s, rows))
    return result


def synthetic():
    # Work order 1,2,3: columns 1 + 2 = 3 as binary vectors.
    # Work order 1..5: columns 2 + 5 = 3 + 4, even with an all-ones mask.
    cases = []
    for name, amounts, pos, neg in (
        ("three", (1, 1, 2), ("W1", "W2"), ("W3",)),
        ("five", (1, 1, 1, 1, 1), ("W2", "W5"), ("W3", "W4")),
    ):
        s = Snapshot(name, tuple(Work(f"W{i}", c, (("I1",), ("I2",)))
                                 for i, c in enumerate(amounts, 1)), {})
        plus, minus = (", ".join("'" + w + "'" for w in seq) for seq in (pos, neg))
        sql = f"""SELECT work_id, institution_id, CASE
WHEN work_id IN ({plus}) THEN CASE WHEN institution_id='I1' THEN 3 ELSE 1 END
WHEN work_id IN ({minus}) THEN CASE WHEN institution_id='I1' THEN 1 ELSE 3 END
ELSE 2 END AS num, 4 AS den FROM affiliations"""
        c = Candidate(name, "equal", sql)
        row = audit(s, c)
        test = compare(s, c, row)
        methods = test["by_method"]
        if (not row["checks"]["combined"] or methods["code"]["witness"] or
                bool(methods["all"]["witness"]) != (name == "three")):
            raise AssertionError("constructed cancellation not reproduced")
        cases.append({"works": [w.record() for w in s.works], "sql": sql,
                      "exact": row, "deterministic": test})
    return {"schema": "sharecheck.deterministic_examples.v1", "post_hoc": True,
            "source": "artificial", "cases": cases}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--report", type=Path)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--split", choices=SPLITS + ("all",),
                   help="expected benchmark split, default all or dev for stress")
    flags = p.add_mutually_exclusive_group()
    flags.add_argument("--candidates", type=Path)
    flags.add_argument("--stress", action="store_true")
    flags.add_argument("--synthetic", action="store_true")
    args = p.parse_args()
    if args.synthetic:
        if args.report:
            p.error("synthetic examples use no report")
        save(args.out, synthetic())
        return
    if args.report is None:
        p.error("--report is required for this suite")
    suite = stress() if args.stress else load_candidates(args.candidates) if args.candidates else hand()
    source = "hand_stress" if args.stress else "external" if args.candidates else "hand"
    split = args.split or ("dev" if args.stress else "all")
    try:
        result = run(loads(args.report.read_bytes()), suite, source=source, split=split)
    except ValueError as exc:
        p.error(str(exc))
    save(args.out, result)
    for row in result["summary"]:
        print(row["split"], row["fail"], "failures.",
              [(k, v["miss_witness"], v["calls"]) for k, v in row["by_method"].items()])


if __name__ == "__main__":
    main()
