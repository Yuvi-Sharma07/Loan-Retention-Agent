"""Business rules, enforced in code. The model cannot talk its way around them.

The same check runs twice: before an offer is proposed, and again just before it is executed.
"""

from dataclasses import dataclass

from psycopg import AsyncConnection

from backend.config import MAX_DISCOUNT_POINTS, OFFER_COST_SQL


@dataclass
class Facts:
    cost: float
    discount_points: float
    has_open_complaint: bool
    already_committed: float  # cost of this run's other offers that are not rejected or failed


def violations(facts: Facts, budget: float) -> list[str]:
    """Return every broken rule. An empty list means the offer is allowed."""
    broken = []
    if facts.already_committed + facts.cost > budget:
        broken.append(f"over budget: this offer costs {facts.cost:.2f} and only {budget - facts.already_committed:.2f} is left")
    if facts.discount_points > MAX_DISCOUNT_POINTS:
        broken.append(f"discount too large: {facts.discount_points} points, the maximum is {MAX_DISCOUNT_POINTS}")
    if facts.has_open_complaint:
        broken.append("the customer has an open complaint, so no offer is allowed until it is resolved")
    return broken


async def load_facts(conn: AsyncConnection, run_id: str, customer_id: int, offer_id: int) -> Facts | None:
    """Read fresh facts from the database. None means there is no such offer or no active loan."""
    row = await (await conn.execute(
        f"""SELECT {OFFER_COST_SQL}, o.discount_points,
                   EXISTS (SELECT 1 FROM support_tickets t WHERE t.customer_id = l.customer_id
                             AND t.status = 'open' AND t.category IN ('complaint', 'unknown')),
                   (SELECT COALESCE(sum(a.cost), 0) FROM actions a WHERE a.run_id = %(run_id)s
                       AND a.customer_id <> l.customer_id AND a.status NOT IN ('rejected', 'failed'))
              FROM loans l CROSS JOIN offers o
             WHERE l.customer_id = %(customer_id)s AND l.status = 'active' AND o.offer_id = %(offer_id)s""",
        {"run_id": run_id, "customer_id": customer_id, "offer_id": offer_id})).fetchone()
    return Facts(float(row[0]), float(row[1]), row[2], float(row[3])) if row else None
