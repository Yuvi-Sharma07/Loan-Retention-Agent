"""Generate, clean and load the data: python -m backend.data.load

WARNING: this resets the database in DATABASE_URL.
"""

import json
import os
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from psycopg import sql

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


def main():
    load_dotenv()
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
