"""Reproduce included evidence offline. Never write to the input directories."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
import argparse
import sqlite3
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from sharecheck.catalogue import canonical, hand, stress
from sharecheck.data import digest, load_candidates, load_splits, loads
from sharecheck.evidence import require_report
from tools.extract_work import select

EXP = ROOT / "experiments"
EXAMPLES = ROOT / "examples"


@dataclass(frozen=True)
class Suite:
    label: str
    report: str
    opts: tuple[str, ...] = ()


def check_inputs():
    frozen = loads((EXP / "freeze-v1.json").read_bytes())
    for name, expected in frozen["files"].items():
        path = ROOT / name
        if digest(path.read_bytes()) != expected:
            raise ValueError(f"v1 source digest differs: {name}")
    for line in (EXP / "protocol-v1.sha256").read_text().splitlines():
        expected, name = line.split("  ")
        if digest((ROOT / name).read_bytes()) != expected:
            raise ValueError(f"protocol digest differs: {name}")
    if load_candidates(EXAMPLES / "hand.jsonl") != hand():
        raise ValueError("hand inventory changed")
    for file, sql in (("author", canonical("author")), ("equal", canonical("equal")),
                      ("swap", stress()[0].sql),
                      ("no_empty", next(r.sql for r in hand() if r.id == "no_empty"))):
        if (EXAMPLES / (file + ".sql")).read_text().strip() != sql.strip():
            raise ValueError(f"example differs: {file}")
    if loads((EXAMPLES / "one.json").read_bytes()) != select("holdout-cs", "W4406591308"):
        raise ValueError("single-work example changed")
    splits = load_splits("all")
    snapshots = [s.summary() for s in splits]
    if snapshots != loads((EXP / "hand-scores.json").read_bytes())["snapshots"]:
        raise ValueError("snapshot digest or counts differ")
    print(f"Verified {len(frozen['files'])} frozen v1 inputs and {sum(len(s.ids) for s in splits)} works.",
          flush=True)


def execute(*args):
    subprocess.run([sys.executable, "-B", *map(str, args)], cwd=ROOT, check=True)


def verify_model(temp, sql):
    folder = ROOT / "model"
    execute("tools/explain_qwen.py", "--out-dir", temp / "review")
    for name, directory in (("qwen-diagnosis.json", EXP), ("qwen-one.json", EXAMPLES),
                            ("qwen-author.sql", EXAMPLES)):
        if (temp / "review" / name).read_bytes() != (directory / name).read_bytes():
            raise ValueError(f"model diagnosis differs: {name}")
        print("Identical:", name, flush=True)
    archived = folder / "evidence/candidates.jsonl"
    if not archived.is_file() or archived.read_bytes() != sql.read_bytes():
        raise ValueError("engine candidates differ from the archived model candidates")
    subprocess.run([sys.executable, "-I", "-B", "collect.py", "verify",
                    "--rebuild", str(temp / "qwen.jsonl")], cwd=folder, check=True)
    if (temp / "qwen.jsonl").read_bytes() != sql.read_bytes():
        raise ValueError("original responses do not reproduce candidate bytes")
    subprocess.run([sys.executable, "-I", "-B", "summarize.py",
                    str(EXP / "qwen-scores.json"), "--check", "results.md"],
                   cwd=folder, check=True)


def verify_showcase(temp, sql):
    model_args = ["--candidates", sql] if sql.exists() else []
    label = ["--model-run", ROOT / "model", "--external-label", "Qwen3-14B · 4 bit"] if model_args else []
    execute("-m", "sharecheck", "export", "--out", temp / "showcase.json", *model_args)
    execute("tools/build_showcase.py", temp / "showcase.json", "--supplement",
            temp / "supplement.json", "--posthoc", EXP, *label, "--out", temp / "showcase.html")
    if (temp / "showcase.html").read_bytes() != (ROOT / "reports/showcase.html").read_bytes():
        raise ValueError("offline page differs from regenerated output")
    print("Identical: reports/showcase.html", flush=True)


def compare(temp, *names):
    for name in names:
        if (temp / name).read_bytes() != (EXP / name).read_bytes():
            raise ValueError(f"result differs: {name}")
        print("Identical:", name, flush=True)


def replay(full=False):
    print(f"Python {sys.version.split()[0]}, SQLite {sqlite3.sqlite_version}", flush=True)
    check_inputs()
    execute("-m", "unittest", "discover", "-s", "tests", "-q")
    suites = [Suite("hand", "hand-scores.json"), Suite("stress", "stress.json", ("--stress",))]
    qwen_sql = EXAMPLES / "qwen.jsonl"
    if not qwen_sql.is_file() or not (EXP / "qwen-scores.json").is_file():
        raise ValueError("missing original model inputs or scores")
    if qwen_sql.read_bytes() != (ROOT / "model/evidence/candidates.jsonl").read_bytes():
        raise ValueError("candidate archive differs from the engine input")
    suites.append(Suite("qwen", "qwen-scores.json", ("--candidates", str(qwen_sql))))
    with TemporaryDirectory(prefix="sharecheck-") as output:
        temp = Path(output)
        execute("tools/pressure_demo.py", "--out", temp / "stress.json",
                "--artificial", temp / "cancellation.json")
        compare(temp, "stress.json", "cancellation.json")
        execute("tools/export_supplement.py", "--out", temp / "supplement.json")
        compare(temp, "supplement.json")
        execute("tools/deterministic.py", "--synthetic", "--out", temp / "deterministic-examples.json")
        compare(temp, "deterministic-examples.json")
        for suite in suites:
            report = EXP / suite.report
            if suite.label != "stress":
                inventory = hand() if suite.label == "hand" else load_candidates(qwen_sql)
                require_report(loads(report.read_bytes()), load_splits("all"), inventory,
                               source="hand" if suite.label == "hand" else "external")
                print("Rechecked complete benchmark:", suite.report, flush=True)
            if not full:
                continue
            for tool, suffix in (("check_basis", "basis"), ("sweep", "sweep"),
                                 ("deterministic", "deterministic"), ("individual", "individual")):
                if tool == "individual" and suite.label == "stress":
                    continue
                name = f"{suite.label}-{suffix}.json"
                source = [] if tool == "individual" else ["--report", report]
                execute(f"tools/{tool}.py", "--out", temp / name, *source, *suite.opts)
                compare(temp, name)
        if full:
            execute("tools/check_anchor.py", "--verify", EXP / "anchor.json")
            verify_model(temp, qwen_sql)
            verify_showcase(temp, qwen_sql)
    print("Offline replay passed.", flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--full", action="store_true",
                   help="also repeat every one-work, basis, seed and deterministic experiment")
    try:
        replay(p.parse_args().full)
        return 0
    except (ValueError, subprocess.CalledProcessError, OSError) as exc:
        print("Replay failed:", exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
