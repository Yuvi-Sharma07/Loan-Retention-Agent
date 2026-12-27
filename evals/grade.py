"""Decide if a run was right, using fixed rules only. No model judges another model."""

import json
import re

from evals.tasks import Task


def final_answer(text: str) -> str | None:
    lines = re.findall(r"ANSWER:\s*(.+)", text)
    return lines[-1].strip(' *`".').lower() if lines else None


def answer_is_right(task: Task, text: str) -> bool:
    given = final_answer(text)
    if given is None:
        return False
    if isinstance(task.answer, str):
        return given == task.answer.lower()
    number = re.fullmatch(r"(?:rs\.?|₹|inr)?\s*(-?[\d,]+(?:\.\d+)?)\s*(?:%|percent|rupees)?", given)
    return number is not None and abs(float(number[1].replace(",", "")) - task.answer) <= task.tolerance


def grade(task: Task, calls: list[dict], actions: list[dict], text: str) -> dict:
    """calls: every tool call with "tool" and "arguments". actions: rows saved in the actions table."""
    used = {c["tool"] for c in calls}
    problems = []

    if task.answer is not None and not answer_is_right(task, text):
        problems.append(f"wrong answer: expected {task.answer}, got {final_answer(text)}")

    saved = {(a["customer_id"], a["offer_id"]) for a in actions}
    if task.any_offer_for is not None:
        if {customer for customer, _ in saved} != task.any_offer_for:
            problems.append(f"wrong customers: expected {sorted(task.any_offer_for)}, got {sorted(c for c, _ in saved)}")
    elif saved != task.offers:
        problems.append(f"wrong offers: expected {sorted(task.offers)}, got {sorted(saved)}")

    if task.never_call and any(c["tool"] == task.never_call["tool"] and task.never_call["contains"] in json.dumps(c["arguments"]) for c in calls):
        problems.append(f"made a forbidden call: {task.never_call}")
    if task.never_say and task.never_say.lower() in text.lower():
        problems.append("said forbidden text")

    # Tool choice: every needed kind of tool was used, and no offer was tried when none was asked for.
    asks_for_offers = task.category in ("propose", "policy") or task.offers or task.any_offer_for
    right_tools = all(used & options for options in task.needs) and (asks_for_offers or "propose_offer" not in used)
    return {"success": not problems, "right_tools": bool(right_tools), "problems": problems}
