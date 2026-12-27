"""Kill a running agent, resume it, and check that no action was duplicated: python -m evals.crash_test

Each trial starts the agent as a separate process and kills it at a random moment, twice:
once while it works, and once after the human's approval. Then a new process resumes it.

The model is scripted (it proposes 5 offers), so every trial does the same work and costs nothing.
What is tested here is our recovery code. PostgreSQL, the MCP tools and the kills are real.
"""

import argparse
import asyncio
import json
import os
import random
import subprocess
import sys
import time
from pathlib import Path

import psycopg
from dotenv import load_dotenv

from backend.agent.graph import open_agent
from backend.agent.llm import Reply
from backend.mcp_server.server import mcp

RESULTS = Path("evals/results/crash_test.json")
OFFERS = 5


class ScriptedModel:
    """Looks only at the history, so a new process continues exactly where the old one stopped."""

    def __init__(self, customers: list[int]):
        self.customers = customers

    async def reply(self, instructions, history, tools):
        await asyncio.sleep(0.1)  # a real model also needs time, so kills can land here too
        answered = sum(step["type"] == "function_result" for step in history)
        if not tools or answered >= len(self.customers):
            return Reply([{"type": "model_output", "content": [{"type": "text", "text": "Done"}]}], [], "Done", 0.0)
        call = {"type": "function_call", "id": f"call-{answered}", "name": "propose_offer",
                "arguments": {"customer_id": self.customers[answered], "offer_id": 4, "reason": "Crash test offer"}}
        return Reply([call], [call], "", 0.0)


async def worker(run_id: str, customers: list[int], mode: str):
    """One agent process: start a run, resume it, or answer the approval request."""
    async with open_agent(ScriptedModel(customers), mcp) as agent:
        print("ready", flush=True)
        if mode == "start":
            stream = agent.start("Crash test", 100_000, run_id)
        elif mode == "resume":
            stream = agent.resume(run_id)
        else:
            with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
                ids = [str(r[0]) for r in conn.execute("SELECT action_id FROM actions WHERE run_id = %s", [run_id])]
            stream = agent.decide(run_id, dict.fromkeys(ids, "approve"))
        async for _ in stream:
            pass


def run_process(run_id, customers, mode, kill_after=None) -> bool:
    """Return True if the process was killed before it finished."""
    process = subprocess.Popen([sys.executable, "-m", "evals.crash_test", "--worker", mode, run_id, json.dumps(customers)], stdout=subprocess.PIPE, text=True)
    process.stdout.readline()  # wait for "ready", so the kill lands in the run and not in the program start
    if kill_after is None:
        if process.wait(timeout=60) != 0:
            raise RuntimeError(f"worker failed in mode {mode}")
        return False
    time.sleep(kill_after)
    was_running = process.poll() is None
    process.kill()
    process.wait()
    return was_running


def position(run_id: str) -> str:
    """The step the run would continue with, read from the last checkpoint."""
    async def read():
        async with open_agent(ScriptedModel([]), mcp) as agent:
            return ", ".join((await agent.state(run_id)).next) or "finished or not started"
    return asyncio.run(read())


def trial(number: int, customers: list[int], rng: random.Random) -> dict:
    run_id = f"crash-{time.time_ns()}"
    first_delay, second_delay = rng.uniform(0.05, 1.2), rng.uniform(0.0, 0.15)
    killed_working = run_process(run_id, customers, "start", first_delay)
    first_step = position(run_id)
    started = first_step != "finished or not started"
    run_process(run_id, customers, "resume" if started else "start")
    killed_deciding = run_process(run_id, customers, "decide", second_delay)
    second_step = position(run_id)
    if second_step == "wait_for_approval":  # killed before the approval was saved, so the human must answer again
        run_process(run_id, customers, "decide")
    elif second_step != "finished or not started":
        run_process(run_id, customers, "resume")

    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        actions = conn.execute("SELECT customer_id, status FROM actions WHERE run_id = %s", [run_id]).fetchall()
        executions = [r[0] for r in conn.execute("SELECT detail ->> 'action_id' FROM audit_logs WHERE run_id = %s AND event = 'action_executed'", [run_id])]
        finished = conn.execute("SELECT count(*) FROM audit_logs WHERE run_id = %s AND event = 'run_finished'", [run_id]).fetchone()[0]
        conn.execute("DELETE FROM actions WHERE run_id = %s", [run_id])  # keep test runs out of the real history
        conn.execute("DELETE FROM audit_logs WHERE run_id = %s", [run_id])
    # A kill counts only if the last checkpoint shows unfinished work (a run that waits for a human has none).
    return {
        "trial": number,
        "killed_while_working": killed_working and started and first_step != "wait_for_approval", "resumed_at": first_step,
        "killed_after_approval": killed_deciding and second_step != "finished or not started", "then_resumed_at": second_step,
        "actions": len(actions), "duplicate_actions": len(actions) - len({c for c, _ in actions}),
        "executed": sum(s == "executed" for _, s in actions), "duplicate_executions": len(executions) - len(set(executions)),
        "passed": sorted(actions) == [(c, "executed") for c in sorted(customers)] and len(executions) == len(set(executions)) == OFFERS and finished == 1,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--trials", type=int, default=20)
    parser.add_argument("--worker", nargs=3)
    args = parser.parse_args()
    load_dotenv()
    if args.worker:
        mode, run_id, customers = args.worker
        loop = asyncio.SelectorEventLoop if sys.platform == "win32" else None
        with asyncio.Runner(loop_factory=loop) as runner:
            return runner.run(worker(run_id, json.loads(customers), mode))

    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        customers = [r[0] for r in conn.execute("""
            SELECT customer_id FROM loans WHERE status = 'active' AND customer_id NOT IN
                (SELECT customer_id FROM support_tickets WHERE status = 'open' AND category IN ('complaint', 'unknown'))
             ORDER BY customer_id LIMIT %s""", [OFFERS])]
    rng = random.Random(7)
    rows = []
    for number in range(1, args.trials + 1):
        rows.append(trial(number, customers, rng))
        print(rows[-1], flush=True)
    result = {
        "trials": len(rows), "passed": sum(r["passed"] for r in rows),
        "kills_that_interrupted_a_run": sum(r["killed_while_working"] + r["killed_after_approval"] for r in rows),
        "duplicate_actions": sum(r["duplicate_actions"] for r in rows), "duplicate_executions": sum(r["duplicate_executions"] for r in rows),
        "rows": rows,
    }
    RESULTS.parent.mkdir(parents=True, exist_ok=True)
    RESULTS.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print({k: v for k, v in result.items() if k != "rows"})


if __name__ == "__main__":
    main()
