"""Reference policies over nested records. No SQL or SQL helpers are used here."""
from __future__ import annotations

from collections import defaultdict
from fractions import Fraction
from itertools import combinations
from typing import Iterable

from .data import POLICIES, UNKNOWN, Snapshot, Work

Weights = dict[tuple[str, str], Fraction]
Groups = dict[str, Fraction]


def shares(work: Work, policy: str) -> Groups:
    if policy not in POLICIES:
        raise ValueError(f"unknown policy {policy!r}")
    positions = [row or (UNKNOWN,) for row in work.byline] or [(UNKNOWN,)]
    if policy in ("full", "equal"):
        names = sorted({inst for pos in positions for inst in pos})
        share = Fraction(1, 1 if policy == "full" else len(names))
        return dict.fromkeys(names, share)
    denominator = sum(map(len, positions))
    result: Groups = defaultdict(Fraction)
    for pos in positions:
        for inst in pos:
            if policy == "author":
                result[inst] += Fraction(1, len(positions) * len(pos))
            else:
                result[inst] += Fraction(1, denominator)
    return dict(sorted(result.items()))


def reference(data: Snapshot, policy: str) -> Weights:
    return {(work.work_id, inst): value
            for work in data.works for inst, value in shares(work, policy).items()}


def as_strings(values: Groups) -> dict[str, str]:
    return {key: str(values[key]) for key in sorted(values)}


def story(work: Work, title: str, note: str) -> dict:
    return {**work.record(), "title": title, "note": note,
            "weights": {p: as_strings(shares(work, p)) for p in POLICIES}}


def clarify(data: Snapshot, policies: Iterable[str] = POLICIES) -> dict:
    """Return a minimum set of real +1 interventions separating all separable pairs.

    The objective is lexicographic in witness count, link count, and sorted IDs.
    With four policies at most six bits are needed. An inseparable pair must not
    trigger a clarification that cannot be demonstrated on the chosen data.
    """
    options = tuple(policies)
    if not options or len(set(options)) != len(options) or any(p not in POLICIES for p in options):
        raise ValueError("expected a nonempty list of distinct supported policies")
    pairs = list(combinations(options, 2))
    target = 0
    best = {0: (0, 0, ())}
    masks = {}
    index = {w.work_id: w for w in data.works}
    for wid in sorted(index):
        work = index[wid]
        columns = {p: shares(work, p) for p in options}
        mask = sum(1 << j for j, (a, b) in enumerate(pairs) if columns[a] != columns[b])
        masks[wid] = mask
        if not mask:
            continue
        target |= mask
        # Same current bitmask implies the same future options. Only the
        # lexicographically best prefix for this bitmask can be useful.
        for state, (count, cost, path) in tuple(best.items()):
            union = state | mask
            proposal = (count + 1, cost + work.reading_cost, path + (wid,))
            if union not in best or proposal < best[union]:
                best[union] = proposal
    count, cost, chosen = best[target]
    unresolved = [list(pair) for j, pair in enumerate(pairs) if not target & (1 << j)]
    evidence = [{
        **index[wid].record(),
        "weights": {p: as_strings(shares(index[wid], p)) for p in options},
        "separates": [list(pair) for j, pair in enumerate(pairs) if masks[wid] & (1 << j)],
    } for wid in chosen]
    return {"policies": list(options), "n_pairs": len(pairs),
            "unresolved": unresolved, "n_works": count, "cost": cost,
            "evidence": evidence, "split": data.id}
