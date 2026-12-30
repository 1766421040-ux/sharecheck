"""Link exported ShareCheck judgments to the 16 fixed requests, without executing SQL."""
from collections import Counter
from hashlib import sha256
from pathlib import Path
import argparse
import json
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import collect as collector
from prompts import POLICIES, FORMATS


POLICY = {"author": "先按署名分", "full": "完整计数", "equal": "按机构均分", "link": "按关联对均分"}
STYLE = {"brief": "中文简述", "boundary": "边界条件", "example": "虚构示例", "english": "英文说明"}
SPLITS = ("dev", "holdout-cs", "holdout-econ", "holdout-eng")
MARK = {"pass": "通过", "fail": "分配不符", "unsupported": "不支持"}


def index_scores(jobs, scores):
    policies = {j["id"]: j["policy"] for j in jobs}
    indexed = {}
    for row in scores["rows"]:
        address = (row["id"], row["split"])
        collector.insist(address not in indexed, "Repeated judgment")
        collector.insist(row["id"] in policies and row["policy"] == policies[row["id"]],
                         "Score includes foreign ID or policy")
        collector.insist(row["status"] in MARK, "Unknown judgment")
        if row["status"] != "unsupported":
            checks = row["checks"]
            for check in ("exact", "current", "total", "per_work", "support"):
                collector.insist(type(checks[check]) is bool, "Non-boolean criterion")
            collector.insist(checks["exact"] == (row["status"] == "pass"), "Label disagrees with exact")
            collector.insist(type(row["probe"]["found"]) is bool, "No probe outcome")
        indexed[address] = row
    expected = {(key, split) for key in policies for split in SPLITS}
    collector.insist(set(indexed) == expected, "Scores do not cover each frozen input x split exactly once")
    return indexed


def bind_scores(jobs, scores, candidates):
    """Assert an exact link to each assessed SQL string, including empty ones."""
    index_scores(jobs, scores)
    sql = {c["id"]: sha256(c["sql"].encode("utf-8")).hexdigest() for c in candidates}
    collector.insist(len(sql) == len(candidates) and set(sql) == {j["id"] for j in jobs}, "Candidate IDs differ")
    for row in scores["rows"]:
        collector.insist(row["sql_sha256"] == sql[row["id"]], "Scorer received a different SQL text")


def report(jobs, scores, receipt, score_digest):
    idx = index_scores(jobs, scores)
    n = len(jobs)
    groups = {s: [idx[j["id"], s] for j in jobs] for s in SPLITS}
    all_pass = [j["id"] for j in jobs if all(idx[j["id"], s]["status"] == "pass" for s in SPLITS)]
    transferred = sum(idx[j["id"], "dev"]["status"] == "pass" for j in jobs)
    distinct = sum(len({idx[j["id"], s]["status"] for s in SPLITS}) > 1 for j in jobs)
    totals = receipt["summary"]
    lines = [
        "# 同一条 SQL 换一批论文还成立吗",
        "",
        f"{n} 次单轮生成中，{transferred} 条在开发快照上通过，{len(all_pass)} 条在四份快照上都通过。"
        + (f"有 {distinct} 条候选换数据后判定发生变化。" if distinct else "每条候选在四份快照上都得到了相同类型的判定。")
        + "同一条 SQL 只生成一次，四次审计共用该 SQL。",
        "",
        "## 每份快照的判定",
        "",
        "| 快照 | 通过 | 分配不符 | 不支持 | 总量漏检 | 按篇总额漏检 | 当期机构值漏检 | 归属集合漏检 | 集合探测漏检 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for split, rows in groups.items():
        counts = Counter(r["status"] for r in rows)
        bad = [r for r in rows if r["status"] == "fail"]
        misses = [sum(r["checks"][k] for r in bad) for k in ("total", "per_work", "current", "support")]
        data = [counts[k] for k in MARK] + misses + [sum(not r["probe"]["found"] for r in bad)]
        lines.append(f"| {split} | " + " | ".join(map(str, data)) + " |")
    lines += [
        "",
        "漏检列的分母是同行中确定分配不符的查询。只有比较对象已经符合接口时才检查份额，"
        "不支持的候选仍计入本轮 16 条请求。集合探测只记录本次固定种子和预算下的结果。",
        "",
        "## 四种要求与四种表述",
        "",
        "| 要求 | 问法 | 生成编号 | 开发 | 计算机 | 经济 | 工程 |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    rules = {(j["policy"], j["style"]): j["id"] for j in jobs}
    for policy in POLICIES:
        for style in FORMATS:
            key = rules[policy, style]
            results = [MARK[idx[key, s]["status"]] for s in SPLITS]
            lines.append("| " + " | ".join([POLICY[policy], STYLE[style], f"`{key}`", *results]) + " |")
    error_counts = Counter(r.get("error_code") for r in groups["dev"] if r["status"] == "unsupported")
    if error_counts and all(error_counts):
        lines += [
            "",
            "## 未进入份额比较的请求",
            "",
            "以开发快照第一次返回的错误归类。一次错误可能遮住后续问题，各项相加只反映首次拦截。",
            "",
            "| 首个错误 | 查询条数 |",
            "| --- | ---: |"
        ]
        for code, count in sorted(error_counts.items()):
            lines.append(f"| {code} | {count} |")
    failed = [r for r in scores["rows"] if r["status"] == "fail" and r.get("witness")]
    if failed:
        lines += [
            "",
            "## 单篇增加一次引用的复演",
            "",
            "每行列出一篇被定位到的作品，以及所有份额有差异的机构。模拟增加一次引用，"
            "比较对应机构的增量。表中的不符篇数来自对该快照的逐篇份额核对。",
            "",
            "| 快照 | 候选 | 不符篇数 | 示例作品 | 机构、要求值 → 查询值 |",
            "| --- | --- | ---: | --- | --- |",
        ]
        for r in failed:
            witness = r["witness"]
            changes = "、".join(f"`{g['institution_id']}` {g['expected_delta']} → {g['actual_delta']}"
                              for g in witness["groups"])
            work_id = witness["work_id"]
            lines.append(f"| {r['split']} | `{r['id']}` | {r['different_works']} | "
                         f"[{work_id}](https://openalex.org/{work_id}) | {changes} |")
    lines += [
        "",
        "## 生成代价和范围",
        "",
        f"Qwen3-14B 的 MLX 4 位版本共处理 {totals['input_tokens']:,} 个输入 token，生成 "
        f"{totals['output_tokens']:,} 个 token。封装检查导出 {totals['nonempty_candidates']} 条非空候选。"
        f"各次模型推理合计 {totals['inference_ms']/1000:.1f} 秒，"
        f"包含启动与模型加载的整轮用时 {receipt['wall_ms']/1000:.1f} 秒，"
        f"其中模型加载调用耗时 {receipt['load_ms']/1000:.1f} 秒。两次权重文件校验另计。",
        "",
        "每种口径只有四次有计划的改写，虚构示例额外提供了正确分配结果。"
        "这些记录用于定位失败，不能用于估计模型在业务流量中的错误率。"
        "分配正确的结论只覆盖给定的作品、署名、机构和主题关系。",
        "",
        f"独立计分文件的 SHA-256 为 `{score_digest}`。用同一组生成编号关联 "
        "[冻结计划](freeze.json)、[原始输出](evidence/raw.jsonl)和[候选](evidence/candidates.jsonl)。",
    ]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("scores", type=Path)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--check", type=Path)
    args = ap.parse_args()
    collector.verify(collector.LOCK, ROOT / "evidence")
    jobs = collector.check_plan(collector.LOCK)["requests"]
    scores = collector.read(args.scores)
    candidates = [json.loads(s) for s in (ROOT / "evidence" / "candidates.jsonl").read_text(encoding="utf-8").strip().split("\n")]
    bind_scores(jobs, scores, candidates)
    exact = report(jobs, scores, collector.read(ROOT / "evidence" / "receipt.json"), collector.digest(args.scores))
    if args.check:
        collector.insist(args.check.read_text(encoding="utf-8") == exact, "Report differs from evidence")
        print("Report agrees with frozen requests and submitted score table.")
    elif args.out:
        with args.out.open("x", encoding="utf-8") as stream:
            stream.write(exact)
    else:
        print(exact)
