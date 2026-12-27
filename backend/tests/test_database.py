import psycopg
import pytest


def test_all_clean_rows_are_loaded(db, cleaned):
    for table, rows in cleaned[0].items():
        assert db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == len(rows)


def test_churn_in_the_database_equals_the_ground_truth(db, data):
    in_db = {str(row[0]) for row in db.execute("SELECT customer_id FROM loans WHERE status = 'refinanced'")}
    assert in_db == {r["customer_id"] for r in data.churn if r["churned"]}


def test_the_answer_key_is_not_in_the_database(db):
    columns = {row[0] for row in db.execute("SELECT column_name FROM information_schema.columns WHERE table_schema = 'public'")}
    assert not columns & {"churned", "probability_at_cutoff", "probability_today"}


ACTION = """INSERT INTO actions (run_id, customer_id, loan_id, offer_id, cost, reason, idempotency_key)
            SELECT 'test', customer_id, loan_id, 1, 100, 'test', %s FROM loans LIMIT 1 RETURNING status"""


def test_new_action_is_pending_and_the_same_key_is_refused(db):
    assert db.execute(ACTION, ["key-1"]).fetchone()[0] == "pending"
    with pytest.raises(psycopg.errors.UniqueViolation):
        db.execute(ACTION, ["key-1"])


@pytest.mark.parametrize("statement, error", [
    ("UPDATE customers SET credit_score = 999 WHERE customer_id = 1", psycopg.errors.CheckViolation),
    ("UPDATE loans SET customer_id = 999999 WHERE loan_id = 1", psycopg.errors.ForeignKeyViolation),
    ("UPDATE loans SET status = 'active', closed_on = '2026-01-01' WHERE loan_id = 1", psycopg.errors.CheckViolation),
])
def test_database_refuses_bad_values(db, statement, error):
    with pytest.raises(error):
        db.execute(statement)
