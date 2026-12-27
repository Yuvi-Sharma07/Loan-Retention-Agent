"""Run the agent in the terminal. Start the MCP server first.

python -m backend.agent.run "Reduce churn among our riskiest customers" --budget 50000
python -m backend.agent.run --resume RUN_ID
"""

import argparse
import asyncio
import json
import os
import sys

from dotenv import load_dotenv

from backend.agent.graph import open_agent
from backend.agent.llm import Gemini


async def show(stream) -> dict | None:
    """Print each step. Return the approval request if the run is waiting for one."""
    shown = set()
    async for update in stream:
        for step, change in update.items():
            if step == "__interrupt__":
                return change[0].value
            for call in (change or {}).get("calls") or []:
                print(f"[{step}] calls {call['name']} {json.dumps(call['arguments'])[:200]}")
            for result in (change or {}).get("results") or []:
                if result["call_id"] not in shown:  # propose passes on the results of call_tools
                    shown.add(result["call_id"])
                    print(f"[{step}] {result['name']} -> {result['result'][:200]}")
            if (change or {}).get("answer"):
                print(f"[{step}] {change['answer']}")


async def main():
    load_dotenv()
    parser = argparse.ArgumentParser()
    parser.add_argument("goal", nargs="?")
    parser.add_argument("--budget", type=float)
    parser.add_argument("--resume", metavar="RUN_ID")
    args = parser.parse_args()
    if not args.resume and not (args.goal and args.budget):
        parser.error("give a goal and a --budget, or --resume RUN_ID")

    limits = {"max_model_calls": int(os.environ["MAX_MODEL_CALLS"]), "max_cost_usd": float(os.environ["MAX_COST_USD"])}
    run_id = args.resume or os.urandom(8).hex()
    print(f"Run {run_id}")
    try:
        await run(args, run_id, limits)
    except Exception as error:
        while isinstance(error, ExceptionGroup):  # the MCP client wraps errors in groups
            error = error.exceptions[0]
        sys.exit(f"The run stopped: {error}\nProgress is saved. Continue with: python -m backend.agent.run --resume {run_id}")


async def run(args, run_id: str, limits: dict):
    async with open_agent(Gemini(), os.environ["MCP_SERVER_URL"], **limits) as agent:
        request = await show(agent.resume(run_id) if args.resume else agent.start(args.goal, args.budget, run_id))
        if request:
            decisions = {}
            for action in request["actions"]:
                print(f"\nAction {action['action_id']}: {action['offer']} for customer {action['customer_id']}, cost {action['cost']:.2f}\n  Why: {action['reason']}")
                decisions[str(action["action_id"])] = "approve" if input("  Approve? [y/N] ").strip().lower() == "y" else "reject"
            await show(agent.decide(run_id, decisions))
        final = (await agent.state(run_id)).values
        print(f"\nStopped: {final['stop_reason']}. Model calls: {final['model_calls']}. Cost: ${final['cost_usd']:.4f}")


if __name__ == "__main__":
    # psycopg's async mode does not work with the default event loop on Windows.
    loop = asyncio.SelectorEventLoop if sys.platform == "win32" else None
    with asyncio.Runner(loop_factory=loop) as runner:
        runner.run(main())
