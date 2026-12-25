"""Copy db/app.sqlite into Postgres, replacing the tables in one transaction.

Run: DB_BACKEND=postgres python -m contract_checker.migrate_to_postgres
Build and index the SQLite file first. Anything written only to Postgres in these tables is lost.
"""
import sqlite3
from contextlib import closing

from contract_checker.database import DB, connect_postgres
from contract_checker.observability import event, span

TABLES = ("documents", "pages", "contract_chunks", "amendments", "rates", "invoices", "invoice_lines")
TYPES = {"TEXT": "text", "INTEGER": "bigint", "REAL": "double precision", "BLOB": "bytea"}
INDEXES = (
    "CREATE INDEX ON contract_chunks (doc_id)",
    "CREATE INDEX ON contract_chunks USING gin (to_tsvector('english', text))",
    "CREATE INDEX ON rates (contract_id, item_code)",
    "CREATE INDEX ON invoices (seller, buyer, invoice_date)",
)


def migrate() -> dict[str, int]:
    counts = {}
    with span("migration"), closing(sqlite3.connect(f"file:{DB}?mode=ro", uri=True)) as source, \
            connect_postgres() as target:  # commits at the end, rolls back on any error
        for table in TABLES:
            columns = source.execute(f"PRAGMA table_info({table})").fetchall()  # id, name, type, notnull, default, pk
            if not columns:
                raise RuntimeError(f"{table} is missing in {DB}; build and index the database first")
            definition = [f'"{c[1]}" {TYPES[c[2].upper()]}{" NOT NULL" if c[3] else ""}' for c in columns]
            key = [c[1] for c in sorted(columns, key=lambda c: c[5]) if c[5]]
            if key:
                definition.append(f"PRIMARY KEY ({', '.join(key)})")
            target.execute(f"DROP TABLE IF EXISTS {table}")
            target.execute(f"CREATE TABLE {table} ({', '.join(definition)})")
            rows = source.execute(f"SELECT * FROM {table}").fetchall()
            marks = ", ".join(["%s"] * len(columns))
            with target.cursor() as cursor:
                cursor.executemany(f"INSERT INTO {table} VALUES ({marks})", rows)
            counts[table] = len(rows)
            event("migration.table", table=table, rows=len(rows))
        for statement in INDEXES:
            target.execute(statement)
    return counts


if __name__ == "__main__":
    print(migrate())
