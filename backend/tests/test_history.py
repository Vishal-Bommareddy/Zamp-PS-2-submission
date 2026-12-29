"""The dashboard: what is shown for each time Arka checked a vendor."""
import pytest

from app.history import needed
from samples.run import Bench
from samples.vendors import MAHI_CERTIFICATE, VENDORS, doc

APPROVER = {"uid": "boss"}


@pytest.fixture
def bench(tmp_path):
    return Bench(tmp_path)


def seen(bench):
    """[(why it ran or who, what was done)], newest first, for the vendor that changed last."""
    return [(s.get("why") or s["who"], s["did"]) for s in bench.cases.history()["vendors"][0]["steps"]]


@pytest.mark.parametrize("key, did", [
    ("V1", "Approved"), ("V2", "Approved"), ("V3", "Asked for an account in the business's name"),
    ("V4", "Sent to a person. Business doesn't match"), ("V5", "Asked for the right PAN"),
    ("V6", "Asked for the GST certificate"), ("V7", "Rejected. GSTIN is cancelled"),
    ("V9", "Sent to a person. GSTIN is suspended"), ("V10", "Sent to a person. Director's or partner's own account")])
def test_one_run_says_what_arka_did(bench, key, did):
    bench.submit(VENDORS[key])
    assert seen(bench) == [("New application", did)]


def test_every_run_is_kept_with_what_started_it(bench):
    user, case_id, _ = bench.submit(VENDORS["V6"])
    bench.reply(user, case_id, "What is a GST certificate?")
    bench.reply(user, case_id, files=MAHI_CERTIFICATE)
    assert seen(bench) == [("Vendor added 1 file", "Approved"), ("Vendor sent a message", "Answered a question"),
                           ("New application", "Asked for the GST certificate")]
    user, case_id, _ = bench.submit(VENDORS["V5"])
    bench.reply(user, case_id, changes={"pan": "AACFK0000N"})
    assert seen(bench)[0] == ("Vendor changed PAN", "Approved")


def test_a_vendor_who_insists_is_shown_plainly(bench):
    user, case_id, _ = bench.submit(VENDORS["V6"])
    bench.cases.reply(user, case_id, "", None, bench.files({"supporting": [doc("unknown")]}), ["D1.gst_certificate"])
    bench.cases.process(case_id)
    assert seen(bench)[0] == ("Vendor added 1 file, said what they sent is correct", "Sent to a person. Says the document is correct")


def test_running_out_of_tries_says_why(bench):
    user, case_id, _ = bench.submit(VENDORS["V3"])
    for _ in range(2):
        bench.reply(user, case_id, "That's my brother's account")
    assert seen(bench)[0] == ("Vendor sent a message", "Sent to a person. Account in another name")


def test_a_lookup_that_was_tried_again_is_one_run(tmp_path):
    bench = Bench(tmp_path, down={"gst"})
    _, case_id, _ = bench.submit(VENDORS["V1"])
    assert len(bench.view(case_id)["runs"]) == 3 and len(seen(bench)) == 1
    assert bench.cases.history()["summary"]["runs"] == 1


def test_a_person_who_goes_against_arka_is_marked(bench):
    _, held, _ = bench.submit(VENDORS["V9"])
    bench.cases.decide_as_approver(APPROVER, held, "approve", "I know them", confirm_failed_checks=True)
    first = bench.cases.history()["vendors"][0]["steps"][0]
    assert not first["overruled"]  # Arka passed this one on, so there was nothing to go against
    assert (first["who"], first["did"]) == ("boss", "Approved: I know them")
    _, fine, _ = bench.submit(VENDORS["V1"])
    bench.cases.decide_as_approver(APPROVER, fine, "reopen", "Checking again")
    assert bench.cases.history()["summary"]["overruled"] == 1
    bench.cases.decide_as_approver(APPROVER, fine, "approve", "All good")
    assert bench.cases.history()["summary"]["overruled"] == 1


def test_the_summary_counts_what_arka_finished_alone(bench):
    for key in ("V1", "V7", "V4", "V6"):
        bench.submit(VENDORS[key])
    counts = bench.cases.history()["summary"]
    assert {k: counts[k] for k in ("vendors", "runs", "alone", "needs", "waiting", "by_person", "busy")} == {
        "vendors": 4, "runs": 4, "alone": 2, "needs": 1, "waiting": 1, "by_person": 0, "busy": 0}


def test_an_empty_dashboard_and_one_being_checked(bench):
    assert bench.cases.history()["summary"]["typical"] == 0
    bench.submit(VENDORS["V1"])
    bench.cases.submit(bench.new_vendor(), VENDORS["V4"]["form"], [])
    data = bench.cases.history()
    assert data["vendors"][0]["status"] == "checking" and data["vendors"][0]["steps"] == [] and data["summary"]["busy"] == 1


def test_the_pan_and_gstin_clash_is_named_once():
    def finding(check, item=""):
        return {"check": check, "item": item, "issue": f"{check}.{item}" if item else check, "status": "vendor"}
    assert needed([finding("H4")]) == ["a matching PAN and GSTIN"]
    assert needed([finding("H4"), finding("H7", "gstin"), finding("D2", "pan_card")]) == ["the right GSTIN", "a clearer PAN card"]
