from collections import Counter

import pytest

from backend.data import clean as c


@pytest.mark.parametrize("function, messy, expected", [
    (c.clean_name, "  asha   RAO ", "Asha Rao"),
    (c.clean_phone, "+91 51234 56789", "5123456789"),
    (c.clean_phone, "051234-56789", "5123456789"),
    (c.clean_city, " bangalore", "Bengaluru"),
    (c.clean_money, "Rs. 1,45,000.00", "145000.00"),
    (c.clean_rate, "12.50%", "12.50"),
    (c.clean_rate, "0.1250", "12.50"),
    (c.clean_date, "03/04/2025", "2025-04-03"),  # day first
    (c.clean_date, "03 Apr 2025", "2025-04-03"),
    (c.clean_category, "Foreclosure Query", "foreclosure_query"),
    (c.clean_category, "Personal Loan", "personal"),
    (c.clean_credit_score, "999", ""),
])
def test_value_cleaners(function, messy, expected):
    assert function(messy) == expected


@pytest.mark.parametrize("function, bad", [(c.clean_date, "2025-13-45"), (c.clean_money, "about 5000")])
def test_unreadable_values_stop_the_pipeline_instead_of_being_guessed(function, bad):
    with pytest.raises(ValueError):
        function(bad)


def test_report_matches_every_injected_issue_and_nothing_else(data, cleaned):
    def keys(rows):
        return Counter((r["table"], r["row_id"], r["column"], r["issue"]) for r in rows)

    reported = [r for r in cleaned[1].changes if r["issue"] != "filled_from_duplicate"]
    assert keys(reported) == keys(data.issues)


def test_cleaned_rows_equal_the_truth_except_values_that_were_lost(data, cleaned):
    tables, report = cleaned
    lost = {(r["table"], r["row_id"], r["column"]) for r in data.issues if r["issue"] in ("missing_value", "impossible_value")}
    for table, truth_rows in data.truth.items():
        id_column = next(iter(truth_rows[0]))
        clean_rows = {row[id_column]: row for row in tables[table]}
        assert clean_rows.keys() == {row[id_column] for row in truth_rows}
        for truth in truth_rows:
            for column, value in truth.items():
                got = clean_rows[truth[id_column]][column]
                if got != value:
                    assert (table, truth[id_column], column) in lost and got in ("", "unknown")


def test_same_name_alone_does_not_merge_people():
    person = {"customer_id": "1", "full_name": "Asha Rao", "email": "a@example.com", "phone": "5000000001", "city": "Pune",
              "date_of_birth": "1990-01-01", "monthly_income": "50000.00", "credit_score": "700", "joined_on": "2024-01-01"}
    other = {**person, "customer_id": "2", "phone": "5000000002"}
    tables, _ = c.clean({"customers": [person, other], "loans": [], "repayments": [], "support_tickets": []})
    assert len(tables["customers"]) == 2
