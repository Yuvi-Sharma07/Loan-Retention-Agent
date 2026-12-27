import pytest

from backend.agent.policy import Facts, violations

OK = {"cost": 1000, "discount_points": 1.0, "has_open_complaint": False, "already_committed": 0}


@pytest.mark.parametrize("change, broken_rule", [
    ({}, None),
    ({"already_committed": 4000}, None),                 # exactly on budget is allowed
    ({"already_committed": 4000.01}, "over budget"),
    ({"cost": 5001}, "over budget"),
    ({"discount_points": 1.01}, "discount too large"),
    ({"has_open_complaint": True}, "open complaint"),
])
def test_each_rule(change, broken_rule):
    found = violations(Facts(**{**OK, **change}), budget=5000)
    assert (found == []) if broken_rule is None else (len(found) == 1 and broken_rule in found[0])


def test_all_broken_rules_are_listed():
    assert len(violations(Facts(9000, 2.0, True, 0), budget=5000)) == 3
