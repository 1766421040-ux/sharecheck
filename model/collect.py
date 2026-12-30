"""Freeze, collect and independently re-export unedited MLX SQL generations."""
import argparse
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
import platform
import re
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from prompts import DECODE, requests

LOCK = ROOT / "freeze.json"
SOURCE = ("prompts.py", "collect.py", "worker.py", "protocol.md", "test_collect.py")
PACKAGES = ("mlx", "mlx-lm", "transformers", "tokenizers", "jinja2")
BASENAMES = ("config.json", "chat_template.jinja", "tokenizer.json", "tokenizer_config.json",
             "generation_config.json", "model.safetensors.index.json")


def insist(test, why):
    if not test:
        raise ValueError(why)


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def canonical(row):
    return json.dumps(row, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def signature(data):
    return sha256(canonical(data).encode("utf-8")).hexdigest()


def digest(path):
    h = sha256()
    with path.open("rb") as data:
        for chunk in iter(lambda: data.read(2**20), b""):
            h.update(chunk)
    return h.hexdigest()


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, row):
    with path.open("x", encoding="utf-8", newline="\n") as f:
        print(json.dumps(row, ensure_ascii=False, indent=2, allow_nan=False), file=f)


def export(path, rows):
    with path.open("x", encoding="utf-8", newline="\n") as f:
        for row in rows:
            print(canonical(row), file=f)


def artifacts(directory):
    directory = directory.resolve(strict=True)
    config = read(directory / "config.json")
    insist(config["model_type"] == "qwen3" and config["num_hidden_layers"] == 40
           and config["hidden_size"] == 5120
           and config["quantization"] == {"group_size": 64, "bits": 4, "mode": "affine"},
           "Expected Qwen3-14B with grouped affine 4-bit weights.")
    paths = [directory / name for name in BASENAMES]
    paths += sorted(directory.glob("*.safetensors"))
    insist(len(paths) > len(BASENAMES), "Missing weights")
    return {path.name: digest(path) for path in paths}


def package_versions():
    return {name: version(name) for name in PACKAGES}


def specification():
    return {"protocol": "sharecheck-mlx-v1", "requests": requests(), "decode": DECODE,
            "source": {name: digest(ROOT / name) for name in SOURCE}}


def freeze(model, target):
    insist(not target.exists(), "Will not overwrite a frozen plan")
    info = specification()
    info["packages"] = package_versions()
    info["weights_and_tokenizer"] = artifacts(model)
    info["frozen_utc"] = stamp()
    write(target, info)
    print("Plan", digest(target), len(info["requests"]), "requests")


def check_plan(path):
    plan = read(path)
    expected = specification()
    insist(all(plan[k] == v for k, v in expected.items()), "Code, plan or prompt changed")
    return plan


def extract(raw, finish):
    """Classify the response envelope, leaving syntax and semantics to ShareCheck."""
    if finish != "stop":
        return "", "cutoff"
    text = raw.strip()
    if not text:
        return "", "empty"
    kind = "plain"
    if "```" in text:
        fence = re.fullmatch(r"```(?:sqlite|sql)?[ \t]*\r?\n(.*?)\r?\n```", text, re.I | re.S)
        if not fence or "```" in fence[1]:
            return "", "envelope"
        text = fence[1].strip()
        kind = "fence"
    text = text.removesuffix(";").rstrip()
    if not re.match(r"(?:select|with)\b", text, re.I):
        return "", "prefix"
    if ";" in text:
        return "", "semicolon"
    return text, kind


def child_environment(home):
    return {"HOME": home, "TMPDIR": home, "PATH": "/usr/bin:/bin",
            "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1",
            "HF_DATASETS_OFFLINE": "1", "HF_HUB_DISABLE_TELEMETRY": "1",
            "HF_HOME": home, "LANG": "en_US.UTF-8", "PYTHONUTF8": "1",
            "TOKENIZERS_PARALLELISM": "false"}


def receive(tube):
    line = tube.readline()
    insist(line, "Worker terminated before sending a complete result")
    return json.loads(line)


def expected_prompt(job):
    prefix = "".join(f"<|im_start|>{m['role']}\n{m['content']}<|im_end|>\n" for m in job["messages"])
    return prefix + "<|im_start|>assistant\n<think>\n\n</think>\n\n"


def validate(plan, rows):
    jobs = plan["requests"]
    insist(len(rows) == len(jobs) and len({j["id"] for j in jobs}) == len(jobs), "Incomplete run")
    candidates = []
    for job, r in zip(jobs, rows):
        insist(r["id"] == job["id"] and r["request_sha256"] == signature(job), "Request mismatch")
        insist(r["finish"] in ("length", "stop") and isinstance(r["raw"], str), "Invalid completion")
        insist(all(type(r[k]) is int and r[k] > 0
                   for k in ("input_tokens", "output_tokens", "inference_ms")), "Bad counters")
        insist(r["output_tokens"] <= plan["decode"]["max_tokens"], "Output over budget")
        insist(r["finish"] == "stop" or r["output_tokens"] == plan["decode"]["max_tokens"],
               "Unexplained truncation")
        insist(r["prompt"] == expected_prompt(job), "Rendered prompt mismatch")
        sql, how = extract(r["raw"], r["finish"])
        candidates.append({"id": r["id"], "policy": job["policy"], "style": job["style"],
                           "sql": sql, "extract": how, "source": "Qwen3-14B-MLX-4bit"})
    return candidates


def summary(rows, candidates):
    return {
        "requests": len(rows),
        "nonempty_candidates": sum(bool(r["sql"]) for r in candidates),
        "envelopes": dict(Counter(r["extract"] for r in candidates)),
        "finish_reasons": dict(Counter(r["finish"] for r in rows)),
        **{k: sum(r[k] for r in rows) for k in ("input_tokens", "output_tokens", "inference_ms")},
    }


def generate(plan_path, model, out):
    plan = check_plan(plan_path)
    lock = digest(plan_path)
    insist(not out.exists(), "Output directory exists. Use a new path.")
    insist(plan["packages"] == package_versions(), "Versions differ from the frozen run")
    insist(plan["weights_and_tokenizer"] == artifacts(model), "Model files changed")
    out.mkdir(parents=True)
    meta = {"started_utc": stamp(), "python": platform.python_version(),
            "os": platform.system(), "machine": platform.machine(), "plan_sha256": lock}
    started = time.monotonic()
    rows = []
    with tempfile.TemporaryDirectory(prefix="sharecheck-mlx-") as home:
        cmd = [sys.executable, "-I", "-B", "-u", str(ROOT / "worker.py"), str(model.resolve(strict=True))]
        with (out / "raw.jsonl").open("x", encoding="utf-8", newline="\n") as raw, subprocess.Popen(
                cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                cwd=home, encoding="utf-8", env=child_environment(home)) as proc:
            try:
                meta.update(receive(proc.stdout))
                print("Model ready", meta["load_ms"], "ms", flush=True)
                for i, job in enumerate(plan["requests"], start=1):
                    payload = {"messages": job["messages"], "decode": plan["decode"]}
                    print(canonical(payload), file=proc.stdin, flush=True)
                    item = receive(proc.stdout)
                    item.update({"id": job["id"], "request_sha256": signature(job)})
                    rows.append(item)
                    print(canonical(item), file=raw, flush=True)
                    print(i, "/", len(plan["requests"]), item["id"], item["finish"],
                          item["output_tokens"], item["inference_ms"], flush=True)
            finally:
                proc.stdin.close()
            insist(proc.wait(timeout=90) == 0, "Worker did not finish cleanly")
    meta.update({"finished_utc": stamp(), "wall_ms": round(1000 * (time.monotonic() - started))})
    insist(digest(plan_path) == lock and check_plan(plan_path) == plan, "Collection plan changed")
    insist(plan["weights_and_tokenizer"] == artifacts(model), "Weights changed during run")
    candidates = validate(plan, rows)
    export(out / "candidates.jsonl", candidates)
    meta["summary"] = summary(rows, candidates)
    meta["files"] = {k: digest(out / k) for k in ("raw.jsonl", "candidates.jsonl")}
    write(out / "receipt.json", meta)
    print(canonical(meta["summary"]))


def verify(plan_path, out, rebuild=None):
    plan = check_plan(plan_path)
    metadata = read(out / "receipt.json")
    insist(metadata["plan_sha256"] == digest(plan_path), "Receipt and plan differ")
    raw = (out / "raw.jsonl").read_text(encoding="utf-8")
    insist(metadata["files"]["raw.jsonl"] == digest(out / "raw.jsonl"), "Raw records changed")
    rows = [json.loads(s) for s in raw.rstrip("\n").split("\n")]
    candidates = validate(plan, rows)
    expected = "".join(canonical(c) + "\n" for c in candidates).encode("utf-8")
    insist(metadata["files"]["candidates.jsonl"] == sha256(expected).hexdigest(),
           "Candidate digest mismatch")
    if rebuild:
        export(rebuild, candidates)
    else:
        insist((out / "candidates.jsonl").read_bytes() == expected, "Export differs from raw output")
    insist(metadata["summary"] == summary(rows, candidates), "Counters changed")
    print(canonical(metadata["summary"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["freeze", "generate", "verify"])
    parser.add_argument("--plan", type=Path, default=LOCK)
    parser.add_argument("--model", type=Path)
    parser.add_argument("--out", type=Path, default=ROOT / "evidence")
    parser.add_argument("--rebuild", type=Path, help="Re-derive the candidates from raw.jsonl into a new file")
    a = parser.parse_args()
    if a.action in ("freeze", "generate") and a.model is None:
        parser.error("The freeze and generate actions require --model.")
    if a.action == "freeze":
        freeze(a.model, a.plan)
    elif a.action == "generate":
        generate(a.plan, a.model, a.out)
    else:
        verify(a.plan, a.out, a.rebuild)
