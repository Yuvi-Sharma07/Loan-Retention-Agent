"""Business definitions, so the agent does not invent its own."""

from backend.config import AS_OF, MARKET_RATE

_market_rate_case = "CASE loan_type " + " ".join(f"WHEN '{t}' THEN {r}" for t, r in MARKET_RATE.items()) + " END"

METRICS = {
    "churn_rate": (
        "Loans refinanced with another lender between 1 July and 30 September 2026 (today), divided by all loans that were open at the start of that period. Completed loans are not churn.",
        "SELECT round(100.0 * count(*) FILTER (WHERE status = 'refinanced') / count(*), 2) AS churn_rate_percent "
        "FROM loans WHERE start_date < DATE '2026-07-01' AND (closed_on IS NULL OR closed_on >= DATE '2026-07-01')",
    ),
    "rate_gap": (
        "The loan's interest rate minus the current market rate for that loan type, in percentage points. Above 0 means the customer pays more than the market.",
        f"SELECT loan_id, interest_rate - {_market_rate_case} AS rate_gap FROM loans WHERE status = 'active'",
    ),
    "late_payment": (
        "An instalment paid more than 5 days after its due date, or still unpaid more than 5 days after it.",
        f"SELECT count(*) FROM repayments WHERE COALESCE(paid_on, DATE '{AS_OF}') - due_date > 5",
    ),
    "open_complaint": (
        "A customer has an open complaint if any of their tickets is open and its category is complaint. Open tickets with an unknown category also count, to be safe.",
        "SELECT DISTINCT customer_id FROM support_tickets WHERE status = 'open' AND category IN ('complaint', 'unknown')",
    ),
    "offer_cost": (
        "Expected cost in rupees of giving one offer for one year: principal x discount_points / 100 + fixed_cost. It uses the original principal, so it is slightly higher than the real cost.",
        "SELECT round(l.principal * o.discount_points / 100 + o.fixed_cost, 2) AS cost FROM loans l CROSS JOIN offers o WHERE l.status = 'active'",
    ),
}
