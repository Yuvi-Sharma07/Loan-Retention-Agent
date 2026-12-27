"""Generate, clean and load the data: python -m backend.data.load

WARNING: this resets the database in DATABASE_URL. With --if-empty it does nothing when data is already there.
"""

import json
import os
import sys
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict

from backend.data.clean import clean
from backend.data.generate import generate, write_csv

SCHEMA = Path(__file__).with_name("schema.sql")
OUTPUT = Path("data")


def load_tables(conn: psycopg.Connection, tables: dict[str, list[dict]]):
    """Create the schema and copy the rows in. All or nothing: one error undoes everything."""
    with conn.transaction():
        conn.execute(SCHEMA.read_text())
        for table in ("customers", "loans", "repayments", "support_tickets"):  # parents before children
            rows = tables[table]
            columns = sql.SQL(", ").join(map(sql.Identifier, rows[0]))
            with conn.cursor().copy(sql.SQL("COPY {} ({}) FROM STDIN").format(sql.Identifier(table), columns)) as copy:
                for row in rows:
                    copy.write_row([value or None for value in row.values()])


def create_roles(conn: psycopg.Connection):
    """Create the two limited logins the MCP server uses. Neither can approve, change or delete anything."""
    for url_name, grants in [
        ("READONLY_DATABASE_URL", ["GRANT SELECT ON customers, loans, repayments, support_tickets, offers, actions TO {}"]),
        ("PROPOSER_DATABASE_URL", ["GRANT SELECT ON customers, loans, offers, actions TO {}", "GRANT INSERT ON actions, audit_logs TO {}"]),
    ]:
        login = conninfo_to_dict(os.environ[url_name])
        role = sql.Identifier(login["user"])
        exists = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", [login["user"]]).fetchone()
        verb = sql.SQL("ALTER" if exists else "CREATE")
        conn.execute(sql.SQL("{} ROLE {} LOGIN PASSWORD {}").format(verb, role, sql.Literal(login["password"])))
        for grant in grants:
            conn.execute(sql.SQL(grant).format(role))


def already_loaded() -> bool:
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        return conn.execute("SELECT to_regclass('customers') IS NOT NULL").fetchone()[0]


def main():
    load_dotenv()
    if "--if-empty" in sys.argv and already_loaded():
        print("The data is already loaded.")
        return
    data = generate()
    tables, report = clean(data.raw)

    for table, rows in data.raw.items():
        write_csv(OUTPUT / "raw" / f"{table}.csv", rows)
    write_csv(OUTPUT / "ground_truth" / "churn.csv", data.churn)
    write_csv(OUTPUT / "ground_truth" / "injected_issues.csv", data.issues)
    write_csv(OUTPUT / "reports" / "cleaning_changes.csv", report.changes)
    (OUTPUT / "reports" / "cleaning_summary.json").write_text(json.dumps(report.summary(), indent=2))

    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        load_tables(conn, tables)
        create_roles(conn)

    print("Loaded synthetic data:")
    for table, rows in tables.items():
        print(f"  {table:16} {len(data.raw[table]):>7} raw rows -> {len(rows):>7} clean rows")
    churned = sum(row["churned"] for row in data.churn)
    print(f"  churned customers: {churned} of {len(data.churn)} ({churned / len(data.churn):.1%})")
    print(f"Cleaning made or flagged {len(report.changes)} items:")
    for issue, count in report.summary().items():
        print(f"  {issue:45} {count:>6}")


if __name__ == "__main__":
    main()
