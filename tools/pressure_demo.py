"""Development-only controlled false agreements. Not natural model outputs."""
from pathlib import Path
import argparse
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sharecheck.catalogue import canonical, stress
from sharecheck.data import Candidate, Snapshot, Work, save, snapshot
from sharecheck.evaluate import audit, bench


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--artificial", required=True, type=Path)
    a = p.parse_args()
    save(a.out, bench([snapshot()], stress(), source="hand_stress"))
    data = Snapshot("artificial", (
        Work("W1", 17, (("I1",), ("I1",), ("I2",))),
        Work("W2", 17, (("I1",), ("I2",), ("I2",))),
    ), {})
    candidate = Candidate("opposite_errors", "author", canonical("equal"))
    result = audit(data, candidate)
    if not result["checks"]["combined"] or result["checks"]["exact"]:
        raise AssertionError("expected complete cancellation on all weak controls")
    save(a.artificial, {"schema": "sharecheck.cancellation.v1", "source": "artificial",
                        "works": [w.record() for w in data.works], "sql": candidate.sql, "row": result})
    print("Recorded two deliberately changed assignments and a synthetic cancellation.")


if __name__ == "__main__":
    main()
