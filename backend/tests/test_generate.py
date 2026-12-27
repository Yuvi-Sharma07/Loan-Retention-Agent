import pytest

from backend.data.generate import AS_OF, CUTOFF, generate


def test_same_seed_gives_same_data_and_new_seed_does_not():
    assert generate(300, seed=1) == generate(300, seed=1)
    assert generate(300, seed=1).raw != generate(300, seed=2).raw


def test_size(data):
    assert len(data.truth["customers"]) == 10_000
    assert len(data.raw["customers"]) == 10_300  # 3% of people are registered twice


@pytest.mark.parametrize("pattern, higher_churn_when", [
    ("rate_gap", lambda v: v >= 2),
    ("late_payments_90d", lambda v: v >= 1),
    ("complaint_90d", lambda v: v == 1),
    ("foreclosure_90d", lambda v: v == 1),
    ("good_credit", lambda v: v == 1),
    ("long_tenure", lambda v: v == 0),
])
def test_each_known_pattern_is_visible_in_the_outcome(data, pattern, higher_churn_when):
    def churn_rate(rows):
        return sum(r["churned"] for r in rows) / len(rows)

    with_pattern = [r for r in data.churn if higher_churn_when(r[pattern])]
    without = [r for r in data.churn if not higher_churn_when(r[pattern])]
    assert churn_rate(with_pattern) > 1.2 * churn_rate(without)


def test_churned_loans_close_after_the_cutoff_and_nothing_follows(data):
    closed = {r["customer_id"]: r["closed_on"] for r in data.truth["loans"] if r["status"] == "refinanced"}
    assert closed.keys() == {r["customer_id"] for r in data.churn if r["churned"]}
    assert all(CUTOFF.isoformat() < day <= AS_OF.isoformat() for day in closed.values())
    for ticket in data.truth["support_tickets"]:
        assert ticket["created_on"] <= closed.get(ticket["customer_id"], AS_OF.isoformat())
