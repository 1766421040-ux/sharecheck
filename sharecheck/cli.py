"""Command line for local, reproducible allocation audits."""
from __future__ import annotations

import argparse
from pathlib import Path
import sqlite3
import sys

from .catalogue import hand, stress
from .contract import clarify
from .data import (POLICIES, SPLITS, Candidate, dumps, load_candidates, load_splits,
                   loads, read_snapshot, save, snapshot)
from .evaluate import audit, bench
from .probe import BUDGET, SEED
from .showcase import showcase


def _single(parser: argparse.ArgumentParser):
    inputs = parser.add_mutually_exclusive_group()
    inputs.add_argument("--split", choices=SPLITS, default="dev")
    inputs.add_argument("--data", type=Path, help="custom sharecheck.data.v1 file")


def _budget(parser: argparse.ArgumentParser):
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--budget", type=int, default=BUDGET,
                        help="random screen count; baseline, bisection and replay are extra")


def _parser():
    app = argparse.ArgumentParser(description="Check how each citation reaches institution totals.")
    parsers = app.add_subparsers(dest="action", required=True)
    demo = parsers.add_parser("demo", help="show two equal totals hiding a wrong attribution")
    demo.add_argument("--json", action="store_true")
    for name, helptext in [
        ("audit", "check a single allocation SQL file against the exact contract"),
        ("probe", "use only aggregate responses to look for a +1 witness"),
        ("clarify", "find a smallest real set of works separating the proposed policies"),
        ("bench", "evaluate a JSONL file or the hand-written suite if omitted"),
        ("export", "export the bundled demonstration data and optional model comparison"),
        ("verify", "recompute a bench result and compare every field"),
    ]:
        cmd = parsers.add_parser(name, help=helptext)
        if name != "verify":
            cmd.add_argument("--out", type=Path, help="new path; otherwise print JSON to stdout")
        if name in ("audit", "probe", "clarify"):
            _single(cmd)
        if name in ("audit", "probe", "bench"):
            _budget(cmd)
        if name in ("audit", "probe"):
            cmd.add_argument("--policy", choices=POLICIES, required=True)
            cmd.add_argument("--sql-file", type=Path, required=True)
        if name == "clarify":
            cmd.add_argument("--policies", nargs="+", choices=POLICIES, default=list(POLICIES))
        if name in ("bench", "export", "verify"):
            cmd.add_argument("--candidates", type=Path)
        if name == "bench":
            cmd.add_argument("--split", choices=SPLITS + ("all",), default="all")
        if name == "verify":
            cmd.add_argument("--report", type=Path, required=True)
    return app


def _selected(args):
    return read_snapshot(args.data.read_bytes()) if args.data else snapshot(args.split)


def _run(args):
    if args.action == "demo":
        s = snapshot()
        row = audit(s, stress()[0])
        if args.json:
            return row
        witness = row["witness"]
        print("ShareCheck · 手写压力演示 / 真实 OpenAlex 开发快照")
        print("故意交换两篇被引次数均为 1 的论文所对应的机构。")
        print("各机构当前总值一致：", row["checks"]["current"])
        print("逐篇机构权重一致：", row["checks"]["exact"])
        print(f"只给 {witness['work_id']} 增加一次模拟引用")
        for g in witness["groups"]:
            print(f"  {g['institution_id']}  候选 +{g['actual_delta']}，合同 +{g['expected_delta']}")
        print("在线性分配关系内验证，不推断真实业务意图。")
        return None
    if args.action in ("audit", "probe"):
        sql = args.sql_file.read_text(encoding="utf-8")
        row = audit(_selected(args), Candidate("local", args.policy, sql),
                    seed=args.seed, budget=args.budget, probe_only=args.action == "probe")
        return row
    if args.action == "clarify":
        return clarify(_selected(args), args.policies)
    external = load_candidates(args.candidates) if args.candidates else None
    if args.action == "export":
        return showcase(load_splits("all"), external)
    source = "external" if external else "hand"
    candidates = external or hand()
    if args.action == "bench":
        return bench(load_splits(args.split), candidates, source=source,
                     seed=args.seed, budget=args.budget)
    old = loads(args.report.read_bytes())
    if not isinstance(old, dict) or old.get("schema") != "sharecheck.bench.v1":
        raise ValueError("expected sharecheck.bench.v1 assessment")
    ids = [row["id"] for row in old["snapshots"]]
    if ids == list(SPLITS):
        splits = load_splits("all")
    elif len(ids) == 1 and ids[0] in SPLITS:
        splits = load_splits(ids[0])
    else:
        raise ValueError("unrecognized set of frozen snapshots")
    new = bench(splits, candidates, source=source, seed=old["seed"], budget=old["budget"])
    if dumps(new) != dumps(old):
        raise ValueError("results differ; inspect SQL, source, runtime and frozen data")
    print(f"Replayed {len(new['rows'])} candidate/snapshot pairs with identical records.")
    return None


def main(argv=None) -> int:
    args = _parser().parse_args(argv)
    try:
        if hasattr(args, "budget") and not 0 <= args.budget <= 4096:
            raise ValueError("--budget must be in 0..4096")
        obj = _run(args)
        if obj is not None:
            if getattr(args, "out", None):
                save(args.out, obj)
            else:
                print(dumps(obj, indent=2))
            if args.action in ("audit", "probe"):
                if obj["status"] in ("fail", "counterexample", "current_disagreement"):
                    return 1
                if obj["status"] == "unsupported":
                    return 2
                if obj["status"] == "inconclusive":
                    return 3
        return 0
    except (ValueError, TypeError, KeyError, OSError, sqlite3.Error) as exc:
        print(f"sharecheck: {exc}", file=sys.stderr)
        return 2
