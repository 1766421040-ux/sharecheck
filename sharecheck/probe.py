"""Find a single changed fact using only an interface for group totals.

The caller supplies two functions. Neither the discovery algorithm nor its
bisection routine sees a weight matrix. A call means observing group totals
after adding one unit to each ID in a given tuple on the SAME baseline.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from fractions import Fraction
import random

from .contract import Groups, Weights

SEED = 20261230
BUDGET = 8
Oracle = Callable[[tuple[str, ...]], Mapping[str, Fraction | int]]


def aggregate(weights: Weights, amounts: Mapping[str, int]) -> Groups:
    """Keep zero-valued groups present even when all contributions are zero."""
    out: Groups = {}
    for (wid, inst), credit in weights.items():
        out[inst] = out.get(inst, Fraction()) + credit * amounts[wid]
    return out


def oracle(weights: Weights, amounts: Mapping[str, int]) -> Oracle:
    """Answer from a cached baseline and the added units.

    The adapter owns the matrix. Probe clients can only call answer(). For a
    final witness, evaluate.replay independently recomputes both full products.
    """
    base = aggregate(weights, amounts)
    columns: dict[str, list[tuple[str, Fraction]]] = {wid: [] for wid in amounts}
    for (wid, inst), weight in weights.items():
        columns[wid].append((inst, weight))

    def answer(added: tuple[str, ...]) -> Groups:
        values = base.copy()
        if len(set(added)) != len(added):
            raise ValueError("each fact can be bumped at most once")
        for wid in added:
            for inst, weight in columns[wid]:
                values[inst] += weight
        return values

    return answer


def _clean(raw: Mapping[str, Fraction | int]) -> Groups:
    if not isinstance(raw, Mapping) or any(not isinstance(k, str) or
            (type(v) is not int and not isinstance(v, Fraction)) for k, v in raw.items()):
        raise ValueError("oracle must return a map from string to exact int or Fraction")
    return {k: v if isinstance(v, Fraction) else Fraction(v) for k, v in raw.items()}


def groups_for_witness(wid: str, citations: int, actual: Groups, expected: Groups,
                       bumped: Groups, bumped_ref: Groups) -> dict:
    if actual.keys() != bumped.keys() or expected.keys() != bumped_ref.keys():
        raise ValueError("group keys must stay fixed when a value changes")
    groups = []
    for name in sorted(set(actual) | set(expected)):
        a0, e0 = actual.get(name, 0), expected.get(name, 0)
        a1, e1 = bumped.get(name, 0), bumped_ref.get(name, 0)
        if a1 - a0 != e1 - e0:
            groups.append({
                "institution_id": name,
                "actual_before": str(a0), "expected_before": str(e0),
                "actual_after": str(a1), "expected_after": str(e1),
                "actual_delta": str(a1 - a0), "expected_delta": str(e1 - e0),
                "actual_present": name in actual, "expected_present": name in expected,
            })
    if not groups:
        raise ValueError("single-fact intervention did not reproduce disagreement")
    return {"work_id": wid, "citations": citations, "groups": groups}


def projection_sets(ids: tuple[str, ...], split: str, seed: int, budget: int):
    rng = random.Random(f"sharecheck/v1/{split}/{seed}/sets")
    for _ in range(budget):
        yield tuple(k for k in ids if rng.getrandbits(1))


def point_order(ids: tuple[str, ...], split: str, seed: int) -> list[str]:
    rng = random.Random(f"sharecheck/v1/{split}/{seed}/point")
    return [wid for _, wid in sorted((rng.getrandbits(128), wid) for wid in ids)]


def probe(amounts: Mapping[str, int], actual: Oracle, expected: Oracle, *,
          split: str = "custom", seed: int = SEED, budget: int = BUDGET) -> dict:
    """Find a real +1 disagreement. No hit is an inconclusive outcome.

    For a nonzero difference matrix, each independent random binary probe
    misses with probability at most 1/2 under exact, fixed linear responses.
    A preselected seed makes the run replayable, not infallible.
    """
    ids = tuple(sorted(amounts))
    if not ids or any(type(v) is not int or v < 0 for v in amounts.values()):
        raise ValueError("expected nonempty nonnegative integer metric vector")
    if type(budget) is not int or not 0 <= budget <= 4096 or type(seed) is not int:
        raise ValueError("budget must be 0..4096 and seed must be an integer")
    a0, b0 = _clean(actual(())), _clean(expected(()))
    keys = set(a0) | set(b0)
    trace = {"found": False, "rounds": 0, "steps": 0, "calls": 1,
             "sets": [], "path": [], "replays": 0, "witness": None,
             "current_agreement": a0 == b0}

    def read(subset: tuple[str, ...]):
        a, b = _clean(actual(subset)), _clean(expected(subset))
        trace["calls"] += 1
        if a.keys() != a0.keys() or b.keys() != b0.keys():
            raise ValueError("oracle changed the group universe")
        return {k: x for k in keys
                if not (a.get(k) is a0.get(k) and b.get(k) is b0.get(k))
                if (x := (a.get(k, 0) - a0.get(k, 0)) - (b.get(k, 0) - b0.get(k, 0)))}

    for active in projection_sets(ids, split, seed, budget):
        trace["rounds"] += 1
        delta = read(active)
        trace["sets"].append({"size": len(active), "different": bool(delta)})
        if not delta:
            continue
        if not active:
            raise ValueError("oracle returned different totals for an unchanged dataset")
        while len(active) > 1:
            mid = len(active) // 2
            left, right = active[:mid], active[mid:]
            diff_left = read(left)
            trace["steps"] += 1
            trace["path"].append({"left": len(left), "right": len(right),
                                  "keep": "left" if diff_left else "right"})
            if diff_left:
                active, delta = left, diff_left
            else:
                # D(left) + D(right) = D(active). No need to query both sides.
                active = right
        wid, = active
        a1, b1 = _clean(actual(active)), _clean(expected(active))
        trace["witness"] = groups_for_witness(wid, amounts[wid], a0, b0, a1, b1)
        replay = {g["institution_id"]: Fraction(g["actual_delta"]) - Fraction(g["expected_delta"])
                  for g in trace["witness"]["groups"]}
        if replay != delta:
            raise ValueError("bisection delta did not reproduce. Oracle may not be linear or stable")
        trace["calls"] += 1
        trace["replays"] = 1
        trace["found"] = True
        break
    return trace
