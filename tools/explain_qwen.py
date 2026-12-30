"""Post-hoc policy diagnosis on the unchanged local model responses.

Report all candidates, use only the two legal ones per snapshot for comparisons,
and recover every single-work combined false agreement for the author request.
"""
from __future__ import annotations

from collections import Counter
from pathlib import Path
import argparse
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sharecheck.anchor import make_plan, verify_plan
from sharecheck.contract import as_strings, reference, shares
from sharecheck.data import (POLICIES, Snapshot, digest, load_candidates, load_splits,
                             loads, save)
from sharecheck.evaluate import audit, disagreements
from sharecheck.evidence import require_report
from sharecheck.sqlite_runner import materialize
from tools.check_anchor import direct_check, run_case
from tools.extract_work import select

CANDIDATES = ROOT / "examples/qwen.jsonl"
SCORES = ROOT / "experiments/qwen-scores.json"
AUTHOR_ID = "q3_english_author"
EXAMPLE = ("holdout-eng", "W4283583122")


def build():
    parts = load_splits("all")
    suite = load_candidates(CANDIDATES)
    if len(suite) != 16:
        raise ValueError("expected the complete one-pass run of sixteen prompts")
    report = loads(SCORES.read_bytes())
    require_report(report, parts, suite, source="external")
    by_id = {c.id: c for c in suite}
    results, single, cost = [], [], []
    for s in parts:
        targets = {p: reference(s, p) for p in POLICIES}
        plan = make_plan(s.citations, targets["full"])
        for b in targets.values():
            checks = verify_plan(s.citations, b, plan)
            if direct_check(s.citations, b, plan) != (checks["min_margin"], checks["isolation_pairs"]):
                raise AssertionError("inconsistent anchor proof obligations")
        observations = []
        for row in report["rows"]:
            if row["split"] != s.id:
                continue
            c = by_id[row["id"]]
            rec = {key: row[key] for key in ("split", "id", "policy", "sql_sha256",
                                             "status", "error_code")}
            if row["status"] != "unsupported":
                a = materialize(s, c.sql)
                count = {p: len(disagreements(a, b)) for p, b in targets.items()}
                rec["different_works"] = count
                rec["compatible"] = [p for p, k in count.items() if k == 0]
                rec["anchor"] = run_case(s, c, row, plan)
                observations.append(rec["anchor"])
            results.append(rec)
        cost.append({"split": s.id, "supported": len(observations),
                     "unsupported": len(suite) - len(observations),
                     "calls": sum(r["calls"] for r in observations),
                     "status": dict(Counter(r["status"] for r in observations))})
        if s.id == "dev":
            continue
        c = by_id[AUTHOR_ID]
        for w in s.works:
            if w.citations:
                continue
            one = Snapshot("one", (w,), {})
            row = audit(one, c)
            if row["status"] == "fail" and row["checks"]["combined"]:
                actual = {i: v for (_, i), v in materialize(one, c.sql).items()}
                single.append({"parent_split": s.id, "work": w.record(), "audit": row,
                               "actual": as_strings(actual),
                               "expected": as_strings(shares(w, c.policy))})
    cases = [(r["parent_split"], r["work"]["work_id"]) for r in single]
    if len(cases) != 4 or EXAMPLE not in cases:
        raise AssertionError("recorded conditional witnesses changed")
    return ({"schema": "sharecheck.qwen_diagnosis.v1", "post_hoc": True,
             "source": "external", "candidate_sha256": digest(CANDIDATES.read_bytes()),
             "report_sha256": digest(SCORES.read_bytes()), "rows": results,
             "anchor_summary": cost, "author_combined_misses_on_zero_singletons": single},
            by_id[AUTHOR_ID].sql.encode("utf-8"))


def export(folder: Path):
    report, sql = build()
    folder.mkdir(parents=True, exist_ok=True)
    files = [folder / p for p in ("qwen-diagnosis.json", "qwen-one.json", "qwen-author.sql")]
    if any(p.exists() for p in files):
        raise FileExistsError("use a new directory for the three model review files")
    save(files[0], report)
    save(files[1], select(*EXAMPLE))
    with files[2].open("xb") as stream:
        stream.write(sql)
    for r in report["anchor_summary"]:
        print(r["split"], r["supported"], "supported,", r["calls"], "anchor calls")
    for r in report["author_combined_misses_on_zero_singletons"]:
        print(r["parent_split"], r["work"]["work_id"], r["actual"], r["expected"])


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out-dir", type=Path, required=True)
    args = p.parse_args()
    try:
        export(args.out_dir)
    except (OSError, ValueError) as exc:
        p.error(str(exc))
