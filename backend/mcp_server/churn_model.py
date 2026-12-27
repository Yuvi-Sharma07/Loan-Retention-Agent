"""A simple churn model: python -m backend.mcp_server.churn_model trains it and saves the results.

Logistic regression: each fact about a customer gets a weight. Weights x facts are added up and
turned into a probability. So every score can be explained by showing which facts moved it.

Train: facts known on CUTOFF, and who churned after it. Test: 20% of customers, never used in training.
"""

import csv
import json
import math
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

from backend.config import AS_OF, CUTOFF, MARKET_RATE
from backend.mcp_server.sql_guard import fetch

MODEL_PATH = Path("data/model/churn_model.json")
FEATURES = ["rate_gap", "late_payments_90d", "complaint_90d", "foreclosure_90d", "credit_score", "loan_age_months"]

# Uses only what was known on %(day)s, so the past is never scored with facts from the future.
FEATURE_SQL = """
SELECT l.customer_id, l.loan_id, l.principal::float AS principal,
       (l.interest_rate - (%(market)s::jsonb ->> l.loan_type)::numeric)::float AS rate_gap,
       (SELECT count(*) FROM repayments r
         WHERE r.loan_id = l.loan_id AND r.due_date BETWEEN %(day)s::date - 89 AND %(day)s::date
           AND LEAST(COALESCE(r.paid_on, %(day)s::date), %(day)s::date) - r.due_date > 5) AS late_payments_90d,
       (SELECT count(*) FROM support_tickets t
         WHERE t.customer_id = l.customer_id AND t.category = 'complaint'
           AND t.created_on BETWEEN %(day)s::date - 89 AND %(day)s::date) AS complaint_90d,
       (SELECT count(*) FROM support_tickets t
         WHERE t.customer_id = l.customer_id AND t.category = 'foreclosure_query'
           AND t.created_on BETWEEN %(day)s::date - 89 AND %(day)s::date) AS foreclosure_90d,
       c.credit_score,
       (%(day)s::date - l.start_date) / 30 AS loan_age_months,
       (l.status = 'refinanced')::int AS churned
  FROM loans l JOIN customers c USING (customer_id)
 WHERE l.start_date <= %(day)s::date AND (l.closed_on IS NULL OR l.closed_on > %(day)s::date)
 ORDER BY l.customer_id
"""


def load_features(day: date) -> list[dict]:
    """One row per loan that was open on that day."""
    return fetch(FEATURE_SQL, {"day": day, "market": json.dumps(MARKET_RATE)})


def train(rows: list[dict]) -> tuple[dict, list[dict]]:
    """Return the model, and the held out rows with a prediction added to each."""
    from sklearn.linear_model import LogisticRegression  # needed for training only
    from sklearn.model_selection import train_test_split
    from sklearn.preprocessing import StandardScaler

    train_rows, test_rows = train_test_split(rows, test_size=0.2, random_state=42, stratify=[r["churned"] for r in rows])
    scores = sorted(r["credit_score"] for r in train_rows if r["credit_score"] is not None)
    median_credit_score = scores[len(scores) // 2]  # used when a score is missing

    table = [[median_credit_score if r[f] is None else r[f] for f in FEATURES] for r in train_rows]
    scaler = StandardScaler().fit(table)
    fitted = LogisticRegression().fit(scaler.transform(table), [r["churned"] for r in train_rows])
    model = {
        "intercept": float(fitted.intercept_[0]),
        "median_credit_score": median_credit_score,
        "features": {
            name: {"weight": float(w), "mean": float(m), "spread": float(s)}
            for name, w, m, s in zip(FEATURES, fitted.coef_[0], scaler.mean_, scaler.scale_)
        },
    }
    return model, [{**row, "predicted": predict(model, row)[0]} for row in test_rows]


def predict(model: dict, row: dict) -> tuple[float, dict[str, float]]:
    """Return the churn probability and how much each fact pushed it up (+) or down (-)."""
    effects = {}
    for name, f in model["features"].items():
        value = model["median_credit_score"] if row[name] is None else row[name]
        effects[name] = f["weight"] * (value - f["mean"]) / f["spread"]
    score = model["intercept"] + sum(effects.values())
    return 1 / (1 + math.exp(-score)), effects


def evaluate(test_rows: list[dict], best_possible: dict[int, float]) -> dict:
    """best_possible holds the true probabilities from the generator. No model can beat them on average."""
    from sklearn.metrics import roc_auc_score

    churned = [r["churned"] for r in test_rows]
    top = sorted(test_rows, key=lambda r: r["predicted"], reverse=True)[: len(test_rows) // 10]
    return {
        "held_out_customers": len(test_rows),
        "auc": round(roc_auc_score(churned, [r["predicted"] for r in test_rows]), 4),
        "auc_of_true_probabilities": round(roc_auc_score(churned, [best_possible[r["customer_id"]] for r in test_rows]), 4),
        "churn_rate_all": round(sum(churned) / len(churned), 4),
        "churn_rate_riskiest_10_percent": round(sum(r["churned"] for r in top) / len(top), 4),
        "average_prediction": round(sum(r["predicted"] for r in test_rows) / len(test_rows), 4),
    }


def load_model() -> dict:
    return json.loads(MODEL_PATH.read_text())


def score_today(model: dict) -> list[dict]:
    """Score every active loan as of today, riskiest first."""
    rows = load_features(AS_OF)
    for row in rows:
        row["probability"], row["effects"] = predict(model, row)
    return sorted(rows, key=lambda r: r["probability"], reverse=True)


def main():
    load_dotenv()
    model, test_rows = train(load_features(CUTOFF))
    with open("data/ground_truth/churn.csv", encoding="utf-8") as f:
        truth = {int(r["customer_id"]): float(r["probability_at_cutoff"]) for r in csv.DictReader(f)}
    model["held_out_results"] = evaluate(test_rows, truth)
    MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    MODEL_PATH.write_text(json.dumps(model, indent=2))
    print(json.dumps(model, indent=2))


if __name__ == "__main__":
    main()
