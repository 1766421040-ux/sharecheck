"""Replay the post-hoc anchor study on the frozen hand and stress suites."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sharecheck.anchor import certify, make_plan, verify_plan
from sharecheck.catalogue import hand, stress
from sharecheck.contract import reference
from sharecheck.data import POLICIES, dumps, load_splits, loads, save
from sharecheck.evaluate import replay
from sharecheck.evidence import require_report
from sharecheck.probe import aggregate
from sharecheck.sqlite_runner import materialize


def check(ok, message):
    if not ok:
        raise AssertionError(message)


def direct_check(amounts, expected, plan):
    """Recheck the proof obligations with plain sets instead of bit arithmetic."""
    by_group = defaultdict(set)
    for (i, g), weight in expected.items():
        check(weight > 0, "nonpositive reference entry")
        by_group[g].add(i)
    h = by_group[plan.group]
    u = set(amounts) - h
    check(u and len(h) == max(map(len, by_group.values())), "wrong largest group")
    check(len(plan.rows) == len(h), "wrong query count")
    masks = list(map(set, plan.rows))
    for key, row, mask in zip(sorted(h), plan.rows, masks):
        check(len(mask) == len(row) and mask & h == {key} and mask <= amounts.keys(),
              "invalid anchor row")
    gap = min(sum(amounts[w] for w, mask in zip(sorted(h), masks) if i in mask) - amounts[i]
              for i in u)
    check(gap > 0, "nonpositive calibration")
    pairs = 0
    for group in by_group.values():
        if not group & u:
            continue
        covered = set()
        for mask in masks:
            present = mask & group
            if not present:
                covered.update(mask & u)
            elif len(present) == 1:
                covered.update(present & u)
        check(covered == u, "insufficient separation")
        pairs += len(covered)
    return gap, pairs


def run_case(split, candidate, frozen, plan):
    check((candidate.id, candidate.policy, candidate.sha256) ==
          (frozen["id"], frozen["policy"], frozen["sql_sha256"]), "hand candidate drift")
    c = split.citations
    a = materialize(split, candidate.sql)
    b = reference(split, candidate.policy)
    seen = 0

    def observe(mask):
        # Recompute every candidate aggregate from scratch. Discovery sees only
        # this function, the reference and the original metric vector.
        nonlocal seen
        seen += 1
        changed = set(mask)
        return aggregate(a, {i: n + int(i in changed) for i, n in c.items()})

    result = certify(c, observe, b, plan=plan, assume_nonnegative_linear=True)
    check(result["calls"] == seen == 1 + result["rounds"] + result["steps"] + result["replays"],
          "unexpected call count")
    check(result["current_agreement"] == frozen["checks"]["current"], "changed current result")
    check((a == b) == (frozen["status"] == "pass") == (result["status"] == "certified"),
          "disagreement with the exact audit")
    witness = result["witness"]
    if witness:
        check(result["status"] == "counterexample" and
              witness == replay(split, a, b, witness["work_id"]), "witness did not reproduce")
    elif result["status"] == "certified":
        check(seen == 1 + len(plan.rows), "certificate needs the complete plan")
    else:
        check(result["status"] == "current_disagreement" and not result["current_agreement"],
              "an unexplained rejection")
    return {"id": candidate.id, "policy": candidate.policy, "sql_sha256": candidate.sha256,
            "witness_work": witness["work_id"] if witness else None,
            **{k: result[k] for k in ("status", "current_agreement", "calls", "rounds",
                                       "steps", "replays", "first_difference")}}


def suite(split, candidates, frozen, plan):
    rows = [r for r in frozen["rows"] if r["split"] == split.id]
    check([c.id for c in candidates] == [r["id"] for r in rows], "unexpected suite")
    check(split.summary() in frozen["snapshots"], "frozen snapshot drift")
    data = [run_case(split, c, r, plan) for c, r in zip(candidates, rows)]
    return {"source": frozen["source"], "counts": dict(Counter(r["status"] for r in data)),
            "calls": sum(r["calls"] for r in data), "rows": data}


def build():
    frozen = loads((ROOT / "experiments/hand-scores.json").read_bytes())
    stress_data = loads((ROOT / "experiments/stress.json").read_bytes())
    splits = load_splits("all")
    require_report(frozen, splits, hand(), source="hand")
    require_report(stress_data, [splits[0]], stress(), source="hand_stress")
    parts = []
    for split in splits:
        c = split.citations
        plan = make_plan(c, reference(split, "full"))
        for policy in POLICIES:
            expected = reference(split, policy)
            checks = verify_plan(c, expected, plan)
            check(direct_check(c, expected, plan) ==
                  (checks["min_margin"], checks["isolation_pairs"]), "mask verifier mismatch")
        ids = sorted(c)
        masks = []
        for subset in plan.rows:
            included = set(subset)
            masks.append("".join("1" if i in included else "0" for i in ids))
        suites = [suite(split, hand(), frozen, plan)]
        if split.id == "dev":
            suites.append(suite(split, stress(), stress_data, plan))
        parts.append({"snapshot": split.summary(), "plan_checks": checks,
                      "masks": masks, "suites": suites})
    return {"schema": "sharecheck.anchor.v1", "post_hoc": True,
            "mask_order": "rows by sorted anchor IDs, columns by sorted work IDs",
            "policies": list(POLICIES), "parts": parts}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--verify", type=Path, help="recompute all fields and compare a saved report")
    mode.add_argument("--out", type=Path, help="write a new report, refusing to overwrite")
    args = parser.parse_args()
    try:
        result = build()
    except ValueError as exc:
        parser.error(str(exc))
    if args.verify:
        if dumps(result) != dumps(loads(args.verify.read_bytes())):
            parser.error("anchor report differs from replay")
        print("Reproduced every query mask, case result and witness ID.")
    else:
        save(args.out, result)
    for part in result["parts"]:
        info = part["plan_checks"]
        print(part["snapshot"]["id"], f'{info["anchors"]} shifts + baseline',
              "margin", info["min_margin"], "isolation pairs", info["isolation_pairs"])
        for group in part["suites"]:
            print(" ", group["source"], group["counts"], "calls", group["calls"])


if __name__ == "__main__":
    main()
