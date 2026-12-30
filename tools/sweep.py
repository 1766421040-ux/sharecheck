"""Summarize the fixed sampling budget study, rechecking default-seed traces."""
from pathlib import Path
import argparse
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sharecheck.catalogue import hand, stress
from sharecheck.data import load_candidates, load_splits, loads, save
from sharecheck.sensitivity import sweep


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--report", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--candidates", type=Path)
    p.add_argument("--stress", action="store_true")
    opts = p.parse_args()
    if opts.stress and opts.candidates:
        p.error("choose stress or external candidates")
    report = loads(opts.report.read_bytes())
    suite = stress() if opts.stress else load_candidates(opts.candidates) if opts.candidates else hand()
    splits = [x["id"] for x in report["snapshots"]]
    parts = load_splits(splits[0] if len(splits) == 1 else "all")
    if [d.summary() for d in parts] != report["snapshots"]:
        p.error("data changed")
    result = sweep(parts, suite, report)
    save(opts.out, result)
    print("Budget sweep:", len(result["rows"]), "candidate/split/budget records.")


if __name__ == "__main__":
    main()
