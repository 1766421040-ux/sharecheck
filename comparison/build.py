"""Independently bind the archived ShareCheck rewrite trial. No model or SQL calls."""
from __future__ import annotations

import argparse
from collections import Counter
from difflib import SequenceMatcher
from fractions import Fraction
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
TEMPLATE = ROOT / "template.html"
MARK = "@@SHARECHECK_REPLAY@@"
SPLITS = ("dev", "holdout-cs", "holdout-econ", "holdout-eng")
STATUS = ("pass", "fail", "unsupported")
# These are the published v1 ledgers, not interchangeable inputs. The receipt
# pins the plan and the completions. The three independent scores are pinned here.
PINS = {
    "repair/evidence/receipt.json": "d864ce28973cdcde17cc1e082649cd695d872d6c334071fc5dc3336882060e40",
    "experiments/qwen-scores.json": "649dafd08630ffd912be408ca3a1fa35921d80cdd9af2df1cee2bb2f28cf0f1b",
    "repair/evidence/scores-a.json": "77c7737c212b68ee059b3a997cd5b5d212bb8f5d50658ecaeb183dec4f7dba9d",
    "repair/evidence/scores-b.json": "b0c1e2f9b8715be61509bc0d25559f56c5fb192944e4831bb7bb0eccc58e19de",
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def digest(s):
    return sha256(s if isinstance(s, bytes) else s.encode("utf-8")).hexdigest()


def read(path, wanted):
    raw = path.read_bytes()
    require(digest(raw) == wanted, f"{path.name}: unexpected SHA-256")
    return raw


def index(rows, size):
    items = {row["id"]: row for row in rows}
    require(len(items) == len(rows) == size, "Missing or duplicate identifier")
    return items


def read_plan(folder, receipt):
    plan = json.loads(read(folder / "freeze.json", receipt["plan_sha256"]))
    files = {}
    for file, hash_value in receipt["files"].items():
        require(file in {"raw.jsonl", "candidates.jsonl", "candidates-a.jsonl", "candidates-b.jsonl"},
                "Unexpected generation ledger")
        raw = read(folder / "evidence" / file, hash_value)
        files[file] = [json.loads(line) for line in raw.splitlines()]
    jobs = plan["requests"]
    answers = files["raw.jsonl"]
    require(len(jobs) == len(answers), "Mismatched completion count")
    for job, row in zip(jobs, answers):
        require(job["id"] == row["id"] and row["request_sha256"] == digest(canonical(job)),
                "Response not paired with its frozen request")
        require(row["finish"] == "stop", "Unexpected stop condition for this trial")
        require(all(type(row[key]) is int and row[key] >= 0
                    for key in ("input_tokens", "output_tokens", "inference_ms")), "Invalid usage")
    return plan, files


def align_scores(report, candidates, snapshots, source):
    """Validate every supplied judgment before projecting the compact viewer fields."""
    require(report["schema"] == "sharecheck.bench.v1" and report["source"] == "external",
            "Unexpected score format")
    require(report["snapshots"] == snapshots, "Snapshot version mismatch")
    require(tuple(s["id"] for s in snapshots) == SPLITS, "Unexpected split order")
    records = report["rows"]
    lookup = {(row["id"], row["split"]): row for row in records}
    require(len(lookup) == len(records) and set(lookup) == {(uid, s) for uid in candidates for s in SPLITS},
            "Missing, repeated or unexpected candidate/snapshot pair")
    for (uid, _), row in lookup.items():
        cand = candidates[uid]
        require(row["sql_sha256"] == digest(cand["sql"]) and row["policy"] == cand["policy"],
                f"{source} {uid}: wrong candidate or SQL")
        status = row["status"]
        require(status in STATUS, "Unknown status")
        if status == "unsupported":
            require(row["checks"] is None and row["witness"] is None and row["error"],
                    "Unscored query has a conflicting judgment")
        else:
            require(row["checks"]["exact"] is (status == "pass"), "Status and exact comparison disagree")
            require((row["different_works"] > 0) == (status == "fail"), "Inconsistent error count")
            require(bool(row["witness"]) == (status == "fail"), "Missing or unexpected witness")
        if row["witness"]:
            for g in row["witness"]["groups"]:
                for p in ("actual", "expected"):
                    before, after, change = (Fraction(g[p + "_" + k]) for k in ("before", "after", "delta"))
                    require(after - before == change, "Contradictory witness increments")
    require([r["split"] for r in report["summary"]] == list(SPLITS), "Missing split summaries")
    for summary in report["summary"]:
        states = Counter(lookup[uid, summary["split"]]["status"] for uid in candidates)
        require(summary["n"] == len(candidates) and all(states[x] == summary[x] for x in STATUS),
                "Score summary differs from its rows")
    return lookup


def project_score(row):
    pick = ("status", "error", "error_code", "different_works", "checks", "witness", "witness_source")
    return {k: row[k] for k in pick}


def check_feedback(extra, original):
    detail = json.loads(extra)
    require(canonical(detail) == extra and original["split"] == "dev", "Unexpected feedback format")
    if original["status"] == "unsupported":
        require(detail == {k: original[k] for k in ("error", "error_code")}, "Not the original engine error")
    else:
        witness = original["witness"]
        groups = [{k: g[k] for k in ("actual_delta", "expected_delta", "institution_id")}
                  for g in witness["groups"]]
        require(set(detail) == {"work_id", "byline", "groups"} and detail["groups"] == groups
                and detail["work_id"] == witness["work_id"], "Feedback differs from dev witness")
    return detail


def changed_lines(old, new):
    left, right = old.splitlines(), new.splitlines()
    flags = [[], []]
    for op, i, j, a, b in SequenceMatcher(None, left, right, autojunk=False).get_opcodes():
        if op != "equal":
            flags[0].extend(range(i, j))
            flags[1].extend(range(a, b))
    return flags


def bind(project, repair):
    model = project / "model"
    receipt = json.loads(read(repair / "evidence/receipt.json", PINS["repair/evidence/receipt.json"]))
    plan, files = read_plan(repair, receipt)
    original_receipt = json.loads(read(model / "evidence/receipt.json", plan["primary_receipt_sha256"]))
    first, originals = read_plan(model, original_receipt)
    require(plan["protocol"] == "sharecheck-rewrite-v1" and first["protocol"] == "sharecheck-mlx-v1"
            and original_receipt["plan_sha256"] == plan["primary_freeze_sha256"]
            and first["decode"] == plan["decode"], "Original run or decoding mismatch")
    drafts = index(first["requests"], 16)
    rewrites = index(plan["requests"], 30)
    raw = {"base": index(originals["raw.jsonl"], 16), "repair": index(files["raw.jsonl"], 30)}
    candidates = {"base": index(originals["candidates.jsonl"], 16)}
    reports = {"base": json.loads(read(project / "experiments/qwen-scores.json", PINS["experiments/qwen-scores.json"]))}
    for arm in ("a", "b"):
        candidates[arm] = index(files[f"candidates-{arm}.jsonl"], 16)
        reports[arm] = json.loads(read(repair / f"evidence/scores-{arm}.json", PINS[f"repair/evidence/scores-{arm}.json"]))
    snaps = reports["base"]["snapshots"]
    dev = [r for r in reports["base"]["rows"] if r["split"] == "dev"]
    require(digest(canonical(dev)) == plan["dev_scores_sha256"] and snaps[0]["sha256"] == plan["dev_sha256"],
            "Different development set")
    scores = {}
    for version, report in reports.items():
        require(list(candidates[version]) == list(drafts), "Version did not retain the same candidate order")
        scores[version] = align_scores(report, candidates[version], snaps, version)
    kept = [key for key in drafts if scores["base"][key, "dev"]["status"] == "pass"]
    require(kept == plan["keep"] and len(kept) == 1, "Incorrect retained arm")
    paired = [uid for uid in drafts if uid not in kept]
    expected_order = [f"{arm}__{uid}" for i, uid in enumerate(paired) for arm in ("ab" if i % 2 == 0 else "ba")]
    require(expected_order == list(rewrites), "Paired generation order changed")
    self_check = plan["requests"][0]["messages"][-1]["content"]
    cases, systems = [], []
    for uid, task in drafts.items():
        retained = uid in kept
        base_answer = raw["base"][uid]["raw"]
        history = [*task["messages"], {"role": "assistant", "content": base_answer}]
        item = {"id": uid, "policy": task["policy"], "style": task["style"], "retained": retained,
                "user": task["messages"][1]["content"], "extra": None, "versions": {}}
        system = task["messages"][0]["content"]
        if system not in systems:
            systems.append(system)
        item["system"] = systems.index(system)
        baseline = candidates["base"][uid]["sql"]
        for version in ("base", "a", "b"):
            candidate = candidates[version][uid]
            sql = candidate["sql"]
            require(all(task[k] == candidate[k] for k in ("policy", "style")), "Different task")
            is_rewrite = version != "base" and not retained
            request_id = f"{version}__{uid}" if is_rewrite else uid
            answer = raw["repair" if is_rewrite else "base"][request_id]
            plain = answer["raw"].strip().removesuffix(";").strip()
            require(candidate["extract"] == "plain" and plain == sql, "Candidate differs from plain model output")
            if version != "base":
                require(candidate["request_id"] == request_id and candidate["arm"] == version and
                        candidate["revision"] == ("retained" if retained else "rewritten"), "Wrong arm metadata")
            if is_rewrite:
                frozen = rewrites[request_id]
                require(frozen["parent"] == uid and frozen["arm"] == version and frozen["messages"][:-1] == history,
                        "The two arms did not use the same history")
                last = frozen["messages"][-1]
                require(last["role"] == "user", "Unexpected follow-up role")
                if version == "a":
                    require(last["content"] == self_check, "Self-check differs")
                else:
                    prefix = self_check + "\n\n"
                    require(last["content"].startswith(prefix), "B did not receive the identical self-check")
                    item["extra"] = last["content"][len(prefix):]
                    check_feedback(item["extra"], scores["base"][uid, "dev"])
            elif retained:
                require(sql == baseline, "Retained answer changed")
            usage = None if retained and version != "base" else {
                k: answer[k] for k in ("input_tokens", "output_tokens", "inference_ms", "finish")}
            item["versions"][version] = {
                "sql": sql, "raw": answer["raw"], "request_id": request_id, "usage": usage,
                "diff": changed_lines(baseline, sql), "sha256": digest(sql),
                "scores": {split: project_score(scores[version][uid, split]) for split in SPLITS}}
        cases.append(item)
    for arm in ("a", "b"):
        totals = receipt["arms"][arm]
        usages = [c["versions"][arm]["usage"] for c in cases if not c["retained"]]
        require(len(usages) == totals["requests"] == 15, "Wrong rewrite denominator")
        for key in ("input_tokens", "output_tokens", "inference_ms"):
            require(sum(row[key] for row in usages) == totals[key], f"Different {arm} {key}")
    return {"cases": cases, "snapshots": snaps, "systems": systems,
            "check": self_check, "decode": plan["decode"], "arms": receipt["arms"],
            "wall_ms": receipt["wall_ms"], "load_ms": receipt["load_ms"],
            "first_ms": files["raw.jsonl"][0]["inference_ms"], "digests": PINS}


def render(data):
    html = TEMPLATE.read_text(encoding="utf-8")
    require(html.count(MARK) == 1, "Unexpected template marker")
    # A literal </script> in a model reply must remain JSON text.
    embedded = canonical(data)
    for char in "<>&\u2028\u2029":
        embedded = embedded.replace(char, "\\u%04x" % ord(char))
    return html.replace(MARK, embedded)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, default=ROOT.parent)
    parser.add_argument("--repair", type=Path, help="Default: PROJECT/repair")
    parser.add_argument("--check", action="store_true", help="Verify the shipped HTML byte for byte")
    args = parser.parse_args()
    try:
        payload = bind(args.project, args.repair or args.project / "repair")
        page = render(payload).encode("utf-8")
        out = ROOT / "replay.html"
        if args.check:
            require(out.read_bytes() == page, "replay.html does not match the source ledgers")
        else:
            out.write_bytes(page)
        verb = "Verified" if args.check else "Built"
        print(f"{verb} replay.html. 15 pairs, 1 retained, 30 rewrites, 48 candidates, "
              f"192 score rows. SHA-256 {digest(page)}")
    except (KeyError, OSError, TypeError, ValueError, IndexError) as exc:
        print(f"Replay check failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
