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


def wins(bench):
    return {r["name"]: r["better"] for r in bench.cases.compare() if r["better"]}


def test_every_kind_of_win_is_counted(tmp_path):
    bench = Bench(tmp_path)
    for name in ("V1", "V2", "V3", "V4", "V5", "V7", "V9", "V10"):
        bench.submit(VENDORS[name])
    user, case_id, _ = bench.submit(VENDORS["V6"])
    mahi = "Mahi Textiles"
    assert wins(bench)[mahi] == "Wrong document", "still waiting for the right one"
    fix, _ = BY_TITLE["V6 wrong document, then fixed"]["then"][0]
    assert bench.reply(user, case_id, **fix) == "approved"
    assert wins(bench) == {
        "Sharma Displays": "The account belongs to the owner, Rakesh Kumar Sharma",
        "Crestline Ventures": "Registered for restaurant services and outdoor catering services, but offers laptops",
        mahi: "Sent the wrong document first. Arka asked for the GST certificate"}


def test_a_win_stops_counting_when_a_person_decides_the_other_way(tmp_path):
    bench = Bench(tmp_path)
    crestline, sharma = (bench.submit(VENDORS[v])[1] for v in ("V4", "V2"))
    assert len(wins(bench)) == 2
    with bench.db.open() as db:
        db.execute("UPDATE cases SET status = 'approved', decided_by = 'approver' WHERE id = ?", [crestline])
        db.execute("UPDATE cases SET status = 'rejected', decided_by = 'approver' WHERE id = ?", [sharma])
    assert wins(bench) == {}


@pytest.mark.parametrize("title", ["V1 everything matches", "V1 AI is down", "V1 GST registry is down", "V1 missing document",
                                   "V1 same GSTIN submitted again"])
def test_no_win_is_claimed_without_one(title, tmp_path):
    bench, *_ = play(BY_TITLE[title], tmp_path)
    assert wins(bench) == {}
