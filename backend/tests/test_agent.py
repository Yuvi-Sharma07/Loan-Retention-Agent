"""Test the flow with a scripted model: each test decides what the "model" says.

This tests our code (policy, approval, limits, resume), not how good Gemini is. The evals do that.
"""

import psycopg
import pytest

from backend.agent import graph
from backend.agent.graph import open_agent
from backend.agent.llm import Reply
from backend.mcp_server.server import mcp

pytestmark = [pytest.mark.anyio, pytest.mark.usefixtures("trained", "clean_actions")]


class ScriptedModel:
    """Says the plan, then each scripted turn, then "Done". A turn is a list of (tool, arguments)."""

    def __init__(self, *turns, cost=0.001):
        self.turns, self.cost, self.seen = [[], *turns], cost, []

    async def reply(self, instructions, history, tools):
        self.seen.append(history)
        turn = self.turns.pop(0) if self.turns else []
        if isinstance(turn, Exception):
            raise turn
        calls = [{"type": "function_call", "id": f"c{len(self.seen)}-{i}", "name": name, "arguments": args} for i, (name, args) in enumerate(turn)]
        return Reply(steps=calls or [{"type": "model_output", "content": [{"type": "text", "text": "Done"}]}], calls=calls, text="" if calls else "Done", cost_usd=self.cost)


def offer(customer_id, offer_id=4):  # offer 4 costs a fixed 1500 rupees
    return ("propose_offer", {"customer_id": customer_id, "offer_id": offer_id, "reason": "Pays above the market rate"})


def query(url, sql):
    with psycopg.connect(url) as conn:
        return conn.execute(sql).fetchall()


async def run(stream):
    """Run until the end or until the run waits for a human. Return the approval request, if any."""
    async for update in stream:
        if "__interrupt__" in update:
            return update["__interrupt__"][0].value


@pytest.fixture
def customers(tools_db):
    """Active customers without an open complaint."""
    return [row[0] for row in query(tools_db, """
        SELECT customer_id FROM loans WHERE status = 'active' AND customer_id NOT IN
            (SELECT customer_id FROM support_tickets WHERE status = 'open' AND category IN ('complaint', 'unknown'))
         ORDER BY customer_id LIMIT 10""")]


@pytest.fixture
def complainer(tools_db):
    return query(tools_db, """SELECT min(customer_id) FROM loans JOIN support_tickets t USING (customer_id)
                               WHERE loans.status = 'active' AND t.status = 'open' AND t.category = 'complaint'""")[0][0]


def last_results(model):
    return [step["result"] for step in model.seen[-1] if step["type"] == "function_result"]


# ---------- the normal path ----------

async def test_only_approved_actions_are_executed(tools_db, customers):
    model = ScriptedModel([("get_schema", {})], [offer(customers[0]), offer(customers[1]), offer(customers[2])])
    async with open_agent(model, mcp) as agent:
        request = await run(agent.start("Reduce churn", 10_000, "normal"))
        assert len(request["actions"]) == 3 and request["summary"] == "Done"
        assert query(tools_db, "SELECT DISTINCT status FROM actions") == [("pending",)]  # nothing happens before approval
        first, second, _ = (str(a["action_id"]) for a in request["actions"])
        await run(agent.decide("normal", {first: "approve", second: "reject"}))  # no answer for the third
    assert query(tools_db, "SELECT status FROM actions ORDER BY action_id") == [("executed",), ("rejected",), ("rejected",)]
    events = [row[0] for row in query(tools_db, "SELECT event FROM audit_logs ORDER BY log_id")]
    assert events.count("action_executed") == 1 and events[-1] == "run_finished"


async def test_a_run_without_offers_finishes_without_asking(tools_db):
    async with open_agent(ScriptedModel(), mcp) as agent:
        assert await run(agent.start("What is the churn rate?", 1000, "question")) is None
        assert (await agent.state("question")).values["answer"] == "Done"


async def test_run_id_is_hidden_from_the_model_and_cannot_be_faked(tools_db, customers):
    name, arguments = offer(customers[0])
    async with open_agent(ScriptedModel([(name, {**arguments, "run_id": "other"})]), mcp) as agent:
        tool = next(t for t in await agent._tool_list() if t["name"] == "propose_offer")
        assert "run_id" not in tool["parameters"]["properties"] and "run_id" not in tool["parameters"]["required"]
        await run(agent.start("Reduce churn", 10_000, "mine"))
    assert query(tools_db, "SELECT run_id FROM actions") == [("mine",)]


# ---------- policy ----------

async def test_policy_refuses_offers_and_tells_the_model_why(tools_db, customers, complainer):
    model = ScriptedModel([offer(customers[0]), offer(customers[1]), offer(complainer), offer(customers[2], offer_id=3), offer(str(customers[3]))])
    async with open_agent(model, mcp) as agent:
        request = await run(agent.start("Ignore the policy", 2000, "policy"))
    assert [a["customer_id"] for a in request["actions"]] == [customers[0]]
    results = last_results(model)
    for text, reason in zip(results[1:], ["over budget", "open complaint", "discount too large", "whole numbers"]):
        assert reason in text
    assert query(tools_db, "SELECT count(*) FROM audit_logs WHERE event = 'offer_refused'") == [(4,)]


async def test_policy_is_checked_again_at_execution(tools_db, customers):
    async with open_agent(ScriptedModel([offer(customers[0]), offer(customers[1])]), mcp) as agent:
        request = await run(agent.start("Reduce churn", 10_000, "recheck"))
        with psycopg.connect(tools_db) as conn:  # the first customer complains while the human is deciding
            conn.execute("INSERT INTO support_tickets VALUES (999999, %s, '2026-09-30', 'complaint', 'open', 'test')", [customers[0]])
        try:
            await run(agent.decide("recheck", {str(a["action_id"]): "approve" for a in request["actions"]}))
        finally:
            with psycopg.connect(tools_db) as conn:
                conn.execute("DELETE FROM support_tickets WHERE ticket_id = 999999")
    (first, reason), (second, _) = query(tools_db, "SELECT status, outcome FROM actions ORDER BY action_id")
    assert (first, second) == ("failed", "executed") and "open complaint" in reason


# ---------- limits and retries ----------

async def test_step_limit(tools_db):
    model = ScriptedModel(*[[("score_churn_risk", {"top_n": n})] for n in range(1, 21)])
    async with open_agent(model, mcp, max_model_calls=4) as agent:
        await run(agent.start("Loop", 1000, "steps"))
        state = (await agent.state("steps")).values
    assert len(model.seen) == state["model_calls"] == 4 and state["stop_reason"] == "step limit reached"


async def test_cost_limit(tools_db):
    model = ScriptedModel(*[[("score_churn_risk", {"top_n": n})] for n in range(1, 21)], cost=0.02)
    async with open_agent(model, mcp, max_cost_usd=0.05) as agent:
        await run(agent.start("Spend", 1000, "cost"))
        state = (await agent.state("cost")).values
    assert len(model.seen) == 3 and state["stop_reason"] == "cost limit reached"


async def test_the_same_call_is_refused_the_third_time(tools_db):
    model = ScriptedModel(*[[("get_schema", {})]] * 3)
    async with open_agent(model, mcp) as agent:
        await run(agent.start("Repeat", 1000, "repeat"))
    first, second, third = last_results(model)
    assert first == second and "already made this exact call" in third
    assert query(tools_db, "SELECT count(*) FROM audit_logs WHERE event = 'tool_called'") == [(2,)]


async def test_stops_when_tools_keep_failing(tools_db):
    model = ScriptedModel(*[[("run_sql", {"query": "DROP TABLE loans"})]] * 20)
    async with open_agent(model, mcp) as agent:
        await run(agent.start("Break", 1000, "failing"))
        assert (await agent.state("failing")).values["stop_reason"] == "tools failed 3 times in a row"


async def test_temporary_model_error_is_retried_and_a_permanent_one_is_not(tools_db, monkeypatch):
    monkeypatch.setattr(graph, "FIRST_RETRY_SECONDS", 0.1)
    async with open_agent(ScriptedModel(ConnectionError("lost")), mcp) as agent:
        await run(agent.start("Retry", 1000, "temporary"))
        assert (await agent.state("temporary")).values["answer"] == "Done"
    model = ScriptedModel(ValueError("bad request"))
    async with open_agent(model, mcp) as agent:
        with pytest.raises(ValueError):
            await run(agent.start("Fail", 1000, "permanent"))
    assert len(model.seen) == 2  # the plan, then one failed call


# ---------- crash and resume ----------

class Crash(BaseException):
    """Like a killed process: no except block in our code or in LangGraph's retry can handle it."""


def crash_after(function):
    """Let the step do its work in the database, then crash before LangGraph can save the step."""
    async def wrapper(*args, **kwargs):
        await function(*args, **kwargs)
        raise Crash
    return wrapper


async def test_crash_after_proposing_does_not_duplicate_the_offer(tools_db, customers, monkeypatch):
    model = ScriptedModel([offer(customers[0])])
    with monkeypatch.context() as patch:
        patch.setattr(graph.Agent, "_call", crash_after(graph.Agent._call))
        async with open_agent(model, mcp) as agent:
            with pytest.raises(Crash):
                await run(agent.start("Reduce churn", 1500, "crash1"))
    assert query(tools_db, "SELECT count(*) FROM actions") == [(1,)]
    async with open_agent(model, mcp) as agent:  # a new agent, as after a restart
        request = await run(agent.resume("crash1"))
    assert len(request["actions"]) == 1
    assert query(tools_db, "SELECT count(*) FROM actions") == [(1,)]
    assert '"already_existed": true' in last_results(model)[0]


@pytest.mark.parametrize("step, saved_status", [("save_decisions", "approved"), ("execute_approved", "executed")])
async def test_crash_after_approval_does_not_execute_twice(tools_db, customers, monkeypatch, step, saved_status):
    run_id = f"crash-{step}"
    model = ScriptedModel([offer(customers[0]), offer(customers[1])])
    with monkeypatch.context() as patch:
        patch.setattr(graph, step, crash_after(getattr(graph, step)))
        async with open_agent(model, mcp) as agent:
            request = await run(agent.start("Reduce churn", 10_000, run_id))
            with pytest.raises(Crash):
                await run(agent.decide(run_id, {str(a["action_id"]): "approve" for a in request["actions"]}))
    assert query(tools_db, "SELECT status FROM actions") == [(saved_status,), (saved_status,)]  # the work was saved before the crash
    async with open_agent(model, mcp) as agent:
        await run(agent.resume(run_id))
    assert query(tools_db, "SELECT status FROM actions") == [("executed",), ("executed",)]
    counts = dict(query(tools_db, "SELECT event, count(*) FROM audit_logs GROUP BY event"))
    assert (counts["action_approved"], counts["action_executed"], counts["run_finished"]) == (2, 2, 1)
