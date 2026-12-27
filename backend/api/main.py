"""The web API for the UI. Start the MCP server first, then: python -m backend.api.main

A run works in the background. The UI asks for the run every second and shows what is new.
There is no login, so the server listens on this computer only.
"""

import asyncio
import json
import os
import sys
import uuid
from pathlib import Path
from typing import Literal

import psycopg
import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.rows import dict_row
from pydantic import BaseModel, Field

from backend.agent.graph import Agent, open_agent
from backend.agent.llm import Gemini
from backend.api.runs import list_runs, load_run

EVAL_RESULTS = Path("evals/results")


class NewRun(BaseModel):
    goal: str = Field(min_length=5, max_length=1000)
    budget: float = Field(gt=0, le=100_000_000)


class Decisions(BaseModel):
    decisions: dict[str, Literal["approve", "reject"]]


def load_eval_results() -> dict:
    systems = {file.parent.name: json.loads(file.read_text(encoding="utf-8")) for file in sorted(EVAL_RESULTS.glob("*/summary.json"))}
    crash_file = EVAL_RESULTS / "crash_test.json"
    crash = json.loads(crash_file.read_text(encoding="utf-8")) if crash_file.exists() else None
    if crash:
        crash.pop("rows")
    return {"systems": systems, "crash_test": crash}


def create_app(make_model=Gemini, tools_target=None) -> FastAPI:
    app = FastAPI(title="Loan Retention Agent")
    working: dict[str, dict] = {}   # run_id -> goal and budget, for runs working right now
    errors: dict[str, str] = {}     # run_id -> why it stopped
    tasks: set[asyncio.Task] = set()

    def database():
        return psycopg.connect(os.environ["DATABASE_URL"])

    def work(run_id: str, about: dict, start):
        """Let the agent work in the background until it finishes, waits for a human, or fails."""
        async def job():
            try:
                limits = {"max_model_calls": int(os.environ["MAX_MODEL_CALLS"]), "max_cost_usd": float(os.environ["MAX_COST_USD"])}
                async with open_agent(make_model(), tools_target or os.environ["MCP_SERVER_URL"], **limits) as agent:
                    async for _ in start(agent):
                        pass
            except Exception as error:
                while isinstance(error, ExceptionGroup):
                    error = error.exceptions[0]
                errors[run_id] = str(error)
            finally:
                working.pop(run_id, None)

        errors.pop(run_id, None)
        working[run_id] = about
        task = asyncio.create_task(job())
        tasks.add(task)  # keep a reference, or Python may delete a running task
        task.add_done_callback(tasks.discard)

    async def summary_if_waiting(run_id: str) -> str | None:
        """The agent's summary if the run waits for a human, otherwise None."""
        async with AsyncPostgresSaver.from_conn_string(os.environ["DATABASE_URL"]) as checkpointer:
            state = await Agent(None, None, "", checkpointer).state(run_id)
            return state.values["answer"] if state.interrupts else None

    async def current(run_id: str) -> dict:
        with database() as conn:
            run = load_run(conn, run_id)
        if run_id in working:
            empty = {"id": run_id, "answer": "", "error": None, "events": [], "actions": []}
            return {**(run or empty), **working[run_id], "status": "running"}
        if run is None:
            if run_id in errors:  # it failed before it could write anything
                return {"id": run_id, "goal": "", "budget": 0, "status": "stopped", "answer": "", "error": errors[run_id], "events": [], "actions": []}
            raise HTTPException(404, "This run does not exist.")
        if run["status"] != "finished" and (summary := await summary_if_waiting(run_id)) is not None:
            run["status"], run["answer"] = "waiting", summary
        return {**run, "error": errors.get(run_id)}

    @app.get("/api/health")
    async def health():
        return {"ok": True}

    @app.get("/api/runs")
    async def runs():
        with database() as conn:
            return list_runs(conn)

    @app.post("/api/runs", status_code=201)
    async def start_run(new: NewRun):
        run_id = uuid.uuid4().hex
        work(run_id, {"goal": new.goal, "budget": new.budget}, lambda agent: agent.start(new.goal, new.budget, run_id))
        return {"id": run_id}

    @app.get("/api/runs/{run_id}")
    async def get_run(run_id: str):
        return await current(run_id)

    @app.post("/api/runs/{run_id}/decisions", status_code=202)
    async def decide(run_id: str, body: Decisions):
        run = await current(run_id)
        if run["status"] != "waiting":
            raise HTTPException(409, "This run is not waiting for a decision.")
        if body.decisions.keys() != {str(a["action_id"]) for a in run["actions"] if a["status"] == "pending"}:
            raise HTTPException(422, "Decide on every pending action, and only on those.")
        if run_id in working:  # another request was faster
            raise HTTPException(409, "This run is not waiting for a decision.")
        work(run_id, {"goal": run["goal"], "budget": run["budget"]}, lambda agent: agent.decide(run_id, body.decisions))
        return {"id": run_id}

    @app.post("/api/runs/{run_id}/resume", status_code=202)
    async def resume(run_id: str):
        run = await current(run_id)
        if run["status"] != "stopped" or not run["events"] or run_id in working:
            raise HTTPException(409, "Only a stopped run with saved progress can be continued.")
        work(run_id, {"goal": run["goal"], "budget": run["budget"]}, lambda agent: agent.resume(run_id))
        return {"id": run_id}

    @app.get("/api/audit-logs")
    async def audit_logs():
        with database() as conn:
            return conn.cursor(row_factory=dict_row).execute("SELECT log_id, run_id, actor, event, detail, created_at FROM audit_logs ORDER BY log_id DESC LIMIT 200").fetchall()

    @app.get("/api/evals")
    async def evals():
        return load_eval_results()

    return app


if __name__ == "__main__":
    load_dotenv()
    server = uvicorn.Server(uvicorn.Config(create_app(), host=os.environ.get("API_HOST", "127.0.0.1"), port=8000))
    # psycopg's async mode does not work with the default event loop on Windows.
    loop = asyncio.SelectorEventLoop if sys.platform == "win32" else None
    with asyncio.Runner(loop_factory=loop) as runner:
        runner.run(server.serve())
