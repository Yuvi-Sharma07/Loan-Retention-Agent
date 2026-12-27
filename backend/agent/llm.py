"""Talk to Gemini through its Interactions API.

store=False means Google keeps no conversation for us. We send the full history each time,
so our own checkpoint in PostgreSQL is all we need to resume a run.
"""

import os
from dataclasses import dataclass

import psycopg
from google import genai
from google.genai import types

MAX_OUTPUT_TOKENS = 4096
TIMEOUT_SECONDS = 30  # without this, one lost answer could block a run forever


@dataclass
class Reply:
    steps: list[dict]   # everything the model returned, to be added to the history unchanged
    calls: list[dict]   # the tool calls among those steps: id, name, arguments
    text: str
    cost_usd: float


class Gemini:
    def __init__(self):
        self.model = os.environ["GEMINI_MODEL"]
        self.input_price = float(os.environ["GEMINI_INPUT_PRICE"])    # US dollars per 1 million tokens
        self.output_price = float(os.environ["GEMINI_OUTPUT_PRICE"])
        options = types.HttpOptions(retry_options=types.HttpRetryOptions(attempts=1))  # LangGraph does the retries
        self.client = genai.Client(api_key=os.environ["GEMINI_API_KEY"], http_options=options)

    async def reply(self, instructions: str, history: list[dict], tools: list[dict]) -> Reply:
        response = await self.client.aio.interactions.create(
            model=self.model, input=history, store=False, system_instruction=instructions, tools=tools, timeout=TIMEOUT_SECONDS,
            generation_config={"max_output_tokens": MAX_OUTPUT_TOKENS, "temperature": 0})
        steps = [step.model_dump(mode="json", exclude_none=True) for step in response.steps or []]
        usage = response.usage
        if usage is None or usage.total_input_tokens is None or usage.total_output_tokens is None:
            raise RuntimeError("Gemini did not report token usage, so the cost limit cannot be enforced.")
        output_tokens = usage.total_output_tokens + (usage.total_thought_tokens or 0)  # thinking is billed as output
        return Reply(
            steps=steps,
            calls=[s for s in steps if s["type"] == "function_call"],
            text=response.output_text or "",
            cost_usd=(usage.total_input_tokens * self.input_price + output_tokens * self.output_price) / 1_000_000)


def is_temporary(error: Exception) -> bool:
    """Retry rate limits, server errors and lost connections. Never retry a bad request."""
    # The Gemini SDK does not export its connection error classes, so they are matched by name.
    lost_connection = type(error).__name__ in ("APIConnectionError", "APITimeoutError")
    status = getattr(error, "status_code", None)
    if status is not None:
        return status == 429 or status >= 500
    return lost_connection or isinstance(error, (ConnectionError, TimeoutError, psycopg.OperationalError))
