"""Export one work as a custom input without modifying the published snapshot."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sharecheck.data import SPLITS, save, snapshot


def select(split, work_id):
    s = snapshot(split)
    work = next((w for w in s.works if w.work_id == work_id), None)
    if work is None:
        raise ValueError(f"{work_id} not in {split}")
    return {
        "schema": "sharecheck.data.v1", "id": "one",
        "source": {"dataset": "OpenAlex Works", "license": s.source["license"],
                   "url": s.source["url"], "retrieved_utc_date": s.source["retrieved_utc_date"],
                   "parent_split": s.id, "parent_sha256": s.sha256},
        "works": [work.record()],
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--split", choices=SPLITS, required=True)
    p.add_argument("--work-id", required=True)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    try:
        save(args.out, select(args.split, args.work_id))
    except (OSError, ValueError) as err:
        p.error(str(err))
