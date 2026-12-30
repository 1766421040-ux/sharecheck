"""Reproduce a held-out counterexample and one recorded random miss. No reranking."""
from pathlib import Path
import argparse
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sharecheck.catalogue import hand
from sharecheck.contract import story
from sharecheck.data import dumps, loads, save, snapshot, load_splits
from sharecheck.evidence import require_report
from sharecheck.evaluate import audit
from sharecheck.probe import BUDGET, projection_sets
from sharecheck.sensitivity import SEEDS


def build():
    data = snapshot("holdout-econ")
    c = next(row for row in hand() if row.id == "no_empty")
    report = loads((ROOT / "experiments/hand-scores.json").read_bytes())
    require_report(report, load_splits("all"), hand(), source="hand")
    row = next(r for r in report["rows"] if r["split"] == data.id and r["id"] == c.id)
    if dumps(audit(data, c)) != dumps(row):
        raise AssertionError("recorded main case differs")
    wid = row["witness"]["work_id"]
    work = next(w for w in data.works if w.work_id == wid)
    if not (wid == "W7253587036" and row["different_works"] == 1 and not work.byline
            and work.citations == 0 and row["checks"]["current"]):
        raise AssertionError("the recorded case no longer exhibits the intended failure")
    seeds = [s for s in SEEDS if all(wid not in p for p in projection_sets(
        tuple(sorted(data.ids)), data.id, s, BUDGET))]
    if seeds != [33]:
        raise AssertionError("recorded miss not reproduced")
    missed = audit(data, c, seed=seeds[0])
    if missed["probe"]["found"] or missed["witness_source"] != "exact":
        raise AssertionError("probe should miss at this seed")
    story_row = story(work, "无署名论文的第一条引用", "经济学保留片中这篇没有署名。四种合同都要求机构未知时保留一份。")
    story_row["split"] = data.id
    fields = {"source": "hand", "candidate_id": c.id, "sql": c.sql}
    return {
        "schema": "sharecheck.supplement.v1", "stories": [story_row],
        "snapshots": [data.summary()],
        "examples": [
            {**row, **fields, "id": "no_empty.holdout-econ", "scenario": "main",
             "name": "经济学保留集里，哪篇论文消失了？",
             "note": "候选用内连接匹配署名，漏掉一篇零引用论文。当前各机构汇总仍一致，逐篇核对即可发现。"},
            {**missed, **fields, "id": "no_empty.seed33", "scenario": "replay",
             "name": "换个随机种子，八轮都没抽到",
             "note": "同一篇、同一条手写 SQL，改用种子 33。前八轮均未抽到这篇，单篇见证来自精确明细。该次复演已计入种子扫描，不另计入主汇总。"},
        ],
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, required=True)
    save(p.parse_args().out, build())
