"""Create synthetic loan customers with known churn patterns, then make the data messy.

Order of work:
1. Build clean customers, loans, repayments and tickets.
2. Decide who churns, using the known pattern weights in CHURN_WEIGHTS.
3. Add mess to a copy (duplicates, missing values, mixed formats) and log every issue added.

Every value is a string, as it would be in a CSV export.
"""

import csv
import math
import random
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

SEED = 42
N_CUSTOMERS = 10_000

HISTORY_START = date(2025, 10, 1)
CUTOFF = date(2026, 6, 30)  # churn depends only on what happened up to this day
AS_OF = date(2026, 9, 30)   # "today" in the data; churn happens between CUTOFF and AS_OF

MARKET_RATE = {"personal": 12.0, "home": 8.5, "auto": 9.5}  # percent per year
PRINCIPAL = {"personal": (50_000, 800_000), "home": (1_500_000, 8_000_000), "auto": (300_000, 1_500_000)}
TERMS = {"personal": (60, 72), "home": (180, 240), "auto": (72, 84)}

# The true churn patterns. A positive weight makes churn more likely (log-odds).
CHURN_BASE = -2.9
CHURN_WEIGHTS = {
    "rate_gap": 0.45,           # each point the customer pays above the market rate
    "late_payments_90d": 0.5,   # each instalment paid more than 5 days late
    "complaint_90d": 1.2,       # made a complaint in the last 90 days
    "foreclosure_90d": 1.8,     # asked how to close the loan early
    "good_credit": 0.5,         # credit score 750+, so other lenders want them
    "long_tenure": -0.6,        # loan is 2 or more years old
}

FIRST = "Aarav Aditi Anil Arjun Asha Deepa Farhan Gita Imran Isha Karan Kavya Leela Manoj Meera Neha Nikhil Pooja Priya Rahul Ravi Rohan Sana Sara Sunil Tara Vikram Vivek Yash Zoya".split()
LAST = "Bose Chopra Das Desai Gupta Iyer Jain Joshi Kapoor Khan Kumar Mehta Menon Mishra Nair Patel Pillai Rao Reddy Saxena Shah Shetty Singh Sinha Thomas Varma Verma Yadav".split()
CITIES = ["Mumbai", "Delhi", "Bengaluru", "Chennai", "Hyderabad", "Pune", "Kolkata", "Jaipur"]
MESSAGES = {
    "complaint": ["I was charged a late fee by mistake.", "Nobody has replied to my last two emails.", "The app shows the wrong balance."],
    "query": ["When is my next instalment due?", "How do I download my statement?"],
    "service_request": ["Please update my address.", "Please change my payment date."],
    "foreclosure_query": ["What is the charge to close my loan early?", "Another bank offers a lower rate. How do I close this loan?"],
}


@dataclass
class Dataset:
    truth: dict[str, list[dict]]   # the clean rows, before any mess
    raw: dict[str, list[dict]]     # the messy rows, as the cleaner sees them
    churn: list[dict]              # the true churn drivers and probability per customer
    issues: list[dict] = field(default_factory=list)  # every issue added to raw


def generate(n_customers: int = N_CUSTOMERS, seed: int = SEED) -> Dataset:
    rng = random.Random(seed)
    truth = {"customers": [], "loans": [], "repayments": [], "support_tickets": []}
    churn = []
    for customer_id in range(1, n_customers + 1):
        _add_customer(rng, truth, churn, customer_id)
    for table, id_column in [("loans", "loan_id"), ("repayments", "repayment_id"), ("support_tickets", "ticket_id")]:
        truth[table] = [{id_column: str(i), **row} for i, row in enumerate(truth[table], start=1)]
        if table == "loans":  # repayments point to their loan object until loans have ids
            loan_ids = {row["customer_id"]: row["loan_id"] for row in truth["loans"] if row["status"] != "completed"}
            for repayment in truth["repayments"]:
                repayment["loan_id"] = loan_ids[repayment.pop("customer_id")]
    raw, issues = _make_messy(rng, truth)
    return Dataset(truth, raw, churn, issues)


# ---------- 1 and 2: clean rows and churn ----------

def _add_customer(rng, truth, churn, customer_id):
    cid = str(customer_id)
    first, last = rng.choice(FIRST), rng.choice(LAST)
    loan_type = rng.choices(["personal", "home", "auto"], [5, 2, 3])[0]
    start = _random_day(rng, date(2023, 1, 1), date(2026, 3, 31))
    rate = MARKET_RATE[loan_type] + min(5.0, max(-1.5, rng.gauss(1.0, 1.2)))
    credit_score = min(900, max(300, round(rng.gauss(710, 60))))
    principal = round(rng.uniform(*PRINCIPAL[loan_type]), -3)
    term = rng.choice(TERMS[loan_type])

    truth["customers"].append({
        "customer_id": cid,
        "full_name": f"{first} {last}",
        "email": f"{first}.{last}{cid}@example.com".lower(),
        "phone": f"5{rng.randrange(10**9):09d}",  # real mobile numbers in India never start with 5
        "city": rng.choice(CITIES),
        "date_of_birth": _random_day(rng, date(1960, 1, 1), date(2003, 12, 31)).isoformat(),
        "monthly_income": _money(round(rng.lognormvariate(11, 0.4), -2)),
        "credit_score": str(credit_score),
        "joined_on": (start - timedelta(days=rng.randint(0, 900))).isoformat(),
    })

    repayments = _make_repayments(rng, start, _instalment(principal, rate, term))
    tickets = _make_tickets(rng)

    def drivers(day):
        return {
            "rate_gap": round(rate - MARKET_RATE[loan_type], 2),
            "late_payments_90d": sum(_was_late(r, day) for r in repayments if 0 <= (day - r["due"]).days < 90),
            "complaint_90d": _has_ticket(tickets, "complaint", day),
            "foreclosure_90d": _has_ticket(tickets, "foreclosure_query", day),
            "good_credit": int(credit_score >= 750),
            "long_tenure": int((day - start).days >= 730),
        }

    before = drivers(CUTOFF)
    churned = rng.random() < churn_probability(before)
    closed_on = _random_day(rng, CUTOFF + timedelta(days=1), AS_OF) if churned else None
    if churned:  # nothing happens on a loan after it is closed
        repayments = [r for r in repayments if r["due"] <= closed_on]
        tickets = [t for t in tickets if t["created"] <= closed_on]
    end = closed_on or AS_OF

    churn.append({
        "customer_id": cid, **before,
        "probability_at_cutoff": round(churn_probability(before), 4),
        "churned": int(churned),
        "probability_today": "" if churned else round(churn_probability(drivers(AS_OF)), 4),
    })

    if rng.random() < 0.15:  # an older loan that was fully repaid; this is not churn
        old_start = _random_day(rng, date(2017, 1, 1), date(2019, 12, 31))
        truth["loans"].append(_loan_row(cid, "personal", 100_000, 14.0, 36, old_start, "completed", old_start + timedelta(days=36 * 30)))
    truth["loans"].append(_loan_row(cid, loan_type, principal, rate, term, start, "refinanced" if churned else "active", closed_on))

    for r in repayments:
        paid = r["paid"] if r["paid"] <= end else closed_on  # closing the loan settles what is due
        truth["repayments"].append({"customer_id": cid, "due_date": r["due"].isoformat(), "amount_due": _money(r["amount"]), "paid_on": paid.isoformat() if paid else ""})
    for t in tickets:
        still_open = rng.random() < (0.6 if (AS_OF - t["created"]).days < 30 else 0.05)
        truth["support_tickets"].append({"customer_id": cid, "created_on": t["created"].isoformat(), "category": t["category"], "status": "open" if still_open else "closed", "message": rng.choice(MESSAGES[t["category"]])})


def churn_probability(drivers: dict) -> float:
    score = CHURN_BASE + sum(CHURN_WEIGHTS[name] * value for name, value in drivers.items())
    return 1 / (1 + math.exp(-score))


def _make_repayments(rng, start, amount):
    """Most people pay on time. About 1 in 8 is often late."""
    late_chance = 0.45 if rng.random() < 0.12 else 0.04
    rows = []
    due = _next_month(start)
    while due <= AS_OF:
        if due >= HISTORY_START:
            days_late = rng.randint(6, 40) if rng.random() < late_chance else rng.randint(-3, 3)
            rows.append({"due": due, "paid": due + timedelta(days=days_late), "amount": amount})
        due = _next_month(due)
    return rows


def _make_tickets(rng):
    count = rng.choices([0, 1, 2, 3], [50, 28, 15, 7])[0]
    categories = rng.choices(list(MESSAGES), [35, 35, 15, 15], k=count)
    return [{"created": _random_day(rng, HISTORY_START, AS_OF), "category": c} for c in categories]


def _was_late(repayment, day):
    """More than 5 days late, using only what was known on that day."""
    return (min(repayment["paid"], day) - repayment["due"]).days > 5


def _has_ticket(tickets, category, day):
    return int(any(t["category"] == category and 0 <= (day - t["created"]).days < 90 for t in tickets))


def _loan_row(cid, loan_type, principal, rate, term, start, status, closed_on):
    return {"customer_id": cid, "loan_type": loan_type, "principal": _money(principal), "interest_rate": f"{rate:.2f}", "term_months": str(term),
            "start_date": start.isoformat(), "status": status, "closed_on": closed_on.isoformat() if closed_on else ""}


def _instalment(principal, yearly_rate, months):
    """Standard fixed monthly instalment (EMI) formula."""
    r = yearly_rate / 1200
    return principal * r / (1 - (1 + r) ** -months)


def _next_month(day):
    year, month = (day.year + 1, 1) if day.month == 12 else (day.year, day.month + 1)
    return date(year, month, min(day.day, 28))


def _random_day(rng, first, last):
    return first + timedelta(days=rng.randint(0, (last - first).days))


def _money(value):
    return f"{value:.2f}"


# ---------- 3: mess ----------

def _comma(v): return f"{float(v):,.2f}"
def _day_first(v): return date.fromisoformat(v).strftime("%d/%m/%Y")
def _month_name(v): return date.fromisoformat(v).strftime("%d %b %Y")


# table, column, issue name, share of rows affected, how to spoil the value
MESS = [
    ("customers", "full_name", "name_format", 0.05, [str.upper, str.lower, lambda v: f"  {v.replace(' ', '  ')} "]),
    ("customers", "phone", "phone_format", 0.30, [lambda v: f"+91 {v[:5]} {v[5:]}", lambda v: f"0{v[:5]}-{v[5:]}"]),
    ("customers", "city", "city_format", 0.10, [str.upper, lambda v: f" {v.lower()}", lambda v: {"Bengaluru": "Bangalore", "Mumbai": "Bombay"}.get(v, v.upper())]),
    ("customers", "joined_on", "date_format", 0.10, [_day_first, _month_name]),
    ("customers", "date_of_birth", "date_format", 0.05, [_day_first, _month_name]),
    ("customers", "monthly_income", "money_format", 0.08, [_comma, lambda v: f"Rs. {_comma(v)}"]),
    ("customers", "email", "missing_value", 0.03, [lambda v: "", lambda v: "N/A"]),
    ("customers", "monthly_income", "missing_value", 0.04, [lambda v: "", lambda v: "N/A"]),
    ("customers", "credit_score", "missing_value", 0.03, [lambda v: "", lambda v: "N/A"]),
    ("customers", "credit_score", "impossible_value", 0.01, [lambda v: "0", lambda v: "999"]),
    ("loans", "loan_type", "category_format", 0.10, [str.upper, lambda v: f"{v.title()} Loan"]),
    ("loans", "interest_rate", "rate_format", 0.08, [lambda v: f"{v}%", lambda v: f"{float(v) / 100:.4f}"]),
    ("loans", "start_date", "date_format", 0.08, [_day_first, _month_name]),
    ("repayments", "amount_due", "money_format", 0.02, [_comma]),
    ("repayments", "due_date", "date_format", 0.02, [_day_first]),
    ("support_tickets", "category", "category_format", 0.10, [str.upper, lambda v: v.replace("_", " ").title()]),
    ("support_tickets", "status", "category_format", 0.10, [str.upper, lambda v: f"{v} "]),
    ("support_tickets", "category", "missing_value", 0.01, [lambda v: ""]),
]


def _make_messy(rng, truth):
    raw = {table: [dict(row) for row in rows] for table, rows in truth.items()}
    issues = []

    def log(table, row, column, issue):
        issues.append({"table": table, "row_id": next(iter(row.values())), "column": column, "issue": issue})

    # The same person registered twice, with a new id. Half of their tickets use the new id.
    tickets_by_customer = {}
    for ticket in raw["support_tickets"]:
        tickets_by_customer.setdefault(ticket["customer_id"], []).append(ticket)
    n = len(raw["customers"])
    for i, person in enumerate(rng.sample(raw["customers"], n * 3 // 100), start=1):
        copy = {**person, "customer_id": str(n + i)}
        raw["customers"].append(copy)
        log("customers", copy, "", "duplicate_customer")
        for ticket in tickets_by_customer.get(person["customer_id"], []):
            if rng.random() < 0.5:
                ticket["customer_id"] = copy["customer_id"]
                log("support_tickets", ticket, "customer_id", "duplicate_customer_id")

    # Tickets that point to a customer who does not exist.
    next_ticket = len(raw["support_tickets"]) + 1
    for i in range(n // 500):
        ticket = {**rng.choice(raw["support_tickets"]), "ticket_id": str(next_ticket + i), "customer_id": str(900_000 + i)}
        raw["support_tickets"].append(ticket)
        log("support_tickets", ticket, "", "unknown_customer")

    # Spoil single values. One value gets at most one issue.
    spoiled = set()
    for table, column, issue, share, spoilers in MESS:
        for row in raw[table]:
            if rng.random() >= share or (table, id(row), column) in spoiled:
                continue
            new = rng.choice(spoilers)(row[column])
            if new != row[column]:
                row[column] = new
                spoiled.add((table, id(row), column))
                log(table, row, column, issue)

    # Exact copies of whole rows, as if an export ran twice.
    for table, share in [("loans", 0.01), ("repayments", 0.005), ("support_tickets", 0.01)]:
        for row in rng.sample(raw[table], int(len(raw[table]) * share)):
            raw[table].append(dict(row))
            log(table, row, "", "duplicate_row")
    for rows in raw.values():
        rng.shuffle(rows)
    return raw, issues


def write_csv(path: Path, rows: list[dict]):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
