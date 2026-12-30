"""Explain which documented accounting rules match a fixed allocation relation."""
from __future__ import annotations

from pathlib import Path
import argparse
import sys

from .contract import clarify, reference
from .data import (POLICIES, POLICY_DESCRIPTIONS, SPLITS, Snapshot, digest, dumps,
                   read_snapshot, save, snapshot)
from .evaluate import disagreements, replay, weak_checks
from .sqlite_runner import Unsupported, materialize


def explain(data: Snapshot, sql: str, *, policy: str | None = None) -> dict:
    """Materialize once, compare against all policies, and never infer intent."""
    if policy is not None and policy not in POLICIES:
        raise ValueError("unknown requested policy")
    if not isinstance(sql, str):
        raise ValueError("SQL must be text")
    result = {"schema": "sharecheck.explain.v1", "snapshot": data.summary(),
              "requested": policy, "sql_sha256": digest(sql.encode()),
              "status": "unsupported", "error": None, "error_code": None,
              "matches": [], "comparisons": {}, "witness": None, "clarification": None}
    try:
        a = materialize(data, sql)
    except Unsupported as err:
        result.update(error=str(err), error_code=err.code)
        return result
    for key in POLICIES:
        b = reference(data, key)
        failures = disagreements(a, b)
        checks = weak_checks(data, a, b)
        result["comparisons"][key] = {"different_works": len(failures), "checks": checks}
        if not failures:
            result["matches"].append(key)
        if key == policy and failures:
            # Display choice only: prefer a currently zero column, then a
            # short byline. This may differ from the random-probe witness.
            work = min((w for w in data.works if w.work_id in failures),
                       key=lambda w: (w.citations != 0, w.reading_cost, w.work_id))
            result["witness"] = {
                "source": "direct_comparison", "byline": list(map(list, work.byline)),
                **replay(data, a, b, work.work_id)}
    if policy is None:
        result["status"] = "policy_required"
        result["clarification"] = clarify(data)
    else:
        result["status"] = "pass" if policy in result["matches"] else "fail"
    return result


def _policy(p):
    return POLICY_DESCRIPTIONS[p][0] + f" ({p})"


def format_text(result: dict) -> str:
    meta = result["snapshot"]
    lines = [f"ShareCheck · {meta['id']} · {meta['n_works']} 篇"]
    code = result["error_code"]
    if code:
        reason = {
            "input": "需要一条非空的 SQLite 只读查询。",
            "columns": "检查列名及顺序，应为 work_id、institution_id、num、den。",
            "id": "作品和机构必须来自快照。缺失机构请显式补为 __UNKNOWN__。",
            "weight": "分子和分母必须都是正整数。检查是否有整数除法截断到零。",
            "sqlite": "检查 SQLite 语法、引用的列以及接口允许的操作和函数。",
            "limit": "检查 SQL 长度、执行步骤、行数与分数位长上限。",
        }.get(code, "")
        return "\n".join(lines + [f"未能判定 [{code}]  {result['error']}", reason])
    policy = result["requested"]
    if policy is None:
        lines.append("尚未指定目标口径。即便某个口径完全匹配，也需要确认业务要求。")
    else:
        wanted = result["comparisons"][policy]
        n = wanted["different_works"]
        lines.append(f"目标为{_policy(policy)}，" +
                     (f"{n} 篇份额不符。" if n else "逐篇份额全部相符。"))
        lines.append("当前机构键与各组数值" + ("一致。" if wanted["checks"]["current"] else "存在差异。"))
    lines.append("在本快照逐篇完全匹配的口径  " +
                 ("、".join(_policy(p) for p in result["matches"]) or "四种都不匹配"))
    lines.append("各口径下份额不符的论文数  " + " · ".join(
        f"{p} {result['comparisons'][p]['different_works']}" for p in POLICIES))
    if len(result["matches"]) > 1:
        lines.append("这些口径在当前数据上无法区分。换一批署名关系后可能给出不同结果。")
    witness = result["witness"]
    if witness:
        lines.append(f"按明细选取 {witness['work_id']}，只给该篇模拟增加一次引用"
                     f"（原有 {witness['citations']} 次）。")
        for g in witness["groups"]:
            a = g["actual_delta"] if g["actual_present"] else "0（缺组）"
            b = g["expected_delta"] if g["expected_present"] else "0（缺组）"
            lines.append(f"  {g['institution_id']}  候选增加 {a}，合同要求增加 {b}")
    if policy is None:
        clarify_row = result["clarification"]
        for item in clarify_row["evidence"]:
            lines.append(f"可用 {item['work_id']} 多一次引用时的份额来澄清口径。")
            for p, weights in item["weights"].items():
                lines.append(f"  {p}  " + "、".join(f"{i} 得 {v}" for i, v in weights.items()))
        for pair in clarify_row["unresolved"]:
            lines.append(f"这份快照无法区分 {pair[0]} 和 {pair[1]}。")
    return "\n".join(lines)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    inputs = p.add_mutually_exclusive_group()
    inputs.add_argument("--split", choices=SPLITS, default="dev")
    inputs.add_argument("--data", type=Path)
    p.add_argument("--sql-file", required=True, type=Path)
    p.add_argument("--policy", choices=POLICIES, help="omit to see which policies need clarification")
    output = p.add_mutually_exclusive_group()
    output.add_argument("--json", action="store_true")
    output.add_argument("--out", type=Path, help="new JSON output file")
    args = p.parse_args(argv)
    try:
        s = read_snapshot(args.data.read_bytes()) if args.data else snapshot(args.split)
        result = explain(s, args.sql_file.read_text(encoding="utf-8"), policy=args.policy)
        if args.out:
            save(args.out, result)
        else:
            print(dumps(result, indent=2) if args.json else format_text(result))
        return {"pass": 0, "fail": 1, "unsupported": 2, "policy_required": 3}[result["status"]]
    except (ValueError, OSError) as exc:
        print("sharecheck.explain:", exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
