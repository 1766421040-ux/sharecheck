"""Preregistered supplementary task: rerun the SQL on each held-out work in isolation."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sharecheck.catalogue import hand
from sharecheck.contract import reference
from sharecheck.data import SPLITS, Snapshot, load_candidates, save, snapshot
from sharecheck.evaluate import weak_checks
from sharecheck.sqlite_runner import Unsupported, materialize


def evaluate(parts, suite, source):
    records, examples = [], []
    for part in parts:
        for candidate in suite:
            result = {kind: {"n": 0, "pass": 0, "fail": 0, "unsupported": 0,
                             "miss_current": 0, "miss_combined": 0}
                      for kind in ("zero", "positive")}
            witness = None
            for work in part.works:
                one = Snapshot("one", (work,), {})
                stratum = "positive" if work.citations else "zero"
                group = result[stratum]
                group["n"] += 1
                try:
                    weights = materialize(one, candidate.sql)
                except Unsupported:
                    group["unsupported"] += 1
                    continue
                target = reference(one, candidate.policy)
                checks = weak_checks(one, weights, target)
                if checks["exact"]:
                    group["pass"] += 1
                    continue
                group["fail"] += 1
                group["miss_current"] += int(checks["current"])
                group["miss_combined"] += int(checks["combined"])
                if checks["current"] and witness is None:
                    witness = {"split": part.id, "id": candidate.id, "policy": candidate.policy,
                               **work.record(), "checks": checks,
                               "actual": {i: str(v) for (_, i), v in weights.items()},
                               "expected": {i: str(v) for (_, i), v in target.items()}}
            if result["positive"]["miss_current"]:
                raise AssertionError("nonzero single-work agreement must imply exact agreement")
            if witness:
                examples.append(witness)
            records.append({"id": candidate.id, "split": part.id, "policy": candidate.policy,
                            "sql_sha256": candidate.sha256, **result})
    return {"schema": "sharecheck.individual.v1", "source": source, "rows": records,
            "snapshots": [s.summary() for s in parts], "first_examples": examples}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--candidates", type=Path)
    p.add_argument("--out", type=Path, required=True)
    opts = p.parse_args()
    parts = [snapshot(s) for s in SPLITS if s != "dev"]
    suite = load_candidates(opts.candidates) if opts.candidates else hand()
    result = evaluate(parts, suite, "external" if opts.candidates else "hand")
    save(opts.out, result)
    for kind in ("zero", "positive"):
        print(kind, {k: sum(r[kind][k] for r in result["rows"]) for k in result["rows"][0][kind]})


if __name__ == "__main__":
    main()
