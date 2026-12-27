"""Save the human's decisions and carry out approved actions. Nothing real is ever sent.

Every function here is safe to run twice, because a crashed run repeats its last step.
"""

from psycopg import AsyncConnection
from psycopg.types.json import Jsonb

from backend.agent.policy import load_facts, violations


async def audit(conn: AsyncConnection, run_id: str, actor: str, event: str, detail: dict):
    await conn.execute("INSERT INTO audit_logs (run_id, actor, event, detail) VALUES (%s, %s, %s, %s)", [run_id, actor, event, Jsonb(detail)])


async def save_decisions(conn: AsyncConnection, run_id: str, decisions: dict[str, str]):
    """Only the exact word "approve" approves. Anything else, or no answer, is a rejection."""
    async with conn.transaction():
        pending = await (await conn.execute("SELECT action_id FROM actions WHERE run_id = %s AND status = 'pending' ORDER BY action_id FOR UPDATE", [run_id])).fetchall()
        for (action_id,) in pending:
            status = "approved" if decisions.get(str(action_id)) == "approve" else "rejected"
            await conn.execute("UPDATE actions SET status = %s, decided_at = now() WHERE action_id = %s", [status, action_id])
            await audit(conn, run_id, "human", f"action_{status}", {"action_id": action_id})


async def execute_approved(conn: AsyncConnection, run_id: str, budget: float):
    """Execute each approved action once. The status change and its audit line are saved together or not at all."""
    approved = await (await conn.execute("SELECT action_id FROM actions WHERE run_id = %s AND status = 'approved' ORDER BY action_id", [run_id])).fetchall()
    for (action_id,) in approved:
        async with conn.transaction():
            # Lock the row and look again: another process may have executed it a moment ago.
            row = await (await conn.execute(
                "SELECT customer_id, offer_id FROM actions WHERE action_id = %s AND status = 'approved' FOR UPDATE", [action_id])).fetchone()
            if row is None:
                continue
            facts = await load_facts(conn, run_id, *row)  # things may have changed while a human was deciding
            broken = violations(facts, budget) if facts else ["the customer no longer has an active loan"]
            if broken:
                status, outcome = "failed", "Not executed: " + "; ".join(broken)
            else:
                status, outcome = "executed", "Simulated: offer recorded, no message was sent"
            await conn.execute("UPDATE actions SET status = %s, outcome = %s, executed_at = CASE WHEN %s = 'executed' THEN now() END WHERE action_id = %s", [status, outcome, status, action_id])
            await audit(conn, run_id, "system", f"action_{status}", {"action_id": action_id, "outcome": outcome})
