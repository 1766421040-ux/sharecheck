"""Fetch a fresh public sample or normalize an existing raw response, without secrets."""
from __future__ import annotations

import argparse
import datetime
from pathlib import Path
import sys
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from sharecheck.data import Work, digest, dumps, loads, read_snapshot, save

SPEC = {
    "dev": (2024, "17", 127),
    "holdout-cs": (2025, "17", 8131),
    "holdout-econ": (2023, "20", 8132),
    "holdout-eng": (2022, "22", 8133),
}
SELECT = "id,publication_year,cited_by_count,institutions_distinct_count,is_authors_truncated,authorships,topics"


def url(name):
    year, field, seed = SPEC[name]
    return "https://api.openalex.org/works?" + urllib.parse.urlencode({
        "filter": f"publication_year:{year},type:article,topics.field.id:{field}",
        "select": SELECT, "sample": 200, "seed": seed, "per_page": 200,
    })


def tail(path):
    if not isinstance(path, str):
        raise ValueError("OpenAlex entity missing ID")
    return path.rsplit("/", 1)[-1]


def normalize(name, raw, retrieved, earlier):
    year, field, seed = SPEC[name]
    data = loads(raw)
    rows = data["results"]
    if len(rows) != 200 or data["meta"]["count"] != 200:
        raise ValueError("expected 200 sampled works")
    works, omitted = [], []
    seen = set(earlier)
    for row in rows:
        wid = tail(row["id"])
        if row["publication_year"] != year:
            raise ValueError("wrong publication year")
        reason = None
        if row["is_authors_truncated"] is not False:
            reason = "truncated"
        elif wid in seen:
            reason = "duplicate"
        byline = tuple(tuple(sorted({tail(i["id"]) for i in pos["institutions"]}))
                       for pos in row["authorships"])
        n_inst = len({i for a in byline for i in a})
        if not reason and n_inst != row["institutions_distinct_count"]:
            reason = "institution_count_mismatch"
        if reason:
            omitted.append({"work_id": wid, "reason": reason})
            continue
        topics = tuple((tail(t["id"]), tail(t["field"]["id"])) for t in row["topics"])
        if all(fid != field for _, fid in topics):
            raise ValueError(f"{wid} has no topic in field {field}")
        work = Work(wid, row["cited_by_count"], byline, topics)
        seen.add(wid)
        works.append(work.record())
    doc = {
        "schema": "sharecheck.data.v1", "id": name,
        "source": {
            "url": url(name), "year": year, "field_id": field, "seed": seed,
            "license": "CC0-1.0", "dataset": "OpenAlex Works",
            "retrieved_utc_date": retrieved, "raw_sha256": digest(raw),
            "rows": len(rows), "omitted": omitted,
        },
        "works": sorted(works, key=lambda w: w["work_id"]),
    }
    read_snapshot(dumps(doc).encode(), expected_id=name)
    return doc


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--split", choices=SPEC, required=True)
    p.add_argument("--raw", type=Path, help="previously downloaded response; disables network")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--save-raw", type=Path)
    p.add_argument("--earlier", type=Path, nargs="*", default=[])
    p.add_argument("--retrieved", help="retrieval date YYYY-MM-DD, only for --raw")
    args = p.parse_args()
    if args.raw:
        if not args.retrieved:
            p.error("--raw requires --retrieved")
        retrieved = datetime.date.fromisoformat(args.retrieved).isoformat()
        raw = args.raw.read_bytes()
    else:
        if args.retrieved:
            p.error("--retrieved only for --raw")
        with urllib.request.urlopen(url(args.split), timeout=60) as res:
            raw = res.read(20_000_001)
        if len(raw) > 20_000_000:
            raise ValueError("response too large")
        retrieved = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    if args.save_raw:
        args.save_raw.parent.mkdir(exist_ok=True, parents=True)
        with args.save_raw.open("xb") as out:
            out.write(raw)
    previous = [k for path in args.earlier for k in read_snapshot(path.read_bytes()).ids]
    doc = normalize(args.split, raw, retrieved, previous)
    save(args.out, doc)
    print(args.split, len(doc["works"]), "kept", doc["source"]["omitted"], digest(args.out.read_bytes()))


if __name__ == "__main__":
    main()
