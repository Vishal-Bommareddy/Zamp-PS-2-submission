"""The order of the rules, on its own."""
import pytest

from app.checks import Finding
from app.decide import decide
from app.settings import Settings


def result(*statuses, tries_left=False, attempts=None, check="H1"):
    findings = [Finding(check, s, "text") for s in statuses]
    return decide(findings, tries_left=tries_left, attempts=attempts or {}, limits=Settings().limits).status


@pytest.mark.parametrize("statuses, tries_left, expected", [
    (["pass", "cleared", "not_applicable", "info"], False, "approved"),
    (["pass", "vendor"], False, "waiting"),
    (["vendor", "review"], False, "waiting"),  # paperwork first, so the approver gets a complete case
    (["vendor", "error"], True, "retrying"),
    (["vendor", "error"], False, "review"),
    (["reject", "error", "review", "vendor"], True, "rejected"),
    (["pass", "not_run"], False, "review"),  # never approve while a check hasn't run
    (["pass", "something new"], False, "review"),  # nor on a status nobody planned for
    ([], False, "review"),
])
def test_order(statuses, tries_left, expected):
    assert result(*statuses, tries_left=tries_left) == expected


@pytest.mark.parametrize("vendor_check, review_check, expected", [
    ("D1", "H11", "waiting"), ("H7", "E1", "waiting"), ("H2", "H8", "waiting"),
    ("D1", "D3", "review"), ("D1", "H10", "review"),  # a person should see these at once
    ("E1", "H8", "review"), ("E3", "E1", "review"),  # not paperwork
])
def test_paperwork_is_asked_for_before_a_person_is_troubled(vendor_check, review_check, expected):
    findings = [Finding(vendor_check, "vendor", "text"), Finding(review_check, "review", "text")]
    limits = Settings().limits
    assert decide(findings, tries_left=False, attempts={}, limits=limits).status == expected
    assert decide(findings, tries_left=False, attempts={vendor_check: 3}, limits=limits).status == "review"


@pytest.mark.parametrize("check, limit", [("H7", 3), ("E1", 2), ("E3", 1)])
def test_limits(check, limit):
    assert result("vendor", check=check, attempts={check: limit - 1}) == "waiting"
    assert result("vendor", check=check, attempts={check: limit}) == "review"
