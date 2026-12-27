"""Business facts that more than one part of the project needs."""

from datetime import date

CUTOFF = date(2026, 6, 30)  # past churn is measured after this day
AS_OF = date(2026, 9, 30)   # "today" in the synthetic data

MARKET_RATE = {"personal": 12.0, "home": 8.5, "auto": 9.5}  # percent per year

MAX_DISCOUNT_POINTS = 1.0  # the largest interest rate cut the policy allows

# Cost of one offer for one year. l is a row of loans, o is a row of offers.
OFFER_COST_SQL = "round(l.principal * o.discount_points / 100 + o.fixed_cost, 2)"
