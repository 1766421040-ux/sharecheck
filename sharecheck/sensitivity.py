"""Replay many fixed random seeds using columns of the signed error matrix.

This simulator accelerates a parameter sweep. The primary audit in evaluate.py
uses only aggregate calls during discovery. Before using the simulator, compare
its default-seed trace against that primary path, including failed searches.
"""
from __future__ import annotations

from collections import defaultdict

from .contract import Weights, reference
from .data import Candidate, Snapshot
from .probe import BUDGET, SEED, point_order, projection_sets
from .sqlite_runner import materialize

BUDGETS = (1, 2, 4, 8)
SEEDS = tuple(range(64))


class ErrorColumns:
    """Sparse error rows, represented by bitsets for common one-sign rows."""
    def __init__(self, ids: tuple[str, ...], actual: Weights, expected: Weights):
        self.ids = ids
        grouped = defaultdict(list)
        self.bad = set()
        self.bits = {wid: 1 << j for j, wid in enumerate(ids)}
        for wid, group in sorted(actual.keys() | expected.keys()):
            delta = actual.get((wid, group), 0) - expected.get((wid, group), 0)
            if delta:
                grouped[group].append((self.bits[wid], delta))
                self.bad.add(wid)
        self.single_sign = 0
        self.mixed = []
        for row in grouped.values():
            if all(v < 0 for _, v in row) or all(v > 0 for _, v in row):
                self.single_sign |= sum(key for key, _ in row)
            else:
                self.mixed.append(row)

    def differs(self, subset: tuple[str, ...]) -> bool:
        if not self.bad:
            return False
        mask = sum(self.bits[w] for w in subset)
        if self.single_sign & mask:
            return True
        return any(sum(v for key, v in row if key & mask) for row in self.mixed)

    def trace(self, split: str, seed: int, budget: int) -> dict:
        tests, path = [], []
        picked = None
        for active in projection_sets(self.ids, split, seed, budget):
            hit = self.differs(active)
            tests.append({"size": len(active), "different": hit})
            if not hit:
                continue
            while len(active) > 1:
                n = len(active) // 2
                left, right = active[:n], active[n:]
                pick_left = self.differs(left)
                path.append({"left": len(left), "right": len(right),
                             "keep": "left" if pick_left else "right"})
                active = left if pick_left else right
            picked, = active
            if picked not in self.bad:
                raise AssertionError("simulation lost its nonzero column")
            break
        return {"sets": tests, "path": path, "picked": picked}

    def verify_default(self, row: dict, split: str) -> None:
        plan = self.trace(split, SEED, BUDGET)
        real = row["probe"]
        if not (plan["sets"] == real["sets"] and plan["path"] == real["path"]
                and plan["picked"] == (row["witness"]["work_id"] if real["found"] else None)):
            raise AssertionError("simulation did not reproduce default-seed aggregate probes")
        cap = row["point"]["cap"]
        first = next((i for i, wid in enumerate(point_order(self.ids, split, SEED)[:cap], 1)
                      if wid in self.bad), None)
        if first != row["point"]["first"]:
            raise AssertionError("simulation did not reproduce default-seed point sampling")


def _tally(error: ErrorColumns, split: str, seed: int) -> list[dict]:
    plan = error.trace(split, seed, max(BUDGETS))
    size = len(error.ids)
    first = next((i for i, w in enumerate(point_order(error.ids, split, seed), 1)
                  if w in error.bad), size + 1)
    results = []
    for budget in BUDGETS:
        calls_cap = min(size, budget + (size - 1).bit_length() + 1)
        rounds = min(budget, len(plan["sets"]))
        found = plan["picked"] is not None and len(plan["sets"]) <= budget
        results.append({
            "seeds": 1, "probe_hit": int(found), "probe_calls": 1 + rounds +
                (len(plan["path"]) + 1 if found else 0),
            "screen_calls": 1 + rounds, "point_hit": int(first <= budget and first <= size),
            "point_calls": 1 + min(first, budget, size), "cap_hit": int(first <= calls_cap),
            "cap_calls": 1 + min(first, calls_cap),
        })
    return results


def sweep(data: list[Snapshot], candidates: list[Candidate], report: dict) -> dict:
    if report["seed"] != SEED or report["budget"] != BUDGET:
        raise ValueError("sensitivity requires the default benchmark")
    by_name = {c.id: c for c in candidates}
    by_split = {part.id: part for part in data}
    records = []
    for row in report["rows"]:
        if row["status"] == "unsupported":
            continue
        part = by_split[row["split"]]
        candidate = by_name[row["id"]]
        if row["sql_sha256"] != candidate.sha256 or row["policy"] != candidate.policy:
            raise ValueError("candidate changed between primary evaluation and sweep")
        error = ErrorColumns(tuple(sorted(part.ids)), materialize(part, candidate.sql),
                             reference(part, candidate.policy))
        if len(error.bad) != row["different_works"]:
            raise AssertionError("column error count mismatch")
        error.verify_default(row, part.id)
        totals = [defaultdict(int) for _ in BUDGETS]
        for seed in SEEDS:
            for j, metrics in enumerate(_tally(error, part.id, seed)):
                for key, value in metrics.items():
                    totals[j][key] += value
        for b, total in zip(BUDGETS, totals):
            records.append({"id": candidate.id, "split": part.id, "status": row["status"],
                            "different_works": len(error.bad), "budget": b, **total})
    return {"schema": "sharecheck.sensitivity.v1", "source": report["source"],
            "seeds": list(SEEDS), "budgets": list(BUDGETS), "rows": records}
