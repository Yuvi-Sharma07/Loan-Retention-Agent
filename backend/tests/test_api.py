import asyncio

import httpx
import pytest

from backend.api.main import create_app
from backend.mcp_server.server import mcp
from backend.tests.scripted import ScriptedModel, offer

pytestmark = [pytest.mark.anyio, pytest.mark.usefixtures("trained", "clean_actions")]


@pytest.fixture(autouse=True)
def limits(monkeypatch):
    monkeypatch.setenv("MAX_MODEL_CALLS", "15")
    monkeypatch.setenv("MAX_COST_USD", "0.05")


def client(model):
    app = create_app(lambda: model, mcp)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


async def wait_until_not_running(api, run_id):
    for _ in range(100):
        run = (await api.get(f"/api/runs/{run_id}")).json()
        if run["status"] != "running":
            return run
        await asyncio.sleep(0.1)
    raise AssertionError("the run did not stop")


async def start(api, budget=10_000):
    response = await api.post("/api/runs", json={"goal": "Reduce churn", "budget": budget})
    assert response.status_code == 201
    return response.json()["id"]


async def test_start_approve_and_finish(data):
    customers = [int(r["customer_id"]) for r in data.churn if not r["churned"] and r["complaint_90d"] == 0][:40]
    async with client(ScriptedModel([offer(c) for c in customers])) as api:  # the budget allows 6 offers
        run_id = await start(api)
        run = await wait_until_not_running(api, run_id)
        assert run["status"] == "waiting" and run["goal"] == "Reduce churn"
        ids = [str(a["action_id"]) for a in run["actions"]]
        assert ids and all(a["status"] == "pending" for a in run["actions"])

        incomplete = await api.post(f"/api/runs/{run_id}/decisions", json={"decisions": {ids[0]: "approve"}})
        assert incomplete.status_code == 422
        nonsense = await api.post(f"/api/runs/{run_id}/decisions", json={"decisions": dict.fromkeys(ids, "maybe")})
        assert nonsense.status_code == 422

        decisions = {**dict.fromkeys(ids, "reject"), ids[0]: "approve"}
        assert (await api.post(f"/api/runs/{run_id}/decisions", json={"decisions": decisions})).status_code == 202
        run = await wait_until_not_running(api, run_id)
        assert run["status"] == "finished"
        assert [a["status"] for a in run["actions"]] == ["executed"] + ["rejected"] * (len(ids) - 1)
        again = await api.post(f"/api/runs/{run_id}/decisions", json={"decisions": decisions})
        assert again.status_code == 409  # a decision cannot be sent twice

        assert (await api.get("/api/runs")).json()[0]["id"] == run_id
        assert (await api.get("/api/audit-logs")).json()[0]["event"] == "run_finished"


async def test_a_failed_run_shows_the_error_and_can_be_continued():
    async with client(ScriptedModel(ValueError("the model is broken"))) as api:
        run_id = await start(api)
        run = await wait_until_not_running(api, run_id)
        assert run["status"] == "stopped" and "the model is broken" in run["error"]
        assert (await api.post(f"/api/runs/{run_id}/resume")).status_code == 202
        assert (await wait_until_not_running(api, run_id))["status"] == "finished"


@pytest.mark.parametrize("body", [{"goal": "", "budget": 100}, {"goal": "Reduce churn", "budget": 0}, {"goal": "Reduce churn"}])
async def test_bad_goals_are_refused(body):
    async with client(ScriptedModel()) as api:
        assert (await api.post("/api/runs", json=body)).status_code == 422


async def test_unknown_run():
    async with client(ScriptedModel()) as api:
        assert (await api.get("/api/runs/nope")).status_code == 404


async def test_eval_results_come_from_the_saved_files():
    async with client(ScriptedModel()) as api:
        results = (await api.get("/api/evals")).json()
    assert results["systems"]["agent-v1"]["tasks"] == 53
    assert results["crash_test"]["duplicate_actions"] == 0
