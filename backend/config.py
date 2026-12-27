"""Business facts that more than one part of the project needs."""

from datetime import date

CUTOFF = date(2026, 6, 30)  # past churn is measured after this day
AS_OF = date(2026, 9, 30)   # "today" in the synthetic data

MARKET_RATE = {"personal": 12.0, "home": 8.5, "auto": 9.5}  # percent per year
