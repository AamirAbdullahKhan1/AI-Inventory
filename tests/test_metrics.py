from appctx.extract.cues import metric


def value(text):
    found = metric(text)
    return found and {k: found[0][k] for k in ("operator", "value", "unit")}


def test_bounded_quantities_in_any_wording_are_targets():
    assert value("The Night Planner must answer at least 85% of evaluated questions correctly.") == \
        {"operator": ">=", "value": "85", "unit": "%"}
    assert value("The Route Model should predict arrival within 2 hours for at least 80% of trips.") == \
        {"operator": "<=", "value": "2", "unit": "h"}       # the share qualifies the bound
    assert value("The API must handle no more than 500 requests per second.")["value"] == "500"
    assert value("Search results must load in under 1.5 s.") == {"operator": "<", "value": "1.5", "unit": "s"}


def test_recovery_objectives_are_ceilings():
    assert value("The RPO is 15 minutes.") == {"operator": "<=", "value": "15", "unit": "min"}
    assert value("Recovery time objective: 4 hours.") == {"operator": "<=", "value": "4", "unit": "h"}


def test_numbers_that_are_not_targets():
    assert metric("Upgrade to version 2 within the year.") is None
    assert metric("See section 4 for details.") is None
