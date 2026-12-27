"""Run SQL written by the agent, safely.

Three layers, so one mistake is not enough to cause damage:
1. check_select() refuses anything that is not one SELECT, with a clear message for the agent.
2. The query runs in a read-only transaction with a time limit and a row limit.
3. The database login itself has SELECT permission only.
"""

import os

import psycopg
import sqlglot
from psycopg.rows import dict_row
from sqlglot import exp

MAX_ROWS = 100
TIMEOUT_MS = 3000


class SqlRejected(Exception):
    """The query was refused or failed. The message is safe to show to the agent."""


def fetch(query: str, params: dict | None = None) -> list[dict]:
    """Run one of our own queries with the read-only login."""
    with psycopg.connect(os.environ["READONLY_DATABASE_URL"], row_factory=dict_row) as conn:
        conn.read_only = True
        return conn.execute(query, params).fetchall()


def check_select(query: str):
    try:
        statements = [s for s in sqlglot.parse(query, dialect="postgres") if s]
    except sqlglot.errors.SqlglotError as error:
        raise SqlRejected(f"Could not read this SQL: {error}") from error
    if len(statements) != 1:
        raise SqlRejected("Send exactly one SQL statement.")
    statement = statements[0]
    writes = (exp.Insert, exp.Update, exp.Delete, exp.Merge, exp.Into, exp.Lock)
    if not isinstance(statement, exp.Query) or statement.find(*writes):
        raise SqlRejected("Only SELECT is allowed. This tool cannot change data.")


def run_select(query: str) -> tuple[list[str], list[tuple], bool]:
    """Return column names, at most MAX_ROWS rows, and whether more rows were cut off."""
    check_select(query)
    try:
        with psycopg.connect(os.environ["READONLY_DATABASE_URL"]) as conn:
            conn.read_only = True
            conn.execute(f"SET LOCAL statement_timeout = {TIMEOUT_MS}")
            # A named cursor stays on the database side, so a huge result is never loaded here.
            with conn.cursor(name="agent_query") as cursor:
                cursor.execute(query)
                rows = cursor.fetchmany(MAX_ROWS + 1)
                columns = [column.name for column in cursor.description]
    except psycopg.errors.QueryCanceled as error:
        raise SqlRejected(f"The query took longer than {TIMEOUT_MS // 1000} seconds. Make it simpler.") from error
    except psycopg.Error as error:
        raise SqlRejected(f"Database error: {error.diag.message_primary or 'query failed'}") from error
    return columns, rows[:MAX_ROWS], len(rows) > MAX_ROWS
