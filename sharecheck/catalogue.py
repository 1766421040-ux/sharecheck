"""Hand-authored SQL controls. Keep separate from any model-generated rows."""
from __future__ import annotations

from .data import POLICIES, Candidate

_LINKS = """SELECT w.work_id, COALESCE(b.pos, 0) AS pos,
       COALESCE(a.institution_id, '__UNKNOWN__') AS institution_id
FROM works AS w
LEFT JOIN byline AS b ON b.work_id = w.work_id
LEFT JOIN affiliations AS a ON a.work_id = b.work_id AND a.pos = b.pos"""
_UNIQUE = "SELECT DISTINCT work_id, institution_id FROM links"


def _sql(body, links=_LINKS):
    return f"WITH links AS (\n{links}\n)\n{body}"


def canonical(policy: str, links: str = _LINKS) -> str:
    if policy == "full":
        return _sql("SELECT DISTINCT work_id, institution_id, 1 AS num, 1 AS den FROM links", links)
    if policy == "equal":
        return _sql("SELECT work_id, institution_id, 1 AS num,\n"
                    "       COUNT(*) OVER (PARTITION BY work_id) AS den\n"
                    f"FROM ({_UNIQUE})", links)
    if policy == "author":
        return _sql("SELECT a.work_id, a.institution_id, 1 AS num,\n"
                    "       b.n * COUNT(*) OVER (PARTITION BY a.work_id, a.pos) AS den\n"
                    "FROM links AS a JOIN (SELECT work_id, COUNT(DISTINCT pos) AS n\n"
                    "                      FROM links GROUP BY work_id) AS b\n"
                    "ON b.work_id = a.work_id", links)
    if policy == "link":
        return _sql("SELECT work_id, institution_id, 1 AS num,\n"
                    "       COUNT(*) OVER (PARTITION BY work_id) AS den FROM links", links)
    raise ValueError("unsupported policy")


def hand() -> list[Candidate]:
    candidates = [Candidate(f"want_{p}.use_{q}", p, canonical(q)) for p in POLICIES for q in POLICIES]
    candidates.extend([
        Candidate("raw_pairs", "full", _sql(
            "SELECT work_id, institution_id, 1 AS num, 1 AS den FROM links")),
        Candidate("topic_join", "full", _sql(
            "SELECT a.work_id, a.institution_id, 1 AS num, 1 AS den\n"
            f"FROM ({_UNIQUE}) a JOIN topics t ON t.work_id = a.work_id")),
        Candidate("drop_unknown", "full",
                  "SELECT DISTINCT work_id, institution_id, 1 AS num, 1 AS den FROM affiliations"),
        Candidate("inner_author", "author", canonical(
            "author", "SELECT work_id, pos, institution_id FROM affiliations")),
        Candidate("no_empty", "author", canonical(
            "author", _LINKS.replace("LEFT JOIN byline", "JOIN byline"))),
        Candidate("first_author", "author", _sql(
            "SELECT work_id, institution_id, 1 AS num,\n"
            "       COUNT(*) OVER (PARTITION BY work_id) AS den FROM links WHERE pos <= 1")),
        Candidate("weighted_topic", "equal", _sql(
            "SELECT a.work_id, a.institution_id, 1 AS num, a.n AS den\n"
            "FROM (SELECT work_id, institution_id, COUNT(*) OVER (PARTITION BY work_id) AS n\n"
            f"      FROM ({_UNIQUE})) a JOIN topics t ON t.work_id = a.work_id")),
        Candidate("min_id", "equal", _sql(
            "SELECT work_id, MIN(institution_id) AS institution_id, 1 AS num, 1 AS den\n"
            "FROM links GROUP BY work_id")),
    ])
    return candidates


def stress() -> list[Candidate]:
    """Known dev-only injections. Never include these in held-out scores."""
    return [
        Candidate("swap_same_count", "equal", _sql(
            "SELECT CASE work_id\n"
            "         WHEN 'W4398205655' THEN 'W4393454990'\n"
            "         WHEN 'W4393454990' THEN 'W4398205655'\n"
            "         ELSE work_id END AS work_id, institution_id, 1 AS num,\n"
            "       COUNT(*) OVER (PARTITION BY work_id) AS den\n"
            f"FROM ({_UNIQUE})")),
        Candidate("lose_zero", "full", _sql(
            "SELECT DISTINCT work_id, institution_id, 1 AS num, 1 AS den\n"
            "FROM links WHERE work_id <> 'W4410456934'")),
    ]
