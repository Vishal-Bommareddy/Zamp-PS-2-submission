"""The wording on the case page, and the rules-only comparison."""
import pytest

from samples.run import Bench, play
from samples.vendors import SCENARIOS, VENDORS

BY_TITLE = {s["title"]: s for s in SCENARIOS}


@pytest.mark.parametrize("title, headline", [
    ("V1 everything matches", "Nilgiri Office Supplies is clear to proceed"),
    ("V3 relative's account, then two bad replies", "The bank account is Vikas Verma's, but Sunita Verma owns the business"),
    ("V4 caterer selling laptops", "Crestline Ventures offers laptops, but isn't registered for it"),
    ("V7 cancelled GSTIN", "Trident Pumps' GSTIN is cancelled"),
    ("V8 shares V1's bank account", "Blue Hill Traders uses the same bank account as Nilgiri Office Supplies"),
    ("V9 suspended GSTIN", "Orchid Labs' GSTIN is suspended"),
    ("V10 director's personal account", "The bank account is Arjun Mehta's, not Falcon Interiors'"),
    ("V3 bank returns S VERMA", "\u201cS Verma\u201d could be Sunita Verma, or someone else"),
    ("V3 trade name edited on the certificate", "Verma Signs' certificate and the GST registry show different names"),
    ("V1 AI is down", "We couldn't finish checking Nilgiri Office Supplies"),
])
def test_headlines_are_specific(title, headline, tmp_path):
    bench, case_id, *_ = play(BY_TITLE[title], tmp_path)
    assert bench.view(case_id)["story"]["headline"] == headline


@pytest.mark.parametrize("sample", SCENARIOS, ids=[s["title"] for s in SCENARIOS])
def test_every_case_can_be_shown(sample, tmp_path):
    bench, case_id, *_ = play(sample, tmp_path)
    view = bench.view(case_id)
    assert view["story"]["headline"] and all(a["detail"] for a in view["answers"])
    assert view["document"]
    assert all(i["short"] for group in bench.cases.dashboard().values() for i in group)


def test_rules_only_comparison(tmp_path):
    bench = Bench(tmp_path)
    ids = {name: bench.submit(VENDORS[name])[1] for name in ("V1", "V2", "V4", "V7", "V8")}
    rules = {row["id"]: row["rules"] for row in bench.cases.compare()}
    assert rules[ids["V1"]] == "approved"
    assert rules[ids["V2"]] == "stopped"  # can't tell KR SHARMA is the owner
    assert rules[ids["V4"]] == "approved"  # wrongly: nobody noticed the caterer
    assert rules[ids["V7"]] == "rejected"
    assert rules[ids["V8"]] == "stopped"
