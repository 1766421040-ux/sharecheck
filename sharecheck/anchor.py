"""Post-hoc, exact tests using a large reference row and the observed baseline.

A plan is made exclusively from citation counts and the reference. The verifier
checks the actual masks, independently of the heuristic used to construct them.
For the observation model, lower bound and counterexamples see docs/ANCHOR.md.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from itertools import combinations, islice
from math import comb

from .certificate import _run_plan, _supports, certify as block_certify, partition
from .contract import Weights
from .probe import Oracle


class NoPlan(ValueError):
    """The specific construction does not cover this input."""


@dataclass(frozen=True)
class Plan:
    """Row j must contain exactly the jth (sorted) anchor and a subset of U."""
    group: str
    rows: tuple[tuple[str, ...], ...]


def _structure(amounts: Mapping[str, int], expected: Weights):
    if any(not isinstance(w, str) or type(c) is not int or c < 0 for w, c in amounts.items()):
        raise ValueError("expected string work IDs and nonnegative integer metrics")
    ids = tuple(sorted(amounts))
    supports = _supports(ids, expected)
    by_group = defaultdict(set)
    for w, groups in supports.items():
        for g in groups:
            by_group[g].add(w)
    return supports, by_group


def _width(size: int) -> int:
    k = 1
    while comb(k, (k + 1) // 2) < size:
        k += 1
    return k


def make_plan(amounts: Mapping[str, int], expected: Weights) -> Plan:
    """Build a deterministic plan or raise NoPlan. Failure is not impossibility."""
    supports, by_group = _structure(amounts, expected)
    group = min(by_group, key=lambda g: (-len(by_group[g]), g))
    h = by_group[group]
    u = set(amounts) - h
    if not u:
        raise NoPlan("largest reference group already covers every work")
    if sum(amounts[w] for w in h) <= max(amounts[w] for w in u):
        raise NoPlan("the baseline gives no strict positive margin for every outside work")
    # Pick zero-metric anchors that cannot contaminate an outside group's tests.
    outside_groups = {g for i in u for g in supports[i]}
    available = [w for w in sorted(h) if not amounts[w] and supports[w].isdisjoint(outside_groups)]
    outside = {(i, g): b for (i, g), b in expected.items() if i in u}
    blocks = partition(tuple(sorted(u)), outside)
    widths = [_width(len(block)) for block in blocks]
    if sum(widths) > len(available):
        raise NoPlan(f"need {sum(widths)} disjoint zero-metric anchors, found {len(available)}")
    rows = {w: {w} | (u if amounts[w] else set()) for w in sorted(h)}
    start = 0
    for block, width in zip(blocks, widths):
        # Equal positive Hamming weights make any two codes incomparable:
        # each work has a bit set where the other one has a zero.
        codes = combinations(range(width), (width + 1) // 2)
        for i, positions in zip(block, islice(codes, len(block))):
            for bit in positions:
                rows[available[start + bit]].add(i)
        start += width
    return Plan(group, tuple(tuple(sorted(mask)) for mask in rows.values()))


def verify_plan(amounts: Mapping[str, int], expected: Weights, plan: Plan) -> dict:
    """Validate the actual masks, without inspecting any candidate response.

    The proof only needs one anchor per row, positive calibration, and one
    isolating test per outside work and group with outside reference support.
    It does not rely on the particular coloring, coding or planner above.
    """
    supports, by_group = _structure(amounts, expected)
    if not isinstance(plan, Plan) or plan.group not in by_group:
        raise ValueError("missing reference group for plan")
    h = by_group[plan.group]
    u = set(amounts) - h
    if not u or len(h) != max(map(len, by_group.values())):
        raise ValueError("expected a largest reference group with a nonempty complement")
    if type(plan.rows) is not tuple or len(plan.rows) != len(h):
        raise ValueError("expected one row per anchor")
    membership = dict.fromkeys(amounts, 0)
    margin = {i: -amounts[i] for i in u}
    code_rows = 0
    for j, (anchor, row) in enumerate(zip(sorted(h), plan.rows)):
        if type(row) is not tuple or len(row) != len(set(row)) or not set(row) <= amounts.keys():
            raise ValueError("rows must be tuples of distinct known work IDs")
        if h.intersection(row) != {anchor}:
            raise ValueError("each row must include exactly its own anchor")
        if not amounts[anchor] and len(row) > 1:
            code_rows += 1
        for w in row:
            membership[w] |= 1 << j
            if w != anchor:
                margin[w] += amounts[anchor]
    if min(margin.values()) <= 0:
        raise ValueError("nonpositive calibration margin")
    outside_groups = {g for i in u for g in supports[i]}
    for g in sorted(outside_groups):
        # Each bit is a query. 'seen' means >=1 reference contributor
        # to g, 'multiple' means >=2. Either test covers outsiders too.
        seen = multiple = 0
        for w in by_group[g]:
            multiple |= seen & membership[w]
            seen |= membership[w]
        for i in u:
            forbidden = multiple if i in by_group[g] else seen
            if not membership[i] & ~forbidden:
                raise ValueError(f"no isolating query for {i} and {g}")
    return {
        "group": plan.group, "anchors": len(h), "outside_works": len(u),
        "min_margin": min(margin.values()), "isolation_pairs": len(u) * len(outside_groups),
        "zero_rows_used": code_rows,
        "zero_rows_available": sum(not amounts[i] and supports[i].isdisjoint(outside_groups)
                                   for i in h),
    }


def certify(amounts: Mapping[str, int], actual: Oracle, expected: Weights, *,
            assume_nonnegative_linear: bool = False, plan: Plan | None = None) -> dict:
    """Only verified plans can certify. On construction failure use the block method.

    A malformed user-supplied plan is rejected before any candidate query.
    The caller must enforce fixed exact nonnegative linear responses.
    """
    if assume_nonnegative_linear is not True:
        raise ValueError("an independent guarantee of a fixed nonnegative linear map is required")
    if plan is None:
        try:
            plan = make_plan(amounts, expected)
        except NoPlan as exc:
            result = block_certify(amounts, actual, expected, method="blocks",
                                   assume_nonnegative_linear=True)
            result["anchor_fallback"] = str(exc)
            return result
    validated = verify_plan(amounts, expected, plan)
    masks = [(f"anchor/{w}", mask)
             for w, mask in zip(sorted(i for i, g in expected if g == plan.group), plan.rows)]
    result = _run_plan(amounts, actual, expected, method="anchor", plan=masks, certifying=True)
    result["plan_checks"] = validated
    return result
