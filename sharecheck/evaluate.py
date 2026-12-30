"""Compare exact attribution, summary tests, and aggregate-only interventions."""
from __future__ import annotations

from collections import Counter
from fractions import Fraction

from .contract import Weights, reference
from .data import Candidate, Snapshot
from .probe import BUDGET, SEED, aggregate, groups_for_witness, oracle, point_order, probe
from .sqlite_runner import Unsupported, materialize


def _sum_by_work(weights: Weights) -> dict[str, Fraction]:
    result: dict[str, Fraction] = {}
    for (wid, _), value in weights.items():
        result[wid] = result.get(wid, Fraction()) + value
    return result


def weak_checks(data: Snapshot, actual: Weights, expected: Weights) -> dict:
    a = aggregate(actual, data.citations)
    b = aggregate(expected, data.citations)
    checks = {
        "total": sum(a.values(), Fraction()) == sum(b.values(), Fraction()),
        "current": a == b,
        "per_work": _sum_by_work(actual) == _sum_by_work(expected),
        "support": actual.keys() == expected.keys(),
    }
    checks["combined"] = all(checks.values())
    checks["exact"] = actual == expected
    return checks


def disagreements(actual: Weights, expected: Weights) -> set[str]:
    return {wid for wid, inst in actual.keys() | expected.keys()
            if actual.get((wid, inst), 0) != expected.get((wid, inst), 0)}


def replay(data: Snapshot, actual: Weights, expected: Weights, wid: str) -> dict:
    """Replay the full before/after sums, independent of the probe selection."""
    values = data.citations
    if wid not in values:
        raise ValueError("replay ID is not a work in this snapshot")
    bumped = {**values, wid: values[wid] + 1}
    return groups_for_witness(wid, values[wid], aggregate(actual, values),
                              aggregate(expected, values), aggregate(actual, bumped),
                              aggregate(expected, bumped))


def _random_point_check(data: Snapshot, actual: Weights, expected: Weights,
                        seed: int, budget: int) -> dict:
    seq = point_order(tuple(sorted(data.ids)), data.id, seed)
    cap = min(len(seq), budget + (len(seq) - 1).bit_length() + 1)
    a, b = oracle(actual, data.citations), oracle(expected, data.citations)
    a0, b0 = a(()), b(())
    hit = None
    for i, wid in enumerate(seq[:cap], 1):
        a1, b1 = a((wid,)), b((wid,))
        if any(a1.get(g, 0) - a0.get(g, 0) != b1.get(g, 0) - b0.get(g, 0)
               for g in a0.keys() | b0.keys()):
            hit = i
            break
    return {"found": hit is not None and hit <= budget, "found_at_cap": hit is not None,
            "first": hit, "cap": cap, "calls": 1 + (hit if hit is not None else cap)}


def audit(data: Snapshot, candidate: Candidate, *, seed: int = SEED, budget: int = BUDGET,
          probe_only: bool = False) -> dict:
    """In probe_only mode never use the exact comparison or its fallback witness."""
    result = {
        "id": candidate.id, "policy": candidate.policy, "sql_sha256": candidate.sha256,
        "split": data.id, "seed": seed, "budget": budget,
        "status": "unsupported", "error": None, "error_code": None,
        "checks": None, "probe": None, "witness": None,
        "witness_source": None, "point": None, "different_works": None,
    }
    try:
        actual = materialize(data, candidate.sql)
    except Unsupported as exc:
        result.update(error=str(exc), error_code=exc.code)
        return result
    expected = reference(data, candidate.policy)
    observed = probe(data.citations, oracle(actual, data.citations),
                     oracle(expected, data.citations), seed=seed, split=data.id, budget=budget)
    witness = observed.pop("witness")
    result.update(probe=observed, witness=witness, witness_source="probe" if witness else None)
    if probe_only:
        result["status"] = ("counterexample" if witness else
                            "current_disagreement" if not observed["current_agreement"] else "inconclusive")
        return result
    checks = weak_checks(data, actual, expected)
    wrong = disagreements(actual, expected)
    if checks["exact"] != (not wrong) or checks["current"] != observed["current_agreement"]:
        raise AssertionError("inconsistent exact or current comparison")
    point = _random_point_check(data, actual, expected, seed, budget)
    if checks["exact"] and (not checks["combined"] or witness or point["found_at_cap"]):
        raise AssertionError("false alarm on an exact match")
    result.update(checks=checks, point=point, different_works=len(wrong),
                  status="pass" if checks["exact"] else "fail")
    if witness:
        if witness["work_id"] not in wrong or replay(data, actual, expected, witness["work_id"]) != witness:
            raise AssertionError("failed independent witness replay")
    elif wrong:
        result.update(witness=replay(data, actual, expected, min(wrong)), witness_source="exact")
    return result


def summarize(rows: list[dict], split: str, source: str) -> dict:
    if any(r["split"] != split for r in rows):
        raise ValueError("summary requires one split")
    counts = Counter(r["status"] for r in rows)
    if counts.keys() - {"pass", "fail", "unsupported"}:
        raise ValueError("summary requires a full exact audit")
    failures = [r for r in rows if r["status"] == "fail"]
    summary = {"split": split, "source": source, "n": len(rows),
               **{key: counts[key] for key in ("pass", "fail", "unsupported")}}
    for check in ("current", "total", "per_work", "support", "combined"):
        summary["miss_" + check] = sum(r["checks"][check] for r in failures)
        summary["false_alarm_" + check] = sum(not r["checks"][check]
                                                  for r in rows if r["status"] == "pass")
    summary["miss_probe"] = sum(not r["probe"]["found"] for r in failures)
    summary["miss_point"] = sum(not r["point"]["found"] for r in failures)
    summary["miss_point_at_cap"] = sum(not r["point"]["found_at_cap"] for r in failures)
    summary["probe_calls"] = sum(r["probe"]["calls"] for r in rows if r["probe"])
    summary["point_calls"] = sum(r["point"]["calls"] for r in rows if r["point"])
    summary["false_alarm_probe"] = sum(r["probe"]["found"] for r in rows if r["status"] == "pass")
    return summary


def bench(data: list[Snapshot], candidates: list[Candidate], *, source: str = "external",
          seed: int = SEED, budget: int = BUDGET) -> dict:
    if not candidates or len({c.id for c in candidates}) != len(candidates):
        raise ValueError("expected nonempty unique candidate identifiers")
    if not data or len({s.id for s in data}) != len(data):
        raise ValueError("expected nonempty unique split identifiers")
    report = {"schema": "sharecheck.bench.v1", "seed": seed, "budget": budget,
              "source": source, "snapshots": [d.summary() for d in data],
              "rows": [], "summary": []}
    for part in data:
        rows = [audit(part, c, seed=seed, budget=budget) for c in candidates]
        report["rows"].extend(rows)
        report["summary"].append(summarize(rows, part.id, source))
    return report
