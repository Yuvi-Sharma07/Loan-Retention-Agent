"""Clean the messy rows and record every change.

Rules:
- Fix a format only when the meaning is certain ("Rs. 45,000.00" -> 45000.00).
- Never guess a missing value. It stays empty (NULL), or "unknown" for a ticket category.
- Remove a row only if it is an exact copy, a repeated customer, or belongs to nobody.
- Every fix, removal and missing value gets one line in the report.
"""

import re
from collections import Counter
from datetime import datetime

MISSING = {"", "n/a"}
CITY_NAMES = {"Bangalore": "Bengaluru", "Bombay": "Mumbai"}


class Report:
    def __init__(self):
        self.changes: list[dict] = []

    def add(self, table, row_id, column, issue, old, new):
        self.changes.append({"table": table, "row_id": row_id, "column": column, "issue": issue, "old_value": old, "new_value": new})

    def summary(self) -> dict[str, int]:
        return dict(sorted(Counter(f"{c['table']}: {c['issue']}" for c in self.changes).items()))


# ---------- one small function per kind of value ----------

def clean_name(v): return " ".join(v.split()).title()
def clean_category(v): return v.strip().lower().replace(" ", "_").removesuffix("_loan")
def clean_money(v): return f"{float(v.removeprefix('Rs.').replace(',', '')):.2f}"
def clean_phone(v): return re.sub(r"\D", "", v)[-10:]


def clean_city(v):
    city = v.strip().title()
    return CITY_NAMES.get(city, city)


def clean_rate(v):
    rate = float(v.rstrip("%"))
    if rate < 1:  # stored as a fraction: 0.1250 means 12.50 percent
        rate *= 100
    return f"{rate:.2f}"


def clean_date(v):
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d %b %Y"):
        try:
            return datetime.strptime(v, fmt).date().isoformat()
        except ValueError:
            pass
    raise ValueError(f"Unknown date format: {v!r}")


def clean_credit_score(v):
    return v if 300 <= int(v) <= 900 else ""


# column -> (function, issue name written in the report)
RULES = {
    "customers": {
        "full_name": (clean_name, "name_format"),
        "phone": (clean_phone, "phone_format"),
        "city": (clean_city, "city_format"),
        "date_of_birth": (clean_date, "date_format"),
        "joined_on": (clean_date, "date_format"),
        "monthly_income": (clean_money, "money_format"),
        "credit_score": (clean_credit_score, "impossible_value"),
        "email": (str.lower, "email_format"),
    },
    "loans": {
        "loan_type": (clean_category, "category_format"),
        "interest_rate": (clean_rate, "rate_format"),
        "start_date": (clean_date, "date_format"),
    },
    "repayments": {
        "amount_due": (clean_money, "money_format"),
        "due_date": (clean_date, "date_format"),
    },
    "support_tickets": {
        "category": (clean_category, "category_format"),
        "status": (clean_category, "category_format"),
    },
}


# ---------- the pipeline ----------

def clean(raw: dict[str, list[dict]]) -> tuple[dict[str, list[dict]], Report]:
    report = Report()
    tables = {}
    for table, rows in raw.items():
        tables[table] = [_clean_row(table, row, report) for row in _drop_exact_copies(table, rows, report)]
    _merge_customers(tables, report)
    _drop_unknown_customers(tables, report)
    return tables, report


def _drop_exact_copies(table, rows, report):
    seen = set()
    for row in rows:
        key = tuple(row.values())
        if key in seen:
            report.add(table, key[0], "", "duplicate_row", "whole row", "removed")
        else:
            seen.add(key)
            yield row


def _clean_row(table, row, report):
    row = dict(row)
    row_id = next(iter(row.values()))
    for column, (function, issue) in RULES[table].items():
        old = row[column]
        if old.strip().lower() in MISSING:
            new, issue = ("unknown" if column == "category" else ""), "missing_value"
        else:
            new = function(old)
        row[column] = new
        if new != old or issue == "missing_value":
            report.add(table, row_id, column, issue, old, new or "NULL")
    return row


def _merge_customers(tables, report):
    """Same phone and same date of birth means the same person. Keep the oldest id."""
    kept, new_id = {}, {}
    for row in sorted(tables["customers"], key=lambda r: int(r["customer_id"])):
        original = kept.setdefault((row["phone"], row["date_of_birth"]), row)
        if original is row:
            continue
        new_id[row["customer_id"]] = original["customer_id"]
        report.add("customers", row["customer_id"], "", "duplicate_customer", "whole row", f"merged into {original['customer_id']}")
        for column, value in row.items():
            if value and not original[column]:  # the copy knows something the original does not
                original[column] = value
                report.add("customers", original["customer_id"], column, "filled_from_duplicate", "NULL", value)
    tables["customers"] = list(kept.values())

    for table in ("loans", "support_tickets"):
        for row in tables[table]:
            old = row["customer_id"]
            if old in new_id:
                row["customer_id"] = new_id[old]
                report.add(table, next(iter(row.values())), "customer_id", "duplicate_customer_id", old, new_id[old])


def _drop_unknown_customers(tables, report):
    known = {row["customer_id"] for row in tables["customers"]}
    for row in tables["support_tickets"]:
        if row["customer_id"] not in known:
            report.add("support_tickets", row["ticket_id"], "", "unknown_customer", row["customer_id"], "removed")
    tables["support_tickets"] = [r for r in tables["support_tickets"] if r["customer_id"] in known]
