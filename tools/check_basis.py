"""Enumerate all single-fact interventions using an independently flattened reference."""
from __future__ import annotations
from collections import Counter, defaultdict
from fractions import Fraction
from pathlib import Path
import argparse
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sharecheck.catalogue import hand, stress
from sharecheck.data import UNKNOWN, load_candidates, load_splits, loads, save
from sharecheck.probe import oracle
from sharecheck.sqlite_runner import materialize, Unsupported


def flat_reference(work, policy):
    # Flatten first, count occurrences via histogram rather than the engine's
    # nested per-position distribution. Repeated UNKNOWN positions stay distinct.
    links = [(j, inst) for j, pos in enumerate(work.byline) for inst in (pos or (UNKNOWN,))]
    if not links:
        links = [(0, UNKNOWN)]
    all_pos = Counter(j for j, _ in links)
    counts = Counter(inst for _, inst in links)
    if policy == "full":
        return dict.fromkeys(counts, Fraction(1))
    if policy == "equal":
        return {i: Fraction(1, len(counts)) for i in counts}
    if policy == "link":
        return {i: Fraction(n, len(links)) for i, n in counts.items()}
    if policy != "author":
        raise ValueError("unknown policy")
    return {i: sum(Fraction(1, all_pos[j]) for j, inst in links if inst == i) / len(all_pos)
            for i in counts}


def check(data, candidates, report):
    results = []
    index = {c.id: c for c in candidates}
    if report["snapshots"] != [d.summary() for d in data]:
        raise ValueError("wrong snapshot")
    if [(d.id, c.id) for d in data for c in candidates] != [
            (r["split"], r["id"]) for r in report["rows"]]:
        raise ValueError("wrong rows or order")
    by_split = {d.id: d for d in data}
    for row in report["rows"]:
        s, c = by_split[row["split"]], index[row["id"]]
        if (c.sha256, c.policy) != (row["sql_sha256"], row["policy"]):
            raise ValueError("SQL or policy differs")
        try:
            material = materialize(s, c.sql)
        except Unsupported as err:
            if row["status"] != "unsupported" or row["error_code"] != err.code:
                raise AssertionError(f"unsupported status changed for {s.id}/{c.id}")
            continue
        observe = oracle(material, s.citations)
        base = observe(())
        baseline = defaultdict(Fraction)
        wrong = []
        for w in s.works:
            after = observe((w.work_id,))
            delta = {key: value - base[key] for key, value in after.items() if value != base[key]}
            target = flat_reference(w, c.policy)
            for k, v in target.items():
                baseline[k] += w.citations * v
            if delta != target:
                wrong.append(w.work_id)
        if row["status"] != ("fail" if wrong else "pass"):
            raise AssertionError(f"single-fact verdict disagrees with exact result for {s.id}/{c.id}")
        if len(wrong) != row["different_works"] or (base == baseline) != row["checks"]["current"]:
            raise AssertionError("current totals or number of wrong work allocations disagree")
        if row["witness"] and row["witness"]["work_id"] not in wrong:
            raise AssertionError("reported witness does not shift a group")
        results.append({"split": s.id, "id": c.id, "interventions": len(s.works),
                        "wrong": len(wrong)})
    return {"schema": "sharecheck.basis.v1", "source": report["source"],
            "interventions": sum(r["interventions"] for r in results),
            "unsupported": len(report["rows"]) - len(results), "rows": results}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--report", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--candidates", type=Path)
    p.add_argument("--stress", action="store_true")
    args = p.parse_args()
    if args.stress and args.candidates:
        p.error("choose only one suite")
    suite = stress() if args.stress else load_candidates(args.candidates) if args.candidates else hand()
    report = loads(args.report.read_bytes())
    splits = [s["id"] for s in report["snapshots"]]
    result = check(load_splits(splits[0] if len(splits) == 1 else "all"), suite, report)
    save(args.out, result)
    print(result["interventions"], "verified fact-level responses")


if __name__ == "__main__":
    main()
