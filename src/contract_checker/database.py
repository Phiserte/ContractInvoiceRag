"""The one place that knows which database is in use.

DB_BACKEND=sqlite (default)  local file db/app.sqlite
DB_BACKEND=postgres          DATABASE_URL, or the standard PGHOST/PGUSER/PGPASSWORD/PGDATABASE variables
Write SQL with ? placeholders (and no literal ? or % in the statement); it works on both.
"""
import os
import sqlite3
from contextlib import closing
from pathlib import Path

# SQLITE_PATH points at another file, such as the evaluation database. It is read once, at import.
DB = Path(os.getenv("SQLITE_PATH") or Path(__file__).resolve().parents[2] / "db" / "app.sqlite")


def is_postgres() -> bool:
    backend = os.getenv("DB_BACKEND") or "sqlite"
    if backend not in ("sqlite", "postgres"):
        raise ValueError(f"unknown DB_BACKEND: {backend!r}")
    return backend == "postgres"


def connect_postgres():
    import psycopg
    from psycopg.rows import dict_row
    return psycopg.connect(os.getenv("DATABASE_URL", ""), row_factory=dict_row, connect_timeout=10)


def query(sql: str, params=(), db_path: Path = DB) -> list[dict]:
    """Run one read-only statement and return rows as dicts."""
    if is_postgres():
        with connect_postgres() as con:
            con.read_only = True
            return con.execute(sql.replace("?", "%s"), params).fetchall()
    with closing(sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)) as con:
        con.row_factory = sqlite3.Row
        return [dict(r) for r in con.execute(sql, params)]


def write(statements: list[tuple[str, tuple]], db_path: Path = DB):
    """Run several statements in one transaction: all are applied, or none."""
    if is_postgres():
        with connect_postgres() as con:  # commits at the end, rolls back on any error
            for sql, params in statements:
                con.execute(sql.replace("?", "%s"), params)
        return
    with closing(sqlite3.connect(db_path)) as con, con:
        for sql, params in statements:
            con.execute(sql, params)
