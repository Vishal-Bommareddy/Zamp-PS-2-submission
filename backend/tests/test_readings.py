"""Filling in the form from the documents, without asking the AI twice."""
import json
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy

import pytest
from fastapi.testclient import TestClient

from app import auth
from app.ai import Doc
from app.cases import CaseError
from app.main import create_app
from app.readings import fill_in
from app.settings import Settings
from samples.run import Bench
from samples.typed_ai import TypedAI
from samples.vendors import VENDORS

from test_web import PASSWORD, pdf


@pytest.fixture
def bench(tmp_path):
    return Bench(tmp_path)


def choose(bench, user, docs, slot):
    """The vendor picks a file, before sending anything."""
    return bench.cases.read_ahead(user, slot, f"{slot}.pdf", json.dumps(docs).encode(), ".json")


def choose_all(bench, user, sample):
    found = {}
    for slot, docs in sample["files"].items():
        for name, value in choose(bench, user, docs, slot)["fields"].items():
            found.setdefault(name, value)
    return found


def send(bench, user, sample, found):
    form = sample["form"] | {k: v["value"] for k, v in found.items() if k != "business_name"}
    case_id = bench.cases.submit(user, form, bench.files(sample["files"]), {k: v["from"] for k, v in found.items()})
    return case_id, bench.cases.process(case_id)


def said(bench, case_id, issue):
    return next(f["text"] for f in bench.view(case_id)["runs"][-1]["findings"] if f["issue"] == issue)


# ---------- what gets filled in ----------

def gst(gstin, legal="Asha Rao", trade=None):
    return Doc("gst_certificate", {"gstin": gstin, "legal_name": legal, "trade_name": trade})


def test_a_certificate_gives_everything_the_gstin_holds():
    found = fill_in([gst(VENDORS["V1"]["form"]["gstin"], "Nilgiri Office Supplies Private Limited")])
    form = VENDORS["V1"]["form"]
    assert {k: v["value"] for k, v in found.items()} == {
        "business_name": "Nilgiri Office Supplies Private Limited", "gstin": form["gstin"], "pan": form["pan"],
        "state": form["state"], "business_type": "private_company"}


@pytest.mark.parametrize("name", ["V1", "V2", "V3", "V5", "V7", "V8", "V10"])
def test_it_agrees_with_what_genuine_vendors_typed(name, bench):
    """Kaveri (V5) mistyped its PAN; the documents hold the right one."""
    sample = VENDORS[name]
    found = choose_all(bench, bench.new_vendor(), sample)
    for field in ("gstin", "state", "ifsc", "business_type") + (() if name == "V5" else ("pan",)):
        assert found[field]["value"] == sample["form"][field]


def test_the_account_number_is_never_filled_in(bench):
    for sample in VENDORS.values():
        assert "account_number" not in choose_all(bench, bench.new_vendor(), sample)


def test_the_trade_name_is_the_name_they_go_by():
    gstin = VENDORS["V2"]["form"]["gstin"]
    assert fill_in([gst(gstin, "Rakesh Sharma", "Sharma Displays")])["business_name"]["value"] == "Sharma Displays"


def test_a_misread_number_is_left_for_the_vendor():
    wrong = VENDORS["V1"]["form"]["gstin"][:-1] + "0"
    assert set(fill_in([gst(wrong)])) == {"business_name"}
    assert fill_in([gst(None, None)]) == {}
    assert fill_in([Doc("pan_card", {"pan": "ABC"}), Doc("cheque", {"ifsc": None}), Doc("unknown")]) == {}


def test_a_type_we_cannot_tell_is_left_for_the_vendor():
    gstin = VENDORS["V1"]["form"]["gstin"]
    assert "business_type" not in fill_in([gst(gstin, "Nilgiri")])


# ---------- one reading, used again ----------

@pytest.mark.parametrize("name", ["V1", "V3", "V4", "V7", "V9", "V10"])
def test_filling_in_never_changes_the_result_or_costs_a_reading(name, bench, tmp_path):
    (tmp_path / "plain").mkdir()
    plain = Bench(tmp_path / "plain")
    usual = plain.submit(VENDORS[name])[2]
    user = bench.new_vendor()
    found = choose_all(bench, user, VENDORS[name])
    assert send(bench, user, VENDORS[name], found)[1] == usual
    assert bench.ai.reads == plain.ai.reads


def test_the_same_file_is_read_once_even_when_chosen_twice_at_once(bench):
    user, docs = bench.new_vendor(), VENDORS["V1"]["files"]["pan_card"]
    with ThreadPoolExecutor(4) as pool:
        answers = list(pool.map(lambda _: choose(bench, user, docs, "pan_card"), range(4)))
    assert bench.ai.reads == 1 and all(a == answers[0] for a in answers)


def test_a_swapped_file_is_read_and_the_old_one_is_not_used(bench):
    user, sample = bench.new_vendor(), deepcopy(VENDORS["V1"])
    choose(bench, user, VENDORS["V2"]["files"]["pan_card"], "pan_card")  # someone else's card, then the right one
    found = choose_all(bench, user, sample)
    assert send(bench, user, sample, found)[1] == "approved"
    assert bench.ai.reads == 4


def test_another_vendor_never_gets_this_reading(bench):
    docs = VENDORS["V1"]["files"]["pan_card"]
    choose(bench, bench.new_vendor(), docs, "pan_card")
    choose(bench, bench.new_vendor(), docs, "pan_card")
    assert bench.ai.reads == 2


def test_a_file_sent_again_later_is_read_again(bench):
    user, sample = bench.new_vendor(), VENDORS["V6"]  # sends the wrong document first
    case_id, status = send(bench, user, sample, choose_all(bench, user, sample))
    before = bench.ai.reads
    assert status == "waiting"
    bench.reply(user, case_id, files={"gst_certificate": sample["files"]["gst_certificate"]})
    assert bench.ai.reads > before


def test_hidden_orders_in_a_file_are_still_caught_and_not_mentioned(bench):
    user, sample = bench.new_vendor(), deepcopy(VENDORS["V1"])
    sample["files"]["gst_certificate"][0]["instructions"] = True
    answer = choose(bench, user, sample["files"]["gst_certificate"], "gst_certificate")
    assert answer["note"] == "" and "instructions" not in json.dumps(answer)
    assert send(bench, user, sample, choose_all(bench, user, sample))[1] == "review"


# ---------- when it can't ----------

def test_when_the_ai_is_down_they_type_and_send_as_before(bench):
    user = bench.new_vendor()
    bench.ai.down = True
    assert choose(bench, user, VENDORS["V1"]["files"]["pan_card"], "pan_card") == {"read": False, "fields": {}, "note": ""}
    bench.ai.down = False
    assert send(bench, user, VENDORS["V1"], {})[1] == "approved"


def test_limits_stop_the_filling_in_but_not_the_application(bench):
    user = bench.new_vendor()
    bench.settings.reads_each = 1
    files = VENDORS["V1"]["files"]
    assert choose(bench, user, files["pan_card"], "pan_card")["read"]
    assert not choose(bench, user, files["bank_proof"], "bank_proof")["read"]
    assert choose(bench, user, files["pan_card"], "pan_card")["read"]  # already known, so it's free
    assert send(bench, user, VENDORS["V1"], {})[1] == "approved"


def test_the_whole_site_has_a_limit_too(bench):
    bench.settings.reads_a_day = 1
    files = VENDORS["V1"]["files"]
    assert bench.cases.readings.on()
    assert choose(bench, bench.new_vendor(), files["pan_card"], "pan_card")["read"]
    assert not bench.cases.readings.on()
    assert not choose(bench, bench.new_vendor(), files["pan_card"], "pan_card")["read"]


def test_nothing_is_read_for_someone_who_already_applied(bench):
    user, _, _ = bench.submit(VENDORS["V1"])
    with pytest.raises(CaseError):
        choose(bench, user, VENDORS["V2"]["files"]["pan_card"], "pan_card")


# ---------- what the vendor and the log are told ----------

def test_a_wrong_file_is_pointed_out_before_sending(bench):
    user, files = bench.new_vendor(), VENDORS["V1"]["files"]
    assert choose(bench, user, files["pan_card"], "gst_certificate")["note"] == \
        "This looks like a PAN card. We need a GST certificate here."
    assert choose(bench, user, files["pan_card"], "combined")["note"] == ""


def test_the_log_never_says_a_copied_value_matches(bench):
    user, sample = bench.new_vendor(), VENDORS["V1"]
    found = {"gstin": {"value": sample["form"]["gstin"], "from": "gst_certificate"}} | choose_all(bench, user, sample)
    case_id, _ = send(bench, user, sample, found)
    assert said(bench, case_id, "H7.gstin") == "The GSTIN was filled in from the GST certificate"
    assert said(bench, case_id, "H4") == "The PAN was filled in from the GSTIN"
    assert said(bench, case_id, "H5") == "The state was filled in from the GSTIN"
    # The PAN came from the certificate, so comparing it with the PAN card is a real check.
    assert said(bench, case_id, "H7.pan") == "The PAN matches the document"
    assert said(bench, case_id, "H7.account") == "The account number matches the document. The IFSC was filled in from it"


def test_a_typed_form_reads_as_before(bench):
    _, case_id, _ = bench.submit(VENDORS["V1"])
    assert said(bench, case_id, "H7.gstin") == "The GSTIN matches the document"
    assert said(bench, case_id, "H4") == "The PAN inside the GSTIN matches"


def test_a_new_certificate_is_a_real_comparison_again(bench):
    user, sample = bench.new_vendor(), deepcopy(VENDORS["V3"])  # waits for another account
    found = choose_all(bench, user, sample)
    case_id, status = send(bench, user, sample, found)
    assert status == "waiting"
    bench.reply(user, case_id, files={"gst_certificate": sample["files"]["gst_certificate"]})
    assert said(bench, case_id, "H7.gstin") == "The GSTIN matches the document"


# ---------- through the web ----------

class Reader(TypedAI):
    def read_documents(self, path, filename, custom, careful=False, quick=False):
        self.reads += 1
        return [Doc("pan_card", {"pan": "AAACN0000A", "name": "NILGIRI"})]


def test_through_the_web(tmp_path, monkeypatch):
    monkeypatch.setitem(auth.HASH_COST, "n", 2**8)
    ai = Reader()
    app = create_app(Settings(db_path=tmp_path / "w.db", uploads=tmp_path / "uploads", demo=False), ai=ai, sleep=lambda s: None)
    app.state.accounts.create("vendor", "vendor", PASSWORD)
    client = TestClient(app)
    client.post("/api/sign-in", json={"uid": "vendor", "password": PASSWORD})
    assert client.get("/api/vendor/form").json()["reads_files"] is True

    def read(content, slot="pan_card"):
        return client.post("/api/vendor/read", data={"slot": slot}, files={"file": ("a.pdf", content)})
    assert read(pdf()).json()["fields"] == {"pan": {"value": "AAACN0000A", "from": "pan_card"}}
    assert read(b"not a pdf").status_code == read(pdf(locked=True)).status_code == read(pdf(), "supporting").status_code == 400
    assert not list(tmp_path.glob("uploads/*"))  # only the reading is kept
    assert client.post("/api/vendor/case", data={"form": json.dumps(VENDORS["V1"]["form"]), "slots": '["pan_card"]',
                                                 "filled": '{"pan": "pan_card", "account_number": "x", "state": ["y"]}'},
                       files=[("files", ("a.pdf", pdf()))]).status_code == 200
    assert ai.reads == 1
    with app.state.cases.db.read() as db:
        assert db.execute("SELECT filled FROM cases").fetchone()[0] == '{"pan": "pan_card"}'


def test_without_an_ai_the_page_does_not_promise_it(tmp_path):
    app = create_app(Settings(db_path=tmp_path / "w.db", uploads=tmp_path / "uploads", demo=False))
    assert app.state.cases.readings.on() is False


# ---------- the account number they type, beside their own cheque ----------

def test_a_typed_account_is_compared_with_the_cheque_without_showing_it(bench):
    user, sample = bench.new_vendor(), VENDORS["V1"]
    found, real = choose(bench, user, sample["files"]["bank_proof"], "bank_proof"), sample["form"]["account_number"]
    assert found["account_file"] and real not in json.dumps(found)
    reads, same = bench.ai.reads, lambda n, u=user, f=found["account_file"]: bench.cases.same_account(u, f, n)
    assert (same(real), same("00" + real), same(real[:-1] + "9")) == (True, True, False)
    assert bench.ai.reads == reads, "it costs no reading"
    assert same(real, bench.new_vendor()) is None and same(real, user, "unknown") is None


def test_when_the_cheque_cannot_be_read_nothing_is_said(bench):
    user = bench.new_vendor()
    blurred = choose(bench, user, [{"type": "cheque", "fields": {"account_number": None, "ifsc": "SIMB0000101"}, "instructions": False}], "bank_proof")
    assert blurred["account_file"] == ""
    assert choose(bench, user, VENDORS["V1"]["files"]["pan_card"], "pan_card")["account_file"] == ""


def test_the_warning_does_not_replace_the_check(bench):
    user, sample = bench.new_vendor(), VENDORS["V1"]
    wrong = sample | {"form": sample["form"] | {"account_number": "502749918999"}}
    _, case_id, status = bench.submit(wrong, user)
    assert status == "waiting" and any("account number you typed" in a for a in bench.cases.vendor_view(user)["to_do"])
