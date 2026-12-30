"""Compile one allocation relation. No citation value enters SQLite.

The connection is read-only at query time. Resource limits prevent accidental
runaway queries, not a complete isolation boundary for adversarial input.
"""
from __future__ import annotations

from contextlib import closing
from fractions import Fraction
import math
import sqlite3

from .contract import Weights
from .data import UNKNOWN, Snapshot

SCHEMA = """
CREATE TABLE works(work_id TEXT PRIMARY KEY) WITHOUT ROWID;
CREATE TABLE byline(
  work_id TEXT NOT NULL, pos INTEGER NOT NULL, PRIMARY KEY(work_id,pos)
) WITHOUT ROWID;
CREATE TABLE affiliations(
  work_id TEXT NOT NULL, pos INTEGER NOT NULL, institution_id TEXT NOT NULL,
  PRIMARY KEY(work_id,pos,institution_id)
) WITHOUT ROWID;
CREATE TABLE topics(
  work_id TEXT NOT NULL, topic_id TEXT NOT NULL, field_id TEXT NOT NULL,
  PRIMARY KEY(work_id,topic_id)
) WITHOUT ROWID;
"""
TABLES = {"works", "byline", "affiliations", "topics"}
COLUMNS = ("work_id", "institution_id", "num", "den")
FUNCTIONS = frozenset("""
    abs coalesce ifnull iif nullif count sum total avg min max
    row_number dense_rank rank first_value last_value lag lead
    lower upper length instr trim ltrim rtrim substr substring
    round typeof sign like glob
""".split())
SQL_BYTES = 16_384
MAX_ROWS = 20_000
VM_STEPS = 8_000_000


class Unsupported(ValueError):
    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


def _authorize(action, arg1, arg2, db, trigger):
    allowed = (
        action == sqlite3.SQLITE_SELECT or
        # SQLite reports a table-level COUNT(*) read with an empty column
        # and, on some releases, no database name.
        (action == sqlite3.SQLITE_READ and arg1 in TABLES and
         (db == "main" or (db is None and arg2 == ""))) or
        (action == sqlite3.SQLITE_FUNCTION and (arg2 or "").lower() in FUNCTIONS)
    )
    return sqlite3.SQLITE_OK if allowed else sqlite3.SQLITE_DENY


def _prepare(connection: sqlite3.Connection, data: Snapshot) -> None:
    connection.executescript("PRAGMA trusted_schema=OFF; PRAGMA temp_store=MEMORY;" + SCHEMA)
    with connection:
        connection.executemany("INSERT INTO works VALUES (?)", ((w.work_id,) for w in data.works))
        connection.executemany("INSERT INTO byline VALUES (?,?)",
                               ((w.work_id, pos) for w in data.works
                                for pos in range(1, len(w.byline) + 1)))
        connection.executemany("INSERT INTO affiliations VALUES (?,?,?)",
                               ((w.work_id, pos, inst) for w in data.works
                                for pos, row in enumerate(w.byline, 1) for inst in row))
        connection.executemany("INSERT INTO topics VALUES (?,?,?)",
                               ((w.work_id, tid, fid) for w in data.works for tid, fid in w.topics))
    connection.execute("PRAGMA query_only=ON")
    if hasattr(connection, "setlimit"):
        limits = {
            "LENGTH": 65_536, "SQL_LENGTH": SQL_BYTES, "COLUMN": 100,
            "EXPR_DEPTH": 100, "COMPOUND_SELECT": 32, "VARIABLE_NUMBER": 0,
            "ATTACHED": 0, "VDBE_OP": 100_000,
        }
        for name, cap in limits.items():
            connection.setlimit(getattr(sqlite3, "SQLITE_LIMIT_" + name), cap)
    connection.set_authorizer(_authorize)


def materialize(data: Snapshot, sql: str) -> Weights:
    """Validate and fold candidate rows once. A missing pair has weight zero."""
    if not isinstance(sql, str) or not sql.strip() or "\x00" in sql:
        raise Unsupported("input", "expected one nonempty SQLite SELECT statement")
    if len(sql.encode("utf-8")) > SQL_BYTES:
        raise Unsupported("limit", f"SQL exceeds {SQL_BYTES} bytes")
    ids = set(data.ids)
    institutions = {i for w in data.works for row in w.byline for i in row} | {UNKNOWN}
    result: Weights = {}
    ticks = 0
    common_denominator = 1

    def stop() -> int:
        nonlocal ticks
        ticks += 1_000
        return int(ticks > VM_STEPS)

    with closing(sqlite3.connect(":memory:", cached_statements=0)) as conn:
        _prepare(conn, data)
        conn.set_progress_handler(stop, 1_000)
        try:
            cursor = conn.execute(sql)
            columns = tuple(field[0] for field in cursor.description or ())
            if columns != COLUMNS:
                raise Unsupported("columns", "expected columns work_id, institution_id, num, den")
            for i, (wid, inst, numerator, denominator) in enumerate(cursor, 1):
                if i > MAX_ROWS:
                    raise Unsupported("limit", f"more than {MAX_ROWS} emitted rows")
                if wid not in ids or inst not in institutions:
                    raise Unsupported("id", f"row {i}: unknown work or institution ID")
                if (type(numerator) is not int or type(denominator) is not int
                        or numerator <= 0 or denominator <= 0):
                    raise Unsupported("weight", f"row {i}: num and den must be positive integers")
                common_denominator = math.lcm(common_denominator, denominator)
                if common_denominator.bit_length() > 4096:
                    raise Unsupported("limit", "common denominator exceeds 4096 bits")
                key = (wid, inst)
                value = result.get(key, Fraction()) + Fraction(numerator, denominator)
                if max(value.numerator.bit_length(), value.denominator.bit_length()) > 2048:
                    raise Unsupported("limit", "combined weight too large")
                result[key] = value
        except (sqlite3.Error, sqlite3.Warning) as exc:
            code = "limit" if ticks > VM_STEPS else "sqlite"
            raise Unsupported(code, str(exc)[:320]) from exc
        except MemoryError as exc:
            raise Unsupported("limit", "SQLite resource limit") from exc
    return result
