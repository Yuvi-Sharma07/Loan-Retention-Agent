from backend.config import AS_OF, CUTOFF
from backend.mcp_server import churn_model


def test_features_from_sql_match_the_true_drivers(tools_db, data, cleaned):
    """The SQL must rebuild the generator's numbers, except where a ticket's category was lost."""
    lost_tickets = {r["row_id"] for r in data.issues if r["table"] == "support_tickets" and r["issue"] == "missing_value"}
    lost = {r["customer_id"] for r in data.truth["support_tickets"] if r["ticket_id"] in lost_tickets}
    truth = {int(r["customer_id"]): r for r in data.churn}
    rows = churn_model.load_features(CUTOFF)
    assert len(rows) == 10_000
    for row in rows:
        expected = truth[row["customer_id"]]
        assert row["churned"] == expected["churned"]
        assert round(row["rate_gap"], 2) == expected["rate_gap"]
        assert row["late_payments_90d"] == expected["late_payments_90d"]
        if str(row["customer_id"]) not in lost:
            assert min(row["complaint_90d"], 1) == expected["complaint_90d"]
            assert min(row["foreclosure_90d"], 1) == expected["foreclosure_90d"]


def test_held_out_customers_were_not_used_in_training(trained):
    model, test_rows = trained
    assert len(test_rows) == 2_000
    held_out = {r["customer_id"] for r in test_rows}
    train_rows = [r for r in churn_model.load_features(CUTOFF) if r["customer_id"] not in held_out]
    assert len(train_rows) == 8_000
    average = sum(r["rate_gap"] for r in train_rows) / len(train_rows)
    assert abs(model["features"]["rate_gap"]["mean"] - average) < 1e-9


def test_model_finds_risk_on_held_out_customers(trained, data):
    truth = {int(r["customer_id"]): r["probability_at_cutoff"] for r in data.churn}
    results = churn_model.evaluate(trained[1], truth)
    assert results["auc"] > 0.65
    assert results["churn_rate_riskiest_10_percent"] > 2 * results["churn_rate_all"]
    assert abs(results["average_prediction"] - results["churn_rate_all"]) < 0.02


def test_effects_point_the_right_way(trained):
    average = {name: f["mean"] for name, f in trained[0]["features"].items()}
    base, _ = churn_model.predict(trained[0], average)
    for name, direction in [("rate_gap", 1), ("late_payments_90d", 1), ("complaint_90d", 1), ("foreclosure_90d", 1), ("credit_score", 1), ("loan_age_months", -1)]:
        higher, effects = churn_model.predict(trained[0], {**average, name: average[name] + 1})
        assert (higher - base) * direction > 0 and effects[name] * direction > 0


def test_only_active_loans_are_scored_today(trained, db):
    active = {row[0] for row in db.execute("SELECT customer_id FROM loans WHERE status = 'active' AND start_date <= %s", [AS_OF])}
    assert {r["customer_id"] for r in churn_model.score_today(trained[0])} == active
