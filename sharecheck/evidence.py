"""Validate complete main-study records before deriving supplementary results.

Supplementary scripts must take source, split order, candidates, seed and budget
from the study design, never infer the denominator from the report under test.
"""
from __future__ import annotations

from .data import Candidate, Snapshot, dumps
from .evaluate import bench
from .probe import BUDGET, SEED


def require_report(record: dict, parts: list[Snapshot], candidates: list[Candidate], *,
                   source: str, seed: int = SEED, budget: int = BUDGET) -> None:
    """Independently recompute all rows, diagnostics, costs and summaries."""
    if not isinstance(record, dict) or set(record) != {
            "schema", "source", "snapshots", "rows", "summary", "seed", "budget"}:
        raise ValueError("unexpected assessment fields")
    rows = record["rows"]
    header = {"schema": "sharecheck.bench.v1", "source": source, "seed": seed, "budget": budget,
              "snapshots": [s.summary() for s in parts]}
    if dumps({k: record[k] for k in header}) != dumps(header):
        raise ValueError("wrong study settings or snapshot metadata")
    expected = [(s.id, c.id, c.policy, c.sha256) for s in parts for c in candidates]
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise ValueError("assessment rows must be an array of objects")
    observed = [(r.get("split"), r.get("id"), r.get("policy"), r.get("sql_sha256"))
                for r in rows]
    if expected != observed:
        raise ValueError("incomplete, reordered or changed candidate/snapshot pairs")
    fresh = bench(parts, candidates, source=source, seed=seed, budget=budget)
    # Distinguish JSON booleans from integers, even where Python's == would not.
    if dumps(record) != dumps(fresh):
        raise ValueError("assessment differs from independent replay")
