"""Checked local inputs. No imports in this module open a network connection."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
from importlib.resources import files
import json
from pathlib import Path
import re
from typing import Any

UNKNOWN = "__UNKNOWN__"
SPLITS = ("dev", "holdout-cs", "holdout-econ", "holdout-eng")
POLICIES = ("full", "equal", "author", "link")
POLICY_DESCRIPTIONS = {
    "full": ("机构全计", "每篇出现的不同机构各得 1，允许跨机构重复。"),
    "equal": ("机构均分", "每篇的 1 份在出现的不同机构之间平均分。"),
    "author": ("先分署名", "先按署名位置均分，每个位置再在自己的机构之间均分。"),
    "link": ("按关联均分", "每个不同的署名位置与机构组合分到相同份额。"),
}


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def dumps(value: Any, *, indent: int | None = None) -> str:
    return json.dumps(value, ensure_ascii=False, indent=indent, allow_nan=False,
                      sort_keys=True, separators=(",", ":") if indent is None else None)


def _object(pairs):
    result = {}
    for k, v in pairs:
        if k in result:
            raise ValueError(f"duplicate JSON key: {k}")
        result[k] = v
    return result


def _bad_constant(s):
    raise ValueError(f"invalid JSON numeric value: {s}")


def loads(raw: str | bytes) -> Any:
    return json.loads(raw, object_pairs_hook=_object, parse_constant=_bad_constant)


def save(path: Path, obj: Any) -> None:
    """Never overwrite an evaluation result or the selected input."""
    body = dumps(obj, indent=2)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as stream:
        stream.write(body + "\n")


def identifier(value: object, prefix: str, what: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(prefix + r"[1-9][0-9]{0,23}", value):
        raise ValueError(f"invalid {what}: {value!r}")
    return value


@dataclass(frozen=True)
class Work:
    work_id: str
    citations: int
    byline: tuple[tuple[str, ...], ...]
    topics: tuple[tuple[str, str], ...] = ()

    def __post_init__(self):
        identifier(self.work_id, "W", "work ID")
        if type(self.citations) is not int or not 0 <= self.citations < 2**63:
            raise ValueError("citations must be a nonnegative signed 64-bit integer")
        if type(self.byline) is not tuple or any(type(row) is not tuple for row in self.byline):
            raise ValueError("byline must be a tuple of tuples")
        for row in self.byline:
            for inst in row:
                identifier(inst, "I", "institution ID")
            if len(set(row)) != len(row):
                raise ValueError("duplicate institution on one byline position")
        if type(self.topics) is not tuple or any(
                type(t) is not tuple or len(t) != 2 for t in self.topics):
            raise ValueError("topics must be a tuple of pairs")
        for topic_id, field_id in self.topics:
            identifier(topic_id, "T", "topic ID")
            identifier(field_id, "", "field ID")
        if len(set(t[0] for t in self.topics)) != len(self.topics):
            raise ValueError("duplicate topic")

    @classmethod
    def parse(cls, row: dict) -> Work:
        if not isinstance(row, dict) or set(row) != {"work_id", "citations", "byline", "topics"}:
            raise ValueError("invalid work record fields")
        if any(not isinstance(row[key], list) or
               any(not isinstance(x, list) for x in row[key]) for key in ("byline", "topics")):
            raise ValueError("byline and topics must be nested arrays")
        return cls(row["work_id"], row["citations"], tuple(map(tuple, row["byline"])),
                   tuple(map(tuple, row["topics"])))

    def record(self) -> dict:
        return {"work_id": self.work_id, "citations": self.citations,
                "byline": list(map(list, self.byline)), "topics": list(map(list, self.topics))}

    @property
    def reading_cost(self) -> int:
        return sum(max(len(row), 1) for row in self.byline) or 1


@dataclass(frozen=True)
class Snapshot:
    id: str
    works: tuple[Work, ...]
    source: dict
    sha256: str = ""

    def __post_init__(self):
        if not isinstance(self.id, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,96}", self.id):
            raise ValueError("invalid snapshot ID")
        if not isinstance(self.source, dict):
            raise ValueError("source must be an object")
        if type(self.works) is not tuple or not self.works or any(
                not isinstance(w, Work) for w in self.works):
            raise ValueError("expected at least one work")
        if len(set(self.ids)) != len(self.works):
            raise ValueError("duplicate work ID")

    @property
    def ids(self) -> tuple[str, ...]:
        return tuple(w.work_id for w in self.works)

    @property
    def citations(self) -> dict[str, int]:
        return {w.work_id: w.citations for w in self.works}

    def summary(self) -> dict:
        return {
            "id": self.id, "sha256": self.sha256,
            "year": self.source.get("year"), "field_id": self.source.get("field_id"),
            "source_url": self.source.get("url"),
            "n_works": len(self.works), "n_byline": sum(len(w.byline) for w in self.works),
            "n_missing": sum(any(not a for a in w.byline) for w in self.works),
            "n_multi": sum(any(len(a) > 1 for a in w.byline) for w in self.works),
            "n_empty": sum(not w.byline for w in self.works),
            "n_zero": sum(w.citations == 0 for w in self.works),
            "n_organizations": sum(len(set(i for row in w.byline for i in row)) >= 2
                                   for w in self.works),
        }


@dataclass(frozen=True)
class Candidate:
    id: str
    policy: str
    sql: str

    def __post_init__(self):
        if not isinstance(self.id, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,96}", self.id):
            raise ValueError("candidate id must match [A-Za-z0-9_.-]{1,96}")
        if self.policy not in POLICIES:
            raise ValueError("unknown policy")
        if not isinstance(self.sql, str):
            raise ValueError("sql must be a string, including empty strings")

    @property
    def sha256(self) -> str:
        return digest(self.sql.encode("utf-8"))


def load_candidates(path: Path) -> list[Candidate]:
    result, seen = [], set()
    with path.open("r", encoding="utf-8") as stream:
        for i, line in enumerate(stream, 1):
            try:
                row = loads(line)
                cand = Candidate(row["id"], row["policy"], row["sql"])
                if cand.id in seen:
                    raise ValueError("duplicate candidate id")
            except (TypeError, ValueError, KeyError) as exc:
                raise ValueError(f"invalid candidate at line {i}: {exc}") from exc
            seen.add(cand.id)
            result.append(cand)
    if not result:
        raise ValueError("empty candidate file")
    return result


def read_snapshot(body: bytes, *, expected_id: str | None = None) -> Snapshot:
    doc = loads(body)
    if not isinstance(doc, dict) or doc.get("schema") != "sharecheck.data.v1":
        raise ValueError("expected sharecheck.data.v1")
    if expected_id is not None and doc.get("id") != expected_id:
        raise ValueError("snapshot ID mismatch")
    if not isinstance(doc.get("works"), list):
        raise ValueError("works must be an array")
    return Snapshot(doc.get("id"), tuple(map(Work.parse, doc["works"])),
                    doc.get("source"), digest(body))


def snapshot(name: str = "dev") -> Snapshot:
    if name not in SPLITS:
        raise ValueError(f"unknown split {name!r}")
    return read_snapshot(files("sharecheck").joinpath("assets", name + ".json").read_bytes(),
                         expected_id=name)


def load_splits(name: str) -> list[Snapshot]:
    parts = [snapshot(k) for k in (SPLITS if name == "all" else (name,))]
    ids = [w.work_id for part in parts for w in part.works]
    if len(ids) != len(set(ids)):
        raise ValueError("work appears in more than one split")
    return parts
