"""Post-hoc study: deterministic +1 tests using a known, positive reference.

The caller retains A and exposes only group totals. 'certified' requires the
caller to enforce exact, fixed, nonnegative linear responses independently.
An aggregate API alone cannot establish those preconditions.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from fractions import Fraction
from pathlib import Path
import argparse
import sys

from .contract import Weights, reference
from .data import POLICIES, SPLITS, dumps, read_snapshot, save, snapshot
from .probe import Oracle, _clean, groups_for_witness, oracle
from .sqlite_runner import Unsupported, materialize

METHODS = ("all", "code", "blocks")


def _supports(ids: tuple[str, ...], expected: Weights) -> dict[str, set[str]]:
    supports = {i: set() for i in ids}
    for (wid, group), x in expected.items():
        if wid not in supports or not isinstance(group, str):
            raise ValueError("reference has unknown facts or non-string group IDs")
        if not (isinstance(x, Fraction) or type(x) is int) or x <= 0:
            raise ValueError("reference entries must be exact positive numbers")
        supports[wid].add(group)
    if not ids or not all(supports.values()):
        raise ValueError("every work needs a nonempty reference support")
    return supports


def partition(ids: tuple[str, ...], expected: Weights) -> tuple[tuple[str, ...], ...]:
    """First-fit coloring using only the reference structural pattern."""
    supports = _supports(ids, expected)
    load = Counter(g for row in supports.values() for g in row)
    order = sorted(ids, key=lambda w: (sum(load[g] for g in supports[w]), w))
    blocks: list[list[str]] = []
    used: list[set[str]] = []
    for wid in order:
        for group, occupied in zip(blocks, used):
            if occupied.isdisjoint(supports[wid]):
                group.append(wid)
                occupied.update(supports[wid])
                break
        else:
            blocks.append([wid])
            used.append(supports[wid].copy())
    return tuple(tuple(sorted(row)) for row in blocks)


def _masks(ids, method, blocks):
    if method == "code":
        for bit in range(len(ids).bit_length()):
            yield f"code/{bit}", tuple(w for i, w in enumerate(ids, 1) if (i >> bit) & 1)
        return
    # An all-ones response and all earlier block totals determine the last total.
    yield "all", ids
    if method == "blocks":
        for b, group in enumerate(blocks):
            if b < len(blocks) - 1:
                yield f"block/{b}", group
            for bit in range((len(group) - 1).bit_length()):
                yield (f"block/{b}/bit/{bit}",
                       tuple(w for i, w in enumerate(group) if (i >> bit) & 1))


def certify(amounts: Mapping[str, int], actual: Oracle, expected: Weights, *,
            method: str = "blocks", assume_nonnegative_linear: bool = False) -> dict:
    """Query a fixed aggregate response for shifts x -> x + 1[S].

    Only method='blocks' can certify equality, conditional on an independent
    guarantee of fixed nonnegative linear weights. 'all' and 'code' are screens.
    This routine never receives or queries a candidate weight matrix.
    """
    if assume_nonnegative_linear is not True:
        raise ValueError("an independent guarantee of a fixed nonnegative linear map is required")
    if method not in METHODS:
        raise ValueError("unknown deterministic method")
    if any(not isinstance(k, str) or type(v) is not int or v < 0 for k, v in amounts.items()):
        raise ValueError("expected work IDs mapped to nonnegative integer metrics")
    ids = tuple(sorted(amounts))
    if method == "blocks":
        blocks = partition(ids, expected)
    else:
        _supports(ids, expected)
        blocks = ()
    plan = list(_masks(ids, method, blocks))
    return _run_plan(amounts, actual, expected, method=method, plan=plan, blocks=blocks,
                     certifying=(method == "blocks"))


def _run_plan(amounts, actual, expected, *, method, plan, blocks=(), certifying=False) -> dict:
    """Execute an internally validated list of nonempty binary masks.

    The mask designer must prove sufficiency before passing certifying=True.
    This routine checks responses and accounting, not a plan's mathematical rank.
    """
    ids = set(amounts)
    if not plan or any(not mask or len(set(mask)) != len(mask) or not set(mask) <= ids
                       for _, mask in plan):
        raise ValueError("invalid plan: each mask must be a nonempty subset of fact IDs")
    contract = oracle(expected, amounts)
    a0 = _clean(actual(()))
    b0 = contract(())
    keys = a0.keys() | b0.keys()
    if any(v < 0 for v in a0.values()):
        raise ValueError("negative baseline violates the declared assumptions")
    result = {
        "method": method, "current_agreement": a0 == b0, "planned_screens": len(plan),
        "block_sizes": [len(g) for g in blocks], "rounds": 0, "steps": 0, "replays": 0,
        "calls": 1, "first_difference": None, "witness": None, "path": [],
    }

    def read(subset):
        a = _clean(actual(subset))
        b = contract(subset)
        result["calls"] += 1
        if a.keys() != a0.keys():
            raise ValueError("intervention changed the group universe")
        if any(v is not a0[k] and v < a0[k] for k, v in a.items()):
            raise ValueError("negative shift violates the declared assumptions")
        # The local adapter often reuses untouched immutable fractions.
        # Fresh values from any other adapter still take the exact path.
        diff = {k: d for k in keys
                if not (a.get(k) is a0.get(k) and b.get(k) is b0.get(k))
                if (d := (a.get(k, 0) - a0.get(k, 0)) - (b.get(k, 0) - b0.get(k, 0)))}
        return diff, a, b

    for name, active in plan:
        delta, _, _ = read(active)
        result["rounds"] += 1
        if not delta:
            continue
        result["first_difference"] = {"mask": name, "n": len(active)}
        while len(active) > 1:
            mid = len(active) // 2
            left, right = active[:mid], active[mid:]
            first, _, _ = read(left)
            result["steps"] += 1
            result["path"].append({"left": len(left), "right": len(right),
                                   "keep": "left" if first else "right"})
            if first:
                active, delta = left, first
            else:
                active = right
        wid, = active
        replay, a1, b1 = read(active)
        result["replays"] = 1
        if replay != delta:
            raise ValueError("single-work replay disagrees with the incremental response")
        result["witness"] = groups_for_witness(wid, amounts[wid], a0, b0, a1, b1)
        result["status"] = "counterexample"
        return result
    if a0 != b0:
        # A fixed extra zero-valued row is a legal linear response, but output
        # keys are part of the reporting contract. Compare the two numeric
        # vectors on their union before diagnosing a contradictory intercept.
        same_values = all(a0.get(g, 0) == b0.get(g, 0) for g in keys)
        if same_values:
            result["current_key_difference"] = {
                "candidate_only": sorted(a0.keys() - b0.keys()),
                "contract_only": sorted(b0.keys() - a0.keys()),
            }
        elif method == "blocks" and certifying:
            # A completed block plan alone identifies the coefficients. An
            # anchor plan also needs the baseline as a separate measurement.
            raise ValueError("all block shifts agree but baseline values differ after zero "
                             "extension. Check for an intercept or other violation of linearity")
        result["status"] = "current_disagreement"
    else:
        result["status"] = "certified" if certifying else "inconclusive"
    return result


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    choice = p.add_mutually_exclusive_group()
    choice.add_argument("--split", choices=SPLITS, default="dev")
    choice.add_argument("--data", type=Path)
    p.add_argument("--policy", choices=POLICIES, required=True)
    p.add_argument("--sql-file", type=Path, required=True)
    p.add_argument("--method", choices=METHODS + ("anchor",), default="blocks")
    p.add_argument("--out", type=Path)
    args = p.parse_args(argv)
    try:
        s = read_snapshot(args.data.read_bytes()) if args.data else snapshot(args.split)
        sql = args.sql_file.read_text(encoding="utf-8")
        try:
            candidate = oracle(materialize(s, sql), s.citations)
            b = reference(s, args.policy)
            if args.method == "anchor":
                from .anchor import certify as anchored
                row = anchored(s.citations, candidate, b, assume_nonnegative_linear=True)
            else:
                row = certify(s.citations, candidate, b, method=args.method,
                              assume_nonnegative_linear=True)
        except Unsupported as exc:
            row = {"status": "unsupported", "error": str(exc), "error_code": exc.code,
                   "method": args.method}
        row.update(schema="sharecheck.deterministic.v1", split=s.id, policy=args.policy)
        if args.out:
            save(args.out, row)
        else:
            print(dumps(row, indent=2))
        return {"certified": 0, "counterexample": 1, "current_disagreement": 1,
                "unsupported": 2, "inconclusive": 3}[row["status"]]
    except (ValueError, TypeError, KeyError, OSError) as exc:
        print(f"sharecheck.certificate: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
