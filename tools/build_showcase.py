"""Bundle one ShareCheck showcase export into an offline, network-free viewer.

Run from the repository root. The only inputs are an audit export and the
template next to this script. The browser never executes a candidate query.
"""
from __future__ import annotations

import argparse
from collections import Counter
from difflib import unified_diff
from fractions import Fraction
import hashlib
from itertools import combinations
import json
from pathlib import Path
import re
from typing import Any

TEMPLATE = Path(__file__).with_name("showcase.html")
MARKER = "@@SHARECHECK_EXPORT@@"
UNKNOWN = "__UNKNOWN__"
# The optional proof panel explains the published v1 construction specifically.
# Fingerprints cover canonical JSON, independent of whitespace or key order.
POSTHOC_V1 = {
    "anchor.json": "22da949a70ac218da2705b85c9b6aa4efa4f976ddb71e0f3882aef29dd4f89a4",
    "hand-deterministic.json": "f8abc7d3fce7b95252a0ac965472aa968a6874bcc91572f969cff74702d105d9",
    "stress-deterministic.json": "5e9c3dea425c1604e876548492aca83f60a4a9ea74924f5b744208e10699d714",
    "qwen-individual.json": "831b57121ccd1561ae6a55805c54b95e7080dc7637b6281e82b99c4ce0e7e858",
    "qwen-scores.json": "c9c86721ae802290d56c9011b64546c9485d45805ac826835536ecdb54774f4a",
}
POLICIES = {"full", "equal", "link", "author"}
CHECKS = ("total", "current", "per_work", "support", "exact")
WEIGHT_KEYS = (
    "actual_before", "expected_before", "actual_after", "expected_after",
    "actual_delta", "expected_delta",
)


def _require(ok: bool, reason: str) -> None:
    if not ok:
        raise ValueError(reason)


def _digest(value: Any) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                         allow_nan=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _fraction(value: Any) -> Fraction:
    _require(
        isinstance(value, str) and bool(re.fullmatch(r"-?[0-9]+(?:/[1-9][0-9]*)?", value)),
        f"Expected an integer or rational string, got {value!r}",
    )
    return Fraction(value)


def _ordinal(value: Any, key: str) -> int:
    _require(
        type(value) is int and 0 <= value < 2**53,
        f"{key} must be a nonnegative, exactly representable integer",
    )
    return value


def _check_story(story: dict[str, Any]) -> None:
    """Check each share from the byline. Matching totals alone are insufficient."""
    work_id = story["work_id"]
    _require(bool(re.fullmatch(r"W[0-9]+", work_id)), "Expected an OpenAlex work ID")
    _ordinal(story["citations"], "citations")
    _ordinal(story["citations"] + 1, "citations + 1")
    byline = story["byline"]
    _require(isinstance(byline, list) and all(isinstance(row, list) for row in byline),
             "Expected a byline of institution lists")
    for row in byline:
        _require(len(set(row)) == len(row) and all(re.fullmatch(r"I[0-9]+", g) for g in row),
                 "Expected distinct OpenAlex institution IDs for each byline position")
    rows = [row or [UNKNOWN] for row in byline or [[]]]
    groups = {g for row in rows for g in row}
    n_links = sum(map(len, rows))
    for policy in POLICIES:
        _require(set(story["weights"][policy]) == groups, f"{work_id}: incomplete groups for {policy}")
    for g in groups:
        linked = [row for row in rows if g in row]
        expected = {
            "full": Fraction(1),
            "equal": Fraction(1, len(groups)),
            "author": sum(Fraction(1, len(rows) * len(row)) for row in linked),
            "link": Fraction(len(linked), n_links),
        }
        for policy, share in expected.items():
            _require(_fraction(story["weights"][policy][g]) == share,
                     f"{work_id}: wrong {policy} share for {g}")


def _check_clarification(info: dict, stories: dict) -> None:
    """Only state that a work separates two policies when their vectors differ."""
    evidence = info["evidence"]
    _require(info["n_works"] == len(evidence), "Incorrect clarification count")
    cost = 0
    for item in evidence:
        story = stories[item["work_id"]]
        cost += sum(max(len(row), 1) for row in story["byline"] or [[]])
        vectors = {key: {g: _fraction(v) for g, v in weights.items()}
                   for key, weights in story["weights"].items()}
        separated = {frozenset((p, q)) for p, q in combinations(POLICIES, 2)
                     if vectors[p] != vectors[q]}
        _require(len(item["separates"]) == len(separated)
                 and {frozenset(pair) for pair in item["separates"]} == separated,
                 "Claimed policy pairs do not match shares")
    _require(info["cost"] == cost, "Incorrect clarification cost")


def _check_probe(ex: dict[str, Any]) -> None:
    """Verify the replay trace when the exporter includes a detailed path."""
    probe = ex.get("probe")
    if not probe or "sets" not in probe or "path" not in probe:
        return
    rounds, path = probe["sets"], probe["path"]
    _require(len(rounds) == probe["rounds"] and len(path) == probe["steps"],
             "Probe trace length does not match counters")
    hit = bool(rounds and rounds[-1]["different"])
    _require(hit == probe["found"] and not any(step["different"] for step in rounds[:-1]),
             "Probe hit does not match trace")
    _require(not path or hit, "Cannot localize a missed probe")
    size = rounds[-1]["size"] if hit else 0
    for step in path:
        _require(step["keep"] in ("left", "right") and min(step["left"], step["right"]) > 0
                 and step["left"] + step["right"] == size, "Inconsistent probe split")
        size = step[step["keep"]]
    _require(not hit or size == 1, "Probe did not isolate a single work")
    _require(ex.get("witness_source") != "probe" or hit, "Probe miss cannot supply a witness")
    if "calls" in probe:
        _require(probe["calls"] == 1 + len(rounds) + len(path) + probe.get("replays", 0),
                 "Probe call count disagrees with trace")


def add_supplement(data: dict[str, Any], supplement: dict[str, Any]) -> dict[str, Any]:
    """Attach cases for display, keeping all primary counts unchanged."""
    _require(supplement["schema"] == "sharecheck.supplement.v1", "Unknown supplement schema")
    main_snapshots = {s["id"]: s for s in data["snapshots"]}
    splits = set()
    for snap in supplement["snapshots"]:
        _require(main_snapshots.get(snap["id"]) == snap, "Supplement snapshot mismatch")
        splits.add(snap["id"])
    for row in supplement["stories"] + supplement["examples"]:
        _require(row.get("split") in splits, "Missing matching snapshot for a supplementary item")
    return {**data, "stories": data["stories"] + supplement["stories"],
            "examples": supplement["examples"] + data["examples"]}


def _indexed(items: list[dict]) -> dict[str, dict]:
    rows = {r["id"]: r for r in items}
    _require(len(rows) == len(items), "Repeated ID in generation records")
    return rows


def read_posthoc(folder: Path, data: dict[str, Any], include_model: bool = False) -> dict[str, Any]:
    """Keep the hand certificate and the separate single-work trial distinct."""
    def load(name: str) -> dict:
        report = json.loads((folder / name).read_bytes())
        _require(_digest(report) == POSTHOC_V1[name], f"{name}: differs from published v1 report")
        return report

    anchor = load("anchor.json")
    hand, stress = load("hand-deterministic.json"), load("stress-deterministic.json")
    _require(hand["snapshots"] == data["snapshots"], "Post-hoc snapshots differ from main run")
    scores = {s["split"]: s for s in data["summary"] if s["source"] == "hand"}
    checks = {row["split"]: row for row in hand["summary"]}
    _require(scores.keys() == checks.keys(), "Post-hoc evaluation requires the four hand strata")
    cases = {(row["split"], row["id"]): row for row in hand["rows"] + stress["rows"]}
    for ex in data["examples"]:
        if ex["source"] == "hand":
            row = cases[(ex["split"], ex.get("candidate_id", ex["id"]))]
            _require(all(row[k] == ex[k] for k in ("status", "sql_sha256", "policy")),
                     "Hand example differs from independently archived result")
    records = {}
    for part in anchor["parts"]:
        split = part["snapshot"]["id"]
        check, primary = checks[split], scores[split]
        _require(all(primary[k] == check[k] for k in ("n", "pass", "fail", "unsupported")),
                 "Archived and primary hand counts disagree")
        main = next(s for s in part["suites"] if s["source"] == "hand")
        trace = next((row for row in main["rows"] if row["id"] == "no_empty"
                      and row["current_agreement"] and row["first_difference"]), None)
        records[split] = {
            "masks": part["masks"], "plan": part["plan_checks"], "trace": trace,
            "blocks": check["by_method"]["blocks"]["max_screens"],
            "all_found": check["fail"] - check["by_method"]["all"]["miss_witness"],
            "fail": check["fail"],
        }
    swap = next(row for row in stress["rows"] if row["id"] == "swap_same_count")
    result = {"parts": records, "swap_missed": swap["by_method"]["all"]["status"] == "inconclusive"}
    if include_model:
        scores, single = load("qwen-scores.json"), load("qwen-individual.json")
        _require(scores["snapshots"] == data["snapshots"], "Archived model snapshots differ")
        index = {(e["split"], e["id"]): e for e in scores["rows"]}
        for ex in data["examples"]:
            if ex["source"] != "external":
                continue
            row = index[(ex["split"], ex["id"])]
            _require(all(row[k] == ex[k] for k in ("policy", "status", "sql_sha256", "checks", "witness")),
                     f"{ex['id']}: different archived model outcome")
        example = next(e for e in single["first_examples"]
                       if e["id"] == "q3_english_author" and e["work_id"] == "W4283583122")
        whole = index[(example["split"], example["id"])]
        _require(example["checks"]["combined"] and not example["checks"]["exact"]
                 and not whole["checks"]["current"], "Unexpected single-work contrast")
        result["individual"] = {**example, "whole_different_works": whole["different_works"]}
    return result


def read_model_run(folder: Path, data: dict[str, Any]) -> dict[str, Any]:
    """Bind frozen questions and raw answers to the exact submitted SQL by ID."""
    evidence = folder / "evidence"
    plan_bytes = (folder / "freeze.json").read_bytes()
    receipt = json.loads((evidence / "receipt.json").read_bytes())
    _require(hashlib.sha256(plan_bytes).hexdigest() == receipt["plan_sha256"],
             "Frozen prompt plan does not match receipt")
    plan = json.loads(plan_bytes)
    _require(plan["protocol"] == "sharecheck-mlx-v1", "Unknown model generation protocol")
    jobs = _indexed(plan["requests"])

    def rows(name: str) -> dict[str, dict]:
        content = (evidence / name).read_bytes()
        _require(hashlib.sha256(content).hexdigest() == receipt["files"][name],
                 f"{name} does not match receipt")
        result = _indexed([json.loads(line) for line in content.splitlines() if line.strip()])
        _require(result.keys() == jobs.keys(), f"Missing or extra generation in {name}")
        return result

    answers, candidates = rows("raw.jsonl"), rows("candidates.jsonl")
    shown = [e for e in data["examples"] if e["source"] == "external"]
    _require({e["id"] for e in shown} == jobs.keys(), "Frozen jobs differ from audited examples")
    for summary in data["summary"]:
        if summary["source"] == "external":
            _require(summary["n"] == len(jobs), "Unexpected candidate denominator")
            shown_here = [e for e in shown if e["split"] == summary["split"]]
            if shown_here:
                counts = Counter(ex["status"] for ex in shown_here)
                _require(_indexed(shown_here).keys() == jobs.keys()
                         and all(counts[k] == summary[k] for k in ("pass", "fail", "unsupported")),
                         "Candidate statuses do not match reported counts")
    for ex in shown:
        candidate = candidates[ex["id"]]
        _require(candidate["policy"] == ex["policy"] and candidate["sql"] == ex["sql"],
                 f"{ex['id']}: candidate differs from evaluated SQL")

    records = {}
    for uid, job in jobs.items():
        response, candidate = answers[uid], candidates[uid]
        _require(_digest(job) == response["request_sha256"],
                 f"{uid}: response does not match frozen request")
        _require(candidate["policy"] == job["policy"] and candidate["style"] == job["style"],
                 f"{uid}: policy or prompt type mismatch")
        _require([m["role"] for m in job["messages"]] == ["system", "user"],
                 f"{uid}: expected one system prompt and one user request")
        _require(response["finish"] in ("stop", "length") and isinstance(response["raw"], str),
                 f"{uid}: unexpected completion format")
        for key in ("input_tokens", "output_tokens"):
            _ordinal(response[key], key)
        records[uid] = {
            "style": job["style"], "policy": job["policy"],
            "system": job["messages"][0]["content"], "user": job["messages"][1]["content"],
            "raw": response["raw"], "finish": response["finish"], "extract": candidate["extract"],
            "input_tokens": response["input_tokens"], "output_tokens": response["output_tokens"],
            "request_sha256": response["request_sha256"],
        }
    return {"records": records, "decode": plan["decode"], "protocol": plan["protocol"],
            "plan_sha256": receipt["plan_sha256"], "raw_sha256": receipt["files"]["raw.jsonl"],
            "candidates_sha256": receipt["files"]["candidates.jsonl"]}


def validate(data: dict[str, Any]) -> None:
    """Fail closed on missing data or inconsistent accounting in the display file."""
    _require(isinstance(data, dict) and data.get("schema") == "sharecheck.showcase.v1",
             "Expected sharecheck.showcase.v1")
    for key in ("stories", "policies", "summary", "snapshots", "examples"):
        _require(isinstance(data.get(key), list) and bool(data[key]), f"Missing {key}")
    _require(len(data["policies"]) == 4 and {p["id"] for p in data["policies"]} == POLICIES,
             "Expected exactly the four ShareCheck policies")
    _ordinal(data["budget"], "budget")
    splits = {s["id"] for s in data["snapshots"]}
    _require(len(splits) == len(data["snapshots"]), "Duplicate snapshot IDs")
    for s in data["snapshots"]:
        for key in ("n_works", "n_byline", "n_missing", "n_multi", "n_zero"):
            _ordinal(s[key], key)
    stories = {s["work_id"]: s for s in data["stories"]}
    _require(len(stories) == len(data["stories"]), "Duplicate story IDs")
    for s in data["stories"]:
        _check_story(s)
    if data.get("clarification"):
        _check_clarification(data["clarification"], stories)
    summaries: set[tuple[str, str]] = set()
    for s in data["summary"]:
        pair = (s["split"], s["source"])
        _require(pair[0] in splits and pair[1] in ("hand", "external") and pair not in summaries,
                 "Unknown or duplicate summary stratum")
        summaries.add(pair)
        for key in ("n", "pass", "fail", "unsupported"):
            _ordinal(s[key], key)
        _require(s["pass"] + s["fail"] + s["unsupported"] == s["n"],
                 "Statuses do not add up to n")
        for key in ("miss_total", "miss_current", "miss_per_work", "miss_support", "miss_probe"):
            _require(_ordinal(s[key], key) <= s["fail"], f"{key} exceeds fail")
        for key in ("miss_point", "miss_point_at_cap", "miss_combined"):
            if key in s:
                _require(_ordinal(s[key], key) <= s["fail"], f"{key} exceeds fail")
        for key in ("probe_calls", "point_calls"):
            if key in s:
                _ordinal(s[key], key)
    seen = set()
    for ex in data["examples"]:
        key = (ex["source"], ex["split"], ex["id"])
        _require(key not in seen, "Duplicate example ID in the same stratum")
        seen.add(key)
        _require(ex.get("policy") in POLICIES, "Unknown policy")
        _require((ex["split"], ex["source"]) in summaries, "Missing summary for example")
        _require(ex["status"] in ("pass", "fail", "unsupported"), "Unknown example status")
        _require(isinstance(ex["sql"], str), "Missing SQL text")
        if "sql_sha256" in ex:
            _require(hashlib.sha256(ex["sql"].encode()).hexdigest() == ex["sql_sha256"],
                     f"{ex['id']}: SQL hash does not match")
        if ex["status"] != "unsupported":
            _require(all(type(ex["checks"][c]) is bool for c in CHECKS), "Expected Boolean checks")
            _require(ex["checks"]["exact"] == (ex["status"] == "pass"), "Conflicting audit result")
            _check_probe(ex)
        witness = ex.get("witness")
        if witness:
            _require(ex["status"] == "fail" and bool(witness["groups"]), "Unexpected witness")
            _ordinal(witness["citations"], "witness.citations")
            story = stories.get(witness["work_id"])
            if story:
                _require(story["citations"] == witness["citations"], "Stale witness citation count")
            for row in witness["groups"]:
                values = {k: _fraction(row[k]) for k in WEIGHT_KEYS}
                for name in ("actual", "expected"):
                    _require(type(row.get(f"{name}_present", True)) is bool,
                             "Group presence must be Boolean")
                    _require(values[f"{name}_after"] - values[f"{name}_before"] == values[f"{name}_delta"],
                             "Witness before/after numbers disagree with delta")
                if story:
                    shares = story["weights"][ex["policy"]]
                    expected = _fraction(shares.get(row["institution_id"], "0"))
                    _require(values["expected_delta"] == expected,
                             "Witness target increment disagrees with story")


def render(data: dict[str, Any], external_label: str = "外部候选",
           model_run: dict[str, Any] | None = None, posthoc: dict[str, Any] | None = None) -> str:
    validate(data)
    template = TEMPLATE.read_text(encoding="utf-8")
    _require(template.count(MARKER) == 1, "Malformed template")
    refs = data.get("reference_sql", {})
    diffs = [
        "\n".join(unified_diff(
            ex["sql"].splitlines(), refs[ex["policy"]].splitlines(),
            fromfile="候选 SQL", tofile="同口径参考 SQL", n=1, lineterm="",
        )) if refs.get(ex["policy"]) else None
        for ex in data["examples"]
    ]
    payload = json.dumps(
        {"audit": data, "externalLabel": external_label, "diffs": diffs, "run": model_run,
         "posthoc": posthoc},
        allow_nan=False, ensure_ascii=False, separators=(",", ":"),
    )
    # An application/json <script> element is still an HTML raw-text element.
    # Escape every less-than sign, including those inside candidate SQL strings.
    payload = (payload.replace("&", "\\u0026").replace("<", "\\u003c")
               .replace(">", "\\u003e").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029"))
    return template.replace(MARKER, payload)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="JSON from python -m sharecheck export")
    parser.add_argument("--out", type=Path, default=Path("reports/showcase.html"))
    parser.add_argument("--supplement", type=Path, help="Optional replay cases from matching snapshots")
    parser.add_argument("--model-run", type=Path,
                        help="Model directory containing freeze.json and evidence/")
    parser.add_argument("--posthoc", type=Path, help="Directory of published v1 hand comparisons")
    parser.add_argument("--external-label", default="外部候选",
                        help="Identify external records only when the source is verified")
    args = parser.parse_args()
    protected = [args.input.resolve(), TEMPLATE.resolve(), Path(__file__).resolve()]
    if args.supplement:
        protected.append(args.supplement.resolve())
    if args.model_run:
        protected.extend((args.model_run / name).resolve() for name in (
            "freeze.json", "evidence/receipt.json", "evidence/raw.jsonl", "evidence/candidates.jsonl"))
    if args.posthoc:
        protected.extend((args.posthoc / name).resolve() for name in POSTHOC_V1)
    if args.out.resolve() in protected:
        parser.error("Choose an output separate from the JSON and the template")
    try:
        data = json.loads(args.input.read_text(encoding="utf-8"))
        if args.supplement:
            data = add_supplement(data, json.loads(args.supplement.read_text(encoding="utf-8")))
        model_run = read_model_run(args.model_run, data) if args.model_run else None
        posthoc = read_posthoc(args.posthoc, data, model_run is not None) if args.posthoc else None
        page = render(data, args.external_label, model_run, posthoc)
    except (KeyError, ValueError, TypeError, OSError) as exc:
        parser.error(f"Invalid showcase export: {exc}")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(page, encoding="utf-8")
    print(f"{args.out} · {len(page.encode('utf-8')):,} bytes")


if __name__ == "__main__":
    main()
