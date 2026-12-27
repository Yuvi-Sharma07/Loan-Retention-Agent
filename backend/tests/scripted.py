"""A stand-in for Gemini that follows a script."""

from backend.agent.llm import Reply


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
