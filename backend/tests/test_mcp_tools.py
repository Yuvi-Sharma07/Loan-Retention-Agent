"""Call every tool through a real MCP client, connected to the server in memory."""

import os

import psycopg
import pytest
from mcp import Client

from backend.mcp_server import sql_guard
from backend.mcp_server.metrics import METRICS
from backend.mcp_server.server import mcp

pytestmark = [pytest.mark.anyio, pytest.mark.usefixtures("trained")]


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def clean_actions(tools_db):
    yield
    with psycopg.connect(tools_db) as admin:
        admin.execute("DELETE FROM actions")
        admin.execute("DELETE FROM audit_logs")


async def call(tool, **arguments):
    async with Client(mcp) as client:
        result = await client.call_tool(tool, arguments)
    return result.content[0].text if result.is_error else result.structured_content


def one(url, query):
    with psycopg.connect(url) as conn:
        return conn.execute(query).fetchone()


async def test_the_server_offers_exactly_these_tools():
    async with Client(mcp) as client:
        tools = (await client.list_tools()).tools
    assert {t.name for t in tools} == {"get_schema", "get_metric_definition", "run_sql", "get_customer_profile", "score_churn_risk", "propose_offer"}
    assert all(t.description and t.input_schema and t.output_schema for t in tools)


# ---------- get_schema and get_metric_definition ----------

async def test_schema_shows_only_tables_the_agent_may_read():
    schema = await call("get_schema")
    assert schema["tables"].keys() == {"customers", "loans", "repayments", "support_tickets", "offers", "actions"}
    status = next(c for c in schema["tables"]["loans"] if c["name"] == "status")
    assert "churn" in status["note"]


async def test_every_metric_has_sql_that_runs():
    for name in METRICS:
        metric = await call("get_metric_definition", name=name)
        assert (await call("run_sql", query=metric["example_sql"]))["rows"]


async def test_churn_rate_sql_matches_the_ground_truth(data):
    result = await call("run_sql", query=METRICS["churn_rate"][1])
    assert result["rows"] == [[round(100 * sum(r["churned"] for r in data.churn) / len(data.churn), 2)]]


async def test_unknown_metric_is_refused():
    assert "Input should be" in await call("get_metric_definition", name="profit")


# ---------- run_sql ----------

async def test_run_sql_returns_rows_and_says_when_rows_are_cut_off():
    small = await call("run_sql", query="SELECT offer_id, name FROM offers ORDER BY offer_id LIMIT 1;")
    assert small == {"columns": ["offer_id", "name"], "rows": [[1, "Rate cut 0.5 points"]], "more_rows_exist": False}
    large = await call("run_sql", query="SELECT * FROM repayments")
    assert len(large["rows"]) == 100 and large["more_rows_exist"]


@pytest.mark.parametrize("query, message", [
    ("DELETE FROM customers", "Only SELECT"),
    ("DROP TABLE customers", "Only SELECT"),
    ("UPDATE actions SET status = 'approved'", "Only SELECT"),
    ("SELECT 1; DELETE FROM customers", "exactly one"),
    ("WITH gone AS (DELETE FROM customers RETURNING *) SELECT * FROM gone", "Only SELECT"),
    ("SELECT * INTO copied FROM customers", "Only SELECT"),
    ("SELECT * FROM customers FOR UPDATE", "Only SELECT"),
    ("SET ROLE postgres", "Only SELECT"),
    ("SELEC name FRM customers", "Could not read|Only SELECT"),
    ("-- nothing here", "exactly one"),
    ("SELECT no_such_column FROM customers", "no_such_column"),
    ("SELECT * FROM audit_logs", "permission denied"),
    ("SELECT pg_read_file('/etc/passwd')", "permission denied"),
    ("", "at least 1 character"),
])
async def test_run_sql_refuses_bad_queries(query, message):
    error = await call("run_sql", query=query)
    assert isinstance(error, str) and any(part in error for part in message.split("|")), error


async def test_run_sql_stops_slow_queries(monkeypatch):
    monkeypatch.setattr(sql_guard, "TIMEOUT_MS", 200)
    assert "took longer" in await call("run_sql", query="SELECT pg_sleep(5)")


@pytest.mark.parametrize("statement", [
    "DELETE FROM customers", "INSERT INTO audit_logs (actor, event) VALUES ('x', 'x')", "UPDATE actions SET status = 'approved'", "CREATE TABLE x (id int)"])
async def test_read_only_login_cannot_write_even_without_the_guard(statement):
    with psycopg.connect(os.environ["READONLY_DATABASE_URL"]) as conn, pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute(statement)


# ---------- get_customer_profile ----------

async def test_profile_has_the_facts_but_not_phone_or_email(cleaned):
    profile = await call("get_customer_profile", customer_id=1)
    expected = next(r for r in cleaned[0]["customers"] if r["customer_id"] == "1")
    assert profile["customer"]["full_name"] == expected["full_name"]
    assert not {"phone", "email"} & profile["customer"].keys()
    assert len(profile["loans"]) == sum(r["customer_id"] == "1" for r in cleaned[0]["loans"])


async def test_profile_shows_an_open_complaint(cleaned):
    tickets = cleaned[0]["support_tickets"]
    with_complaint = {int(t["customer_id"]) for t in tickets if t["status"] == "open" and t["category"] in ("complaint", "unknown")}
    without = next(int(t["customer_id"]) for t in tickets if int(t["customer_id"]) not in with_complaint)
    assert (await call("get_customer_profile", customer_id=min(with_complaint)))["has_open_complaint"] is True
    assert (await call("get_customer_profile", customer_id=without))["has_open_complaint"] is False


@pytest.mark.parametrize("customer_id, message", [(999_999, "does not exist"), (-5, "greater than or equal to 1"), ("abc", "valid integer"), (None, "valid integer")])
async def test_profile_refuses_bad_ids(customer_id, message):
    assert message in await call("get_customer_profile", customer_id=customer_id)


# ---------- score_churn_risk ----------

async def test_riskiest_customers_come_first_with_reasons():
    scores = (await call("score_churn_risk", top_n=5))["scores"]
    chances = [s["churn_probability"] for s in scores]
    assert len(scores) == 5 and chances == sorted(chances, reverse=True)
    assert all(len(s["main_factors"]) == 3 for s in scores)


async def test_customers_without_an_active_loan_are_listed_not_guessed(data):
    gone = next(int(r["customer_id"]) for r in data.churn if r["churned"])
    active = next(int(r["customer_id"]) for r in data.churn if not r["churned"])
    result = await call("score_churn_risk", customer_ids=[active, gone, 999_999])
    assert [s["customer_id"] for s in result["scores"]] == [active]
    assert result["not_scored"] == [gone, 999_999]


@pytest.mark.parametrize("arguments, message", [({"top_n": 0}, "greater than or equal to 1"), ({"top_n": 5000}, "less than or equal to 50"), ({"customer_ids": list(range(1, 60))}, "at most 50")])
async def test_scoring_refuses_bad_inputs(arguments, message):
    assert message in await call("score_churn_risk", **arguments)


# ---------- propose_offer ----------

REASON = "Pays above the market rate"


@pytest.fixture
def active_customer(data):
    return next(int(r["customer_id"]) for r in data.churn if not r["churned"])


async def test_proposal_is_saved_as_pending_with_the_right_cost(clean_actions, tools_db, active_customer):
    action = await call("propose_offer", run_id="t1", customer_id=active_customer, offer_id=2, reason=REASON)
    principal = one(tools_db, f"SELECT principal FROM loans WHERE customer_id = {active_customer} AND status = 'active'")[0]
    assert action["cost"] == round(float(principal) / 100, 2)  # 1 point of the principal
    assert one(tools_db, "SELECT status, decided_at, executed_at, outcome FROM actions") == ("pending", None, None, None)
    assert one(tools_db, "SELECT actor, event FROM audit_logs") == ("agent", "offer_proposed")


async def test_repeating_a_proposal_does_not_create_a_second_action(clean_actions, tools_db, active_customer):
    first = await call("propose_offer", run_id="t1", customer_id=active_customer, offer_id=1, reason=REASON)
    again = await call("propose_offer", run_id="t1", customer_id=active_customer, offer_id=1, reason=REASON)
    assert (first["already_existed"], again["already_existed"]) == (False, True)
    assert first["action_id"] == again["action_id"]
    assert "Only one offer" in await call("propose_offer", run_id="t1", customer_id=active_customer, offer_id=2, reason=REASON)
    assert one(tools_db, "SELECT (SELECT count(*) FROM actions), (SELECT count(*) FROM audit_logs)") == (1, 1)


async def test_bad_proposals_save_nothing(tools_db, active_customer, data):
    gone = next(int(r["customer_id"]) for r in data.churn if r["churned"])
    good = {"run_id": "t1", "customer_id": active_customer, "offer_id": 1, "reason": REASON}
    for change, message in [
        ({"customer_id": gone}, "no active loan"),
        ({"customer_id": 999_999}, "no active loan"),
        ({"offer_id": 99}, "does not exist"),
        ({"offer_id": 0}, "greater than or equal to 1"),
        ({"reason": "ok"}, "at least 10 characters"),
        ({"run_id": "x'; DROP TABLE actions"}, "should match pattern"),
    ]:
        assert message in await call("propose_offer", **{**good, **change})
    assert one(tools_db, "SELECT count(*) FROM actions") == (0,)


@pytest.mark.parametrize("statement", ["UPDATE actions SET status = 'approved'", "DELETE FROM actions", "UPDATE loans SET interest_rate = 1", "SELECT * FROM support_tickets"])
async def test_proposer_login_cannot_approve_or_change_anything(statement):
    with psycopg.connect(os.environ["PROPOSER_DATABASE_URL"]) as conn, pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute(statement)
