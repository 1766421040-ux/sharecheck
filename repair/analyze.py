"""Reconcile first drafts, paired responses and three independent ShareCheck reports."""
import argparse
from collections import Counter
from os.path import relpath
from pathlib import Path
import sys
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from pair import LOCK, file_rows, load_collector, require, text_hash, verify

SPLITS = ("dev", "holdout-cs", "holdout-econ", "holdout-eng")
MARK = {"pass": "通过", "fail": "分配不符", "unsupported": "不支持"}
ARMS = {"base": "首稿", "a": "A", "b": "B"}


def bind(report, candidates, policy, snapshots, reference):
    """Require exactly one judgment per query × snapshot and check every exact SQL hash."""
    require(report["schema"] == "sharecheck.bench.v1" and report["source"] == "external", "Wrong score source")
    require(all(report[k] == reference[k] for k in ("seed", "budget")), "Different probing settings")
    require(len(report["snapshots"]) == len(snapshots) and
            {s["id"]: s["sha256"] for s in report["snapshots"]} == snapshots, "Different snapshots")
    hashes = {item["id"]: text_hash(item["sql"]) for item in candidates}
    require(len(hashes) == len(candidates) and set(hashes) == set(policy), "Missing or duplicate candidate")
    require(all(policy[r["id"]] == r["policy"] for r in candidates), "Candidate policy drift")
    idx = {}
    for r in report["rows"]:
        key, split = r["id"], r["split"]
        require(key in policy and split in snapshots and (key, split) not in idx, "Unexpected or duplicate judgment")
        require(r["sql_sha256"] == hashes[key] and r["policy"] == policy[key], "Score bound to another query")
        require(all(r[k] == reference[k] for k in ("seed", "budget")), "Row settings differ")
        status = r["status"]
        require(status in MARK, "Unknown judgment")
        if status == "unsupported":
            require(r["checks"] is None and r["different_works"] is None and r["error_code"] and r["error"],
                    "Unsupported row needs its first error")
        else:
            require(r["checks"]["exact"] is (status == "pass") and
                    type(r["different_works"]) is int and (r["different_works"] > 0 if status == "fail"
                                                            else r["different_works"] == 0),
                    "Status does not match share comparison")
        idx[key, split] = r
    require(len(idx) == len(snapshots) * len(policy), "Missing judgment")
    require(len(report["summary"]) == len(snapshots) and {s["split"] for s in report["summary"]} == set(snapshots),
            "Missing summary")
    for total in report["summary"]:
        counts = Counter(idx[key, total["split"]]["status"] for key in policy)
        require(total["n"] == len(policy) and all(total[k] == counts[k] for k in MARK), "Count mismatch")
    return idx


def compare(index, keys, keep, split):
    """Counts by original ID. Four audits of the same SQL never become four independent generations."""
    states = {arm: {key: index[arm][key, split]["status"] for key in keys} for arm in ARMS}
    require(all(states[arm][key] == states["base"][key] for key in keep for arm in ("a", "b")),
            "Retained SQL changed status")
    paired = [key for key in keys if key not in keep]
    counts = {arm: Counter(status.values()) for arm, status in states.items()}
    transitions = {arm: Counter((states["base"][key], states[arm][key]) for key in keys)
                   for arm in ("a", "b")}
    pair_table = Counter((states["a"][key], states["b"][key]) for key in paired)
    passed = Counter((states["a"][key] == "pass", states["b"][key] == "pass") for key in paired)
    return {"states": states, "counts": counts, "transitions": transitions, "pairs": pair_table, "pass": passed}


def row(*entries):
    return "| " + " | ".join(map(str, entries)) + " |"


def code_list(keys):
    return "、".join(f"`{key}`" for key in keys) if keys else "无"


def label(item):
    status = item["status"]
    if status == "unsupported":
        return f"不支持（{item['error_code']}）"
    if status == "fail":
        return f"分配不符（{item['different_works']} 篇）"
    return "通过"


def generate_report(index, keys, keep, receipt, scores_digests, first=None, links=None, empty=None):
    if links is None:
        links = {"base": "../experiments/qwen-scores.json", "a": "evidence/scores-a.json",
                 "b": "evidence/scores-b.json"}
    comparisons = {s: compare(index, keys, keep, s) for s in SPLITS}
    dev = comparisons["dev"]
    totals, cp = dev["counts"], dev["pass"]
    paired = [k for k in keys if k not in keep]
    n = len(paired)
    na = cp[True, False] + cp[True, True]
    nb = cp[False, True] + cp[True, True]
    difference = (f"B 多通过 {nb-na} 条" if nb > na else
                  f"A 多通过 {na-nb} 条" if na > nb else "两支通过数相同")
    support = {arm: len(keys) - counts["unsupported"] for arm, counts in totals.items()}
    lines = [
        "# 首稿未通过时，多给一条具体反馈有用吗",
        "",
        f"在开发快照未通过的 {n} 份初稿中，A 只要求自查，重写后 {na} 份通过。"
        f"B 另附一次机器反馈，重写后 {nb} 份通过。**{difference}。** "
        f"仅 A 通过 {cp[True, False]} 份，仅 B 通过 {cp[False, True]} 份，"
        f"两支均通过 {cp[True, True]} 份，均未通过 {cp[False, False]} 份。",
        "",
        f"保留首轮已通过的 {len(keep)} 份后，首稿、A 和 B 分别有 "
        f"{support['base']}、{support['a']} 和 {support['b']} 份能比较机构份额。"
        f"其中分别有 {totals['base']['fail']}、{totals['a']['fail']} 和 {totals['b']['fail']} 份分配不符。"
        "能比较表示查询符合接口，仍须核对每篇作品对每家机构分配的份额。",
        "",
        "## 每份初稿得到什么结果",
        "",
        "以下为开发快照的逐题结果。首稿的错误代码对应 B 收到的原始错误信息，"
        "首稿分配不符则给 B 一篇作品的署名和差异机构的增量。保留行不参与重写比较。",
        "",
        row("编号", "首稿", "A 自查", "B 附反馈", "两支通过情况"),
        row("---", "---", "---", "---", "---"),
    ]
    for key in keys:
        original, a, b = [index[arm][key, "dev"] for arm in ARMS]
        pa, pb = a["status"] == "pass", b["status"] == "pass"
        verdict = ("原样保留" if key in keep else "均通过" if pa and pb else "仅 A" if pa else
                   "仅 B" if pb else "均未通过")
        lines.append(row(f"`{key}`", label(original), label(a), label(b), verdict))
    lines += ["", "## 反馈修复了哪一层", ""]
    for arm in ("a", "b"):
        unchanged = [k for k in paired if index["base"][k, "dev"]["sql_sha256"] ==
                     index[arm][k, "dev"]["sql_sha256"]]
        uncovered = [k for k in paired if dev["states"]["base"][k] == "unsupported" and
                     dev["states"][arm][k] == "fail"]
        lost = [k for k in paired if dev["states"]["base"][k] != "unsupported" and
                dev["states"][arm][k] == "unsupported"]
        exposed = f"{len(uncovered)} 条（{code_list(uncovered)}）" if uncovered else "0 条"
        rejected = f"{len(lost)} 条（{code_list(lost)}）" if lost else "0 条"
        lines.append(f"- {arm.upper()} 有 {len(unchanged)} 条提取后的 SQL 与初稿逐字相同。"
                     f"从不支持转为分配不符的有 {exposed}，从可比较转为不支持的有 {rejected}。")
    ab = dev["pairs"]
    lines += [
        "",
        "从不支持转为分配不符，表示重写后首次观察到语义错误。首稿没有可供比较的份额，"
        "无法判定这一错误是否由反馈引入。以下交叉表只统计实际重写的请求，每格为同一批初稿中的配对数。",
        "",
        row("A 判定 / B 判定", *MARK.values()),
        row("---", "---:", "---:", "---:"),
    ]
    for sa in MARK:
        lines.append(row(MARK[sa], *(ab[sa, sb] for sb in MARK)))
    unsupported = [key for key in paired if dev["states"]["base"][key] == "unsupported"]
    lines += [
        "",
        "### 首个报错消失后，查询通过了吗",
        "",
        f"这项补充检查只看最初不支持的 {len(unsupported)} 份初稿。"
        "两次都不支持时，只有错误代码和错误文本都相同才记为同一报错。"
        "报错变化也可能仅仅是换了表别名，不能据此认定原问题已修复。",
        "",
        row("分支", "仍是同一报错", "换成其他报错", "可比较但分配不符", "通过"),
        row("---", "---:", "---:", "---:", "---:"),
    ]
    for arm in ("a", "b"):
        failed = [k for k in unsupported if dev["states"][arm][k] == "unsupported"]
        same = sum(all(index["base"][k, "dev"][field] == index[arm][k, "dev"][field]
                       for field in ("error_code", "error")) for k in failed)
        tr = dev["transitions"][arm]
        lines.append(row(arm.upper(), same, len(failed) - same, tr["unsupported", "fail"],
                         tr["unsupported", "pass"]))
    witnesses = [(arm, k, index[arm][k, "dev"]) for k in paired for arm in ("a", "b")
                 if index[arm][k, "dev"]["status"] == "fail" and index[arm][k, "dev"].get("witness")]
    if witnesses:
        lines += [
            "",
            "### 重写后仍分错的例子",
            "",
            "每条分配错误只展示定位到的一篇作品和其中第一家差异机构。模拟多一次引用，"
            "表中列出机构应该增加和查询实际增加的份额。完整差异保留在评分文件中。",
            "",
            row("分支", "请求", "作品", "机构", "应得", "实际"),
            row("---", "---", "---", "---", "---:", "---:"),
        ]
        for arm, key, item in witnesses:
            w = item["witness"]
            g = w["groups"][0]
            lines.append(row(arm.upper(), f"`{key}`", f"`{w['work_id']}`", f"`{g['institution_id']}`",
                             g["expected_delta"], g["actual_delta"]))
    lines += [
        "",
        "## 换论文后是否仍成立",
        "",
        "同一份改稿分别核对四个快照，包含两支都保留的首稿。实验在看到首轮四份快照的结果后追加，"
        "只用开发快照生成反馈。其余三份用来检查迁移，已有首轮结果，不构成新盲测。",
        "",
        row("快照", "版本", "可比较", "通过", "分配不符", "不支持"),
        row("---", "---", "---:", "---:", "---:", "---:"),
    ]
    for split, comp in comparisons.items():
        for arm, title in ARMS.items():
            cnt = comp["counts"][arm]
            lines.append(row(split, title, len(keys) - cnt["unsupported"], *(cnt[k] for k in MARK)))
    lines.append("")
    changes = []
    for arm in ("a", "b"):
        all_pass = [k for k in paired if all(index[arm][k, s]["status"] == "pass" for s in SPLITS)]
        changed = [k for k in paired if len({index[arm][k, s]["status"] for s in SPLITS}) > 1]
        changes.extend((arm, k) for k in changed)
        passed_list = f"（{code_list(all_pass)}）" if all_pass else ""
        changed_list = f"（{code_list(changed)}）" if changed else ""
        lines.append(f"- {arm.upper()} 有 {len(all_pass)} 份改稿在四份快照均通过{passed_list}。"
                     f"换快照后判定发生变化的有 {len(changed)} 份{changed_list}。")
    if changes and empty is not None:
        lines += [
            "",
            "### 判定变化的改稿",
            "",
            "以下补充检查列出快照内没有任何署名的论文数、分配不符的论文数，以及各机构当前总额是否相同。"
            "最后一列从评分器定位的一篇论文中取首家差异机构，展示多一次引用时应得与实际的增量。",
            "",
            row("改稿", "快照", "无署名篇数", "不符篇数", "各机构当前总额", "作品与机构、应得 → 实际"),
            row("---", "---", "---:", "---:", "---", "---"),
        ]
        for arm, key in changes:
            for split in SPLITS:
                item = index[arm][key, split]
                current = "未比较" if not item["checks"] else "一致" if item["checks"]["current"] else "有差异"
                changes_text = "—"
                w = item.get("witness")
                if w and w["groups"]:
                    group = w["groups"][0]
                    changes_text = (f"`{w['work_id']}` `{group['institution_id']}` "
                                    f"{group['expected_delta']} → {group['actual_delta']}")
                count = item["different_works"]
                lines.append(row(f"{arm.upper()} `{key}`", split, empty[split], "—" if count is None else count,
                                 current, changes_text))
    lines += [
        "",
        "### 首稿到改稿的逐项转移",
        "",
        "每三行合计等于该快照的候选总数。通过到通过一格包括保留的原稿。",
        "",
        row("快照", "分支", "首稿判定", "改后通过", "改后分配不符", "改后不支持"),
        row("---", "---", "---", "---:", "---:", "---:"),
    ]
    for split, comp in comparisons.items():
        for arm, transition in comp["transitions"].items():
            for before in MARK:
                lines.append(row(split, arm.upper(), MARK[before], *(transition[before, after] for after in MARK)))
    lines += [
        "",
        "## 一次额外重写的代价",
        "",
        row("分支", "请求", "输入 token", "输出 token", "推理秒数", "正常结束", "达到上限", "提取非空"),
        row("---", "---:", "---:", "---:", "---:", "---:", "---:", "---:"),
    ]
    arms = receipt["arms"]
    for arm in ("a", "b"):
        block = arms[arm]
        require(block["requests"] == n, "Incorrect rewrite count")
        lines.append(row(arm.upper(), n, f"{block['input_tokens']:,}", f"{block['output_tokens']:,}",
                         f"{block['inference_ms']/1000:.1f}", block["finish_reasons"].get("stop", 0),
                         block["finish_reasons"].get("length", 0), block["nonempty_candidates"]))
    added = arms["b"]["input_tokens"] - arms["a"]["input_tokens"]
    first_note = ""
    if first:
        first_note = (f"第一条请求 `{first['id']}` 本身用时 {first['inference_ms']/1000:.1f} 秒，"
                      "计入 A，可能包含首次推理的准备时间。两支耗时不宜直接用于比较生成速度。")
    lines += [
        "",
        f"B 比 A 多用 {added:,} 个输入 token。两支共用一次模型加载，加载调用耗时 "
        f"{receipt['load_ms']/1000:.1f} 秒，启动到结束共 {receipt['wall_ms']/1000:.1f} 秒。"
        "每支推理时长为该支各次生成耗时之和，不分摊加载时间。权重文件校验另计。" + first_note,
        "",
        "只比较本轮单次重写。提示长度随反馈变化，任务为人工设计的四种口径与四种问法。"
        "只有一份初稿收到份额错误的单篇见证，其余收到接口或 SQLite 错误。"
        "这组数据无法分离长度效应，也不足以评价单篇见证本身的平均收益。",
        "",
        "## 数据核对",
        "",
        "按原始编号、口径、快照摘要与原样 SQL 的 SHA-256 绑定评分。"
        "重复核对同一查询只用于验证，不扩大生成样本量。",
        "",
        f"- [首稿评分]({links['base']}) 的 SHA-256 为 `{scores_digests['base']}`。",
        f"- [A 评分]({links['a']}) 的 SHA-256 为 `{scores_digests['a']}`。",
        f"- [B 评分]({links['b']}) 的 SHA-256 为 `{scores_digests['b']}`。",
    ]
    return "\n".join(lines) + "\n"


def analyze(c, project, evidence, directory=ROOT):
    verify(c, project, LOCK, evidence)
    plan = c.read(LOCK)
    baseline = file_rows(c.ROOT / "evidence" / "candidates.jsonl")
    policy = {r["id"]: r["policy"] for r in baseline}
    snapshots = {s: c.digest(project / "sharecheck" / "assets" / (s + ".json")) for s in SPLITS}
    empty = {s: sum(not w["byline"] for w in c.read(project / "sharecheck" / "assets" / (s + ".json"))["works"])
             for s in SPLITS}
    files = {"base": project / "experiments" / "qwen-scores.json", "a": evidence / "scores-a.json",
             "b": evidence / "scores-b.json"}
    reference = c.read(files["base"])
    require({s["id"]: s["n_empty"] for s in reference["snapshots"]} == empty, "Empty byline counts differ")
    idx = {}
    for arm, source in files.items():
        candidates = baseline if arm == "base" else file_rows(evidence / ("candidates-" + arm + ".jsonl"))
        idx[arm] = bind(c.read(source), candidates, policy, snapshots, reference)
    receipt = c.read(evidence / "receipt.json")
    # Keep the package's relative link when the parent project has been staged separately.
    destinations = dict(files, base=ROOT.parent / "experiments" / "qwen-scores.json")
    return generate_report(idx, list(policy), plan["keep"], receipt,
                           {arm: c.digest(target) for arm, target in files.items()},
                           first=file_rows(evidence / "raw.jsonl")[0],
                           links={arm: quote(relpath(target, directory)) for arm, target in destinations.items()},
                           empty=empty)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--source", type=Path, default=ROOT.parent / "model")
    ap.add_argument("--project", type=Path, default=ROOT.parent)
    ap.add_argument("--evidence", type=Path, default=ROOT / "evidence")
    output = ap.add_mutually_exclusive_group()
    output.add_argument("--out", type=Path)
    output.add_argument("--check", type=Path)
    args = ap.parse_args()
    directory = (args.out or args.check or ROOT / "results.md").resolve().parent
    report = analyze(load_collector(args.source), args.project, args.evidence, directory)
    if args.check:
        require(args.check.read_bytes() == report.encode("utf-8"), "Summary does not match inputs")
        print("Paired report fully reproduced.")
    elif args.out:
        with args.out.open("x", encoding="utf-8", newline="\n") as out:
            out.write(report)
    else:
        print(report, end="")
