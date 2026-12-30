"""Build traceable JSON for a reader, independently of any rendering library."""
from __future__ import annotations

from .catalogue import canonical, hand, stress
from .contract import clarify, story
from .data import POLICIES, POLICY_DESCRIPTIONS, Candidate, Snapshot
from .evaluate import audit, bench
from .probe import BUDGET, SEED


def _example(row, candidate, name, note, *, scenario="main", source="hand"):
    return {**row, "source": source, "scenario": scenario, "name": name, "note": note,
            "sql": candidate.sql}


def showcase(data: list[Snapshot], external: list[Candidate] | None = None) -> dict:
    if data[0].id != "dev":
        raise ValueError("showcase requires the fixed dev snapshot as its first input")
    dev = data[0]
    works = {w.work_id: w for w in dev.works}
    report = bench(data, hand(), source="hand")
    summary = list(report["summary"])
    valid = {f"want_{p}.use_{p}" for p in POLICIES}
    if any(row["status"] != "pass" for row in report["rows"] if row["id"] in valid):
        raise AssertionError("reference SQL failed exact validation")
    candidates = {c.id: c for c in hand()}
    rows = {r["id"]: r for r in report["rows"] if r["split"] == dev.id}
    info = {
        "want_author.use_equal": ("分母选错，合计仍守恒", "合同先按署名均分，候选却按机构均分。两边都分完了 1 份。"),
        "want_author.use_author": ("对照组按署名分摊", "候选在这份快照上的逐篇机构份额与合同完全一致。"),
        "topic_join": ("同一篇被多个主题放大", "先按篇和机构去重，后来再联接主题，同一份引用又被算了多次。"),
        "no_empty": ("没有署名时漏掉整篇", "从署名表开始，连未知组都收不到完全无署名的论文。"),
    }
    examples = [_example(rows[k], candidates[k], title, note) for k, (title, note) in info.items()]
    for c, title, note in zip(stress(), ("两篇同值论文的去向被调换", "漏掉眼下零引用的论文"), (
        "刻意调换两篇各有 1 次引用的论文。各机构当前总数完全没变，模拟多 1 次时才看出落错机构。",
        "刻意漏掉一篇零引用论文。其他论文仍使未知组存在，当前总额与机构小计均不变。",
    )):
        examples.append(_example(audit(dev, c), c, title, note, scenario="stress"))
    if external is not None:
        model = bench(data, external, source="external")
        summary.extend(model["summary"])
        by_id = {c.id: c for c in external}
        for row in model["rows"]:
            if row["split"] == dev.id:
                examples.append(_example(row, by_id[row["id"]], row["id"],
                                         "外部候选，按原始接口检查，不补写 SQL。", source="external"))
    distinction = clarify(dev)
    stories = {}
    def add(wid, title, note):
        if wid not in stories:
            stories[wid] = story(works[wid], title, note)
    add("W4401387485", "五条署名，一条机构未知", "三条署名指向同一机构，另有一条已知和一条未知。")
    for ev in distinction["evidence"]:
        add(ev["work_id"], "一次引用区分四种口径", "这篇在快照里没有引用。模拟增加一次，四种分配产生四个不同结果。")
    add("W4399146436", "同一位作者挂了两个机构", "先给署名均分，双机构作者分到的一份还须再分。")
    add("W4405859555", "同一机构的多人署名", "三条署名都指向同一机构，四种规则都给它 1 份。")
    add("W4392619951", "没有署名", "保留一条虚拟未知署名，避免从署名表开始时整篇消失。")
    add("W4398205655", "同引用数互换的一方", "与另一篇各有 1 次引用，二者属于不同机构。")
    add("W4393454990", "同引用数互换的另一方", "交换两篇的机构去向，当前汇总仍然一致。")
    for row in examples:
        if row["witness"]:
            add(row["witness"]["work_id"], "一次引用的定位见证", "执行见证中的这篇论文，在不同分配规则下去向可能不同。")
    return {
        "schema": "sharecheck.showcase.v1", "seed": SEED, "budget": BUDGET,
        "policies": [{"id": policy, "name": POLICY_DESCRIPTIONS[policy][0],
                      "description": POLICY_DESCRIPTIONS[policy][1]} for policy in POLICIES],
        "reference_sql": {p: canonical(p) for p in POLICIES},
        "reference_note": "同口径的手写 SQL 在所列快照上已与独立合同逐篇对照。它们用于解释，不是自动改写。",
        "snapshots": report["snapshots"], "stories": list(stories.values()),
        "examples": examples, "summary": summary, "clarification": distinction,
    }
