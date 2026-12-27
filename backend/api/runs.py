"""Read runs from the database. The audit log is the single source for what happened."""

import psycopg
from psycopg.rows import dict_row


def load_run(conn: psycopg.Connection, run_id: str) -> dict | None:
    cursor = conn.cursor(row_factory=dict_row)
    events = cursor.execute("SELECT log_id, actor, event, detail, created_at FROM audit_logs WHERE run_id = %s ORDER BY log_id", [run_id]).fetchall()
    actions = cursor.execute(
        """SELECT a.action_id, a.customer_id, o.name AS offer, a.cost::float, a.reason, a.status, a.outcome
             FROM actions a JOIN offers o USING (offer_id) WHERE a.run_id = %s ORDER BY a.action_id""", [run_id]).fetchall()
    if not events:
        return None
    plan = next((e["detail"] for e in events if e["event"] == "plan"), {})
    end = next((e["detail"] for e in events if e["event"] == "run_finished"), None)
    return {
        "id": run_id, "goal": plan.get("goal", ""), "budget": plan.get("budget", 0),
        "status": "finished" if end else "stopped", "answer": end["answer"] if end else "", "error": None,
        "events": events, "actions": actions}


def list_runs(conn: psycopg.Connection) -> list[dict]:
    return conn.cursor(row_factory=dict_row).execute(
        """SELECT run_id AS id, detail ->> 'goal' AS goal, min(created_at) AS started_at FROM audit_logs
            WHERE event = 'plan' GROUP BY run_id, detail ->> 'goal' ORDER BY started_at DESC LIMIT 20""").fetchall()
