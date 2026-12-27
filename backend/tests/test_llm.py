"""Test our Gemini code against a small local web server that answers in Gemini's format."""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from google import genai
from google.genai import types

from backend.agent import llm as llm_module
from backend.agent.llm import Gemini, is_temporary

pytestmark = pytest.mark.anyio

ANSWER = {
    "id": "1", "status": "requires_action", "model": "m",
    "steps": [{"type": "thought", "signature": "QUJD"}, {"type": "function_call", "id": "c1", "name": "get_schema", "arguments": {}}],
    "usage": {"total_input_tokens": 1000, "total_output_tokens": 100, "total_thought_tokens": 50},
}


@pytest.fixture
def gemini(monkeypatch):
    for name, value in {"GEMINI_MODEL": "m", "GEMINI_INPUT_PRICE": "1", "GEMINI_OUTPUT_PRICE": "10", "GEMINI_API_KEY": "test"}.items():
        monkeypatch.setenv(name, value)
    requests, answers = [], []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            requests.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            status, body = answers.pop(0)
            time.sleep(body.get("delay", 0))
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    llm = Gemini()
    llm.client = genai.Client(api_key="test", http_options=types.HttpOptions(
        base_url=f"http://127.0.0.1:{server.server_port}", retry_options=types.HttpRetryOptions(attempts=1)))
    yield llm, requests, answers
    server.shutdown()


async def test_reply_has_calls_cost_and_steps_that_can_be_sent_back(gemini):
    llm, requests, answers = gemini
    answers += [(200, ANSWER), (200, ANSWER)]
    history = [{"type": "user_input", "content": [{"type": "text", "text": "hi"}]}]
    reply = await llm.reply("rules", history, [])
    assert [c["name"] for c in reply.calls] == ["get_schema"]
    assert reply.cost_usd == pytest.approx((1000 * 1 + 150 * 10) / 1_000_000)  # thinking tokens are counted
    await llm.reply("rules", history + reply.steps, [])
    assert requests[1]["store"] is False
    assert requests[1]["input"][1:] == ANSWER["steps"]


async def test_missing_token_usage_is_an_error_not_a_free_call(gemini):
    llm, _, answers = gemini
    answers.append((200, {**ANSWER, "usage": None}))
    with pytest.raises(RuntimeError, match="token usage"):
        await llm.reply("rules", [], [])


@pytest.mark.parametrize("status, retry", [(429, True), (503, True), (400, False), (403, False)])
async def test_only_temporary_errors_are_retried(gemini, status, retry):
    llm, requests, answers = gemini
    answers.append((status, {"error": {"code": status, "message": "x", "status": "X"}}))
    with pytest.raises(Exception) as error:
        await llm.reply("rules", [], [])
    assert is_temporary(error.value) is retry
    assert len(requests) == 1  # the SDK itself did not retry


async def test_a_silent_server_times_out_and_can_be_retried(gemini, monkeypatch):
    llm, _, answers = gemini
    monkeypatch.setattr(llm_module, "TIMEOUT_SECONDS", 0.2)
    answers.append((200, {**ANSWER, "delay": 1}))
    with pytest.raises(Exception) as error:
        await llm.reply("rules", [], [])
    assert is_temporary(error.value)
