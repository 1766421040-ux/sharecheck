"""One follow-up per proposed answer and arm. Never execute generated SQL."""
import argparse
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parent
LOCK = ROOT / "freeze.json"
SOURCES = ("pair.py", "protocol.md", "test_pair.py")
SELF_CHECK = (
    "上一份答案未通过。请按原要求自行复核后重写。只返回一条完整的只读 SQLite 查询，不要解释。\n"
    "The previous answer did not pass. Recheck it against the original requirements and rewrite it. "
    "Return only one complete read-only SQLite query without explanation."
)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def load_collector(source):
    """Read the frozen first-round collector, never the engine or its query examples."""
    path = (source / "collect.py").resolve(strict=True)
    spec = importlib.util.spec_from_file_location("sharecheck_original_collector", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def file_rows(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").strip().split("\n")]


def text_hash(text):
    return sha256(text.encode("utf-8")).hexdigest()


def feedback(row, bylines):
    require(row["split"] == "dev", "Only dev may supply feedback")
    if row["status"] == "pass":
        return None
    if row["status"] == "unsupported":
        require(all(isinstance(row[k], str) and row[k] for k in ("error_code", "error")), "Missing first error")
        return {k: row[k] for k in ("error_code", "error")}
    require(row["status"] == "fail", "Unrecognized status")
    witness = row["witness"]
    work = witness["work_id"]
    require(work in bylines and witness["groups"], "The witness must be in dev")
    return {
        "work_id": work,
        "byline": bylines[work],
        "groups": [{k: group[k] for k in ("institution_id", "expected_delta", "actual_delta")}
                   for group in witness["groups"]],
    }


def build(c, original, raw, candidates, scores, dataset):
    """Only receive isolated dev rows. The request and answer are identical across arms."""
    require(dataset["id"] == "dev", "Non-development snapshot")
    bylines = {w["work_id"]: w["byline"] for w in dataset["works"]}
    require(len(bylines) == len(dataset["works"]), "Repeated dev work")
    index = {row["id"]: row for row in scores}
    jobs = original["requests"]
    require(len(scores) == len(index) == len(jobs) == len(raw) == len(candidates), "Original rows missing")
    require(set(index) == {job["id"] for job in jobs}, "Candidate and dev mismatch")
    requests, keep = [], []
    for job, answer, output in zip(jobs, raw, candidates):
        key = job["id"]
        result = index[key]
        require(answer["id"] == key == output["id"] and result["policy"] == job["policy"] == output["policy"],
                "Original records not aligned")
        require(text_hash(output["sql"]) == result["sql_sha256"], "Dev scored a different SQL")
        detail = feedback(result, bylines)
        if detail is None:
            keep.append(key)
            continue
        pair_index = len(requests) // 2
        branches = ("a", "b") if pair_index % 2 == 0 else ("b", "a")
        history = [*job["messages"], {"role": "assistant", "content": answer["raw"]}]
        for arm in branches:
            message = SELF_CHECK
            if arm == "b":
                message += "\n\n" + c.canonical(detail)
            requests.append({
                "id": f"{arm}__{key}", "parent": key, "arm": arm, "policy": job["policy"],
                "style": job["style"], "messages": [*history, {"role": "user", "content": message}],
            })
    return {"requests": requests, "keep": keep}


def specification(c, project):
    c.verify(c.LOCK, c.ROOT / "evidence")
    original = c.check_plan(c.LOCK)
    raw = file_rows(c.ROOT / "evidence" / "raw.jsonl")
    candidates = file_rows(c.ROOT / "evidence" / "candidates.jsonl")
    dev = project / "sharecheck" / "assets" / "dev.json"
    score_file = project / "experiments" / "qwen-scores.json"
    score_sheet = c.read(score_file)
    selected = [row for row in score_sheet["rows"] if row["split"] == "dev"]
    match = [s["sha256"] for s in score_sheet["snapshots"] if s["id"] == "dev"]
    require(match == [c.digest(dev)], "Unexpected dev data")
    pairs = build(c, original, raw, candidates, selected, c.read(dev))
    require(len(pairs["requests"]) == 30 and len(pairs["keep"]) == 1, "Original run is not the planned cohort")
    return {
        "protocol": "sharecheck-rewrite-v1",
        "source": {name: c.digest(ROOT / name) for name in SOURCES},
        "primary_freeze_sha256": c.digest(c.LOCK),
        "primary_receipt_sha256": c.digest(c.ROOT / "evidence" / "receipt.json"),
        "dev_sha256": c.digest(dev),
        "dev_scores_sha256": c.signature(selected),
        "decode": original["decode"],
        **pairs,
    }


def check_plan(c, project, path):
    fixed = c.read(path)
    expected = specification(c, project)
    require({k: v for k, v in fixed.items() if k != "frozen_utc"} == expected, "Follow-up plan changed")
    return fixed


def check_tokenizer(c, plan, model):
    """CPU-only verification using the same local tokenizer settings as worker.py."""
    from transformers import AutoTokenizer
    original = c.read(c.LOCK)
    require(c.package_versions() == original["packages"], "Model environment changed")
    require(all(c.digest(model / name) == original["weights_and_tokenizer"][name] for name in c.BASENAMES),
            "Model metadata or tokenizer changed")
    tokenizer = AutoTokenizer.from_pretrained(str(model.resolve(strict=True)),
                                              local_files_only=True, trust_remote_code=False)
    counts = {"a": [], "b": []}
    for job in plan["requests"]:
        actual = tokenizer.apply_chat_template(
            job["messages"], tools=[], tokenize=False, add_generation_prompt=True,
            enable_thinking=plan["decode"]["enable_thinking"])
        require(actual == c.expected_prompt(job), "Rendered prompt mismatch for " + job["id"])
        counts[job["arm"]].append(len(tokenizer.encode(actual, add_special_tokens=False)))
    print(c.canonical({k: {"matched": len(v), "input_tokens": sum(v)} for k, v in counts.items()}))


def make_exports(c, plan, rows, baseline):
    """Derive the two 16-row ledgers without pooling generations or consulting scores."""
    extracted = c.validate(plan, rows)
    by_id = {job["id"]: output for job, output in zip(plan["requests"], extracted)}
    keep = set(plan["keep"])
    require(len(set(j["id"] for j in baseline)) == len(baseline), "Repeated original answer")
    exports, counters = {}, {}
    for arm in ("a", "b"):
        sheet = []
        for old in baseline:
            key = old["id"]
            if key in keep:
                sheet.append(dict(old, arm=arm, revision="retained", request_id=key))
                continue
            ticket = f"{arm}__{key}"
            output = by_id.pop(ticket)
            require(output["policy"] == old["policy"] and output["style"] == old["style"], "Policy changed")
            sheet.append(dict(output, id=key, arm=arm, revision="rewritten", request_id=ticket))
        exports[f"candidates-{arm}.jsonl"] = sheet
        chosen = [i for i, j in enumerate(plan["requests"]) if j["arm"] == arm]
        counters[arm] = c.summary([rows[i] for i in chosen], [extracted[i] for i in chosen])
    require(not by_id, "Unused rewrite")
    return exports, counters


def generate(c, project, lock, model, out):
    plan = check_plan(c, project, lock)
    frozen = c.digest(lock)
    original = c.read(c.LOCK)
    require(not out.exists(), "Use an empty output path")
    require(c.package_versions() == original["packages"], "Model environment changed")
    require(c.artifacts(model) == original["weights_and_tokenizer"], "Wrong weights or tokenizer")
    out.mkdir(parents=True)
    meta = {"started_utc": c.stamp(), "python": platform.python_version(), "machine": platform.machine(),
            "os": platform.system(), "plan_sha256": frozen}
    start = time.monotonic()
    rows = []
    with tempfile.TemporaryDirectory(prefix="sharecheck-followup-") as home:
        command = [sys.executable, "-I", "-B", "-u", str(c.ROOT / "worker.py"), str(model.resolve(strict=True))]
        with (out / "raw.jsonl").open("x", encoding="utf-8", newline="\n") as stream, subprocess.Popen(
                command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, cwd=home,
                encoding="utf-8", env=c.child_environment(home)) as proc:
            try:
                meta.update(c.receive(proc.stdout))
                print("Loaded", meta["load_ms"], "ms", flush=True)
                for i, job in enumerate(plan["requests"], start=1):
                    payload = {"messages": job["messages"], "decode": plan["decode"]}
                    print(c.canonical(payload), file=proc.stdin, flush=True)
                    result = c.receive(proc.stdout)
                    result.update(id=job["id"], request_sha256=c.signature(job))
                    rows.append(result)
                    print(c.canonical(result), file=stream, flush=True)
                    print(i, "/", len(plan["requests"]), job["id"], result["finish"],
                          result["output_tokens"], result["inference_ms"], flush=True)
            finally:
                proc.stdin.close()
            require(proc.wait(timeout=90) == 0, "Worker did not finish cleanly")
    meta.update(finished_utc=c.stamp(), wall_ms=round(1000 * (time.monotonic() - start)))
    require(c.digest(lock) == frozen and check_plan(c, project, lock) == plan, "Protocol changed")
    require(c.artifacts(model) == original["weights_and_tokenizer"], "Model files changed")
    baseline = file_rows(c.ROOT / "evidence" / "candidates.jsonl")
    exports, meta["arms"] = make_exports(c, plan, rows, baseline)
    for name, items in exports.items():
        c.export(out / name, items)
    meta["files"] = {name: c.digest(out / name) for name in ("raw.jsonl", *exports)}
    c.write(out / "receipt.json", meta)
    print(c.canonical(meta["arms"]))


def verify(c, project, lock, out):
    plan = check_plan(c, project, lock)
    receipt = c.read(out / "receipt.json")
    require(receipt["plan_sha256"] == c.digest(lock), "Unexpected paired receipt")
    rows = file_rows(out / "raw.jsonl")
    baseline = file_rows(c.ROOT / "evidence" / "candidates.jsonl")
    exports, counters = make_exports(c, plan, rows, baseline)
    require(receipt["arms"] == counters, "Counters changed")
    require(receipt["files"] == {name: c.digest(out / name) for name in ("raw.jsonl", *exports)}, "Files changed")
    for name, items in exports.items():
        require((out / name).read_bytes() == "".join(c.canonical(i) + "\n" for i in items).encode("utf-8"),
                "A candidate or the retained SQL changed")
    print(c.canonical(counters))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["freeze", "check", "tokenize", "generate", "verify"])
    parser.add_argument("--source", type=Path, default=ROOT.parent / "model")
    parser.add_argument("--project", type=Path, default=ROOT.parent)
    parser.add_argument("--lock", type=Path, default=LOCK)
    parser.add_argument("--model", type=Path)
    parser.add_argument("--out", type=Path, default=ROOT / "evidence")
    args = parser.parse_args()
    collector = load_collector(args.source)
    if args.action == "freeze":
        plan = specification(collector, args.project)
        collector.write(args.lock, dict(plan, frozen_utc=collector.stamp()))
        print("Plan", collector.digest(args.lock), len(plan["requests"]), "paired calls")
    elif args.action == "check":
        check_plan(collector, args.project, args.lock)
        print("Checked paired inputs and first-generation evidence.")
    elif args.action in {"tokenize", "generate"}:
        if args.model is None:
            parser.error("Model directory required")
        if args.action == "tokenize":
            check_tokenizer(collector, check_plan(collector, args.project, args.lock), args.model)
        else:
            generate(collector, args.project, args.lock, args.model, args.out)
    else:
        verify(collector, args.project, args.lock, args.out)
