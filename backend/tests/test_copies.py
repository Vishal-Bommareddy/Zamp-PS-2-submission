"""Private copies: what one visitor does must never show anywhere else."""
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import auth
from app.copies import SHARED, TEMPLATE
from app.db import now, stamp
from app.main import create_app
from app.settings import Settings
from samples.vendors import VENDORS
from tests.test_web import PASSWORD, ROUTES, listed, send, visit

NAMES = {"V1": "nilgiri.office.supplies", "V7": "trident.pumps", "V9": "orchid.labs"}


@pytest.fixture
def site(tmp_path, monkeypatch):
    """A site with three sample cases, a real approver and a real admin."""
    monkeypatch.setitem(auth.HASH_COST, "n", 2**8)
    app = create_app(Settings(db_path=tmp_path / "x.db", uploads=tmp_path / "uploads", demo=True), sleep=lambda s: None)
    accounts = app.state.accounts
    accounts.create("boss", "approver", PASSWORD)
    accounts.create("owner", "admin", PASSWORD)
    for key, uid in NAMES.items():
        accounts.create(uid, "vendor", PASSWORD)
        assert send(real(app, uid), form=VENDORS[key]["form"]).status_code == 200
    accounts.copies.prepare()
    return app


def real(app, uid):
    client = TestClient(app)
    assert client.post("/api/sign-in", json={"uid": uid, "password": PASSWORD}).status_code == 200
    return client


def decide(client, case_id, action="reject"):
    return client.post(f"/api/cases/{case_id}/decision", json={"action": action, "reason": "r", "message": "m",
                                                              "confirm_failed_checks": True})


def files(app):
    return {p for p in Path(app.state.cases.settings.uploads).rglob("*") if p.is_file()}


def test_each_visitor_has_their_own_samples_and_decisions(site):
    boss, (asha, _), (rohan, _) = real(site, "boss"), visit(site, "approver"), visit(site, "approver")
    before = {id(c): listed(c) for c in (boss, asha, rohan)}
    assert [len(b) for b in before.values()] == [3, 3, 3]
    assert not (before[id(boss)].keys() & before[id(asha)].keys()) and not (before[id(asha)].keys() & before[id(rohan)].keys())
    for case_id in listed(asha):
        assert decide(asha, case_id).status_code == 200
    assert set(listed(asha).values()) == {"rejected"}
    assert listed(rohan) == before[id(rohan)] and listed(boss) == before[id(boss)]


def test_a_visitor_is_offered_a_sample_vendor_and_can_fetch_only_its_files(site):
    vendor, _ = visit(site, "vendor")
    offered = vendor.get("/api/vendor/form").json()["samples"]
    assert [s["id"] for s in offered] == ["clean", "wrong_document", "brother", "caterer"]
    clean = offered[0]
    for name in clean["files"].values():
        assert vendor.get(f"/api/vendor/samples/{clean['vendor']}/{name}").status_code == 200
    for path in (f"{clean['vendor']}/index.json", "../simulated.json", "x/gst_certificate.pdf", f"{clean['vendor']}/..%2Findex.json"):
        assert vendor.get(f"/api/vendor/samples/{path}").status_code == 404
    assert send(vendor, form=clean["form"]).status_code == 200
    assert vendor.get("/api/vendor/case").json()["demo"]["known"]
    other = visit(site, "vendor")[0].get("/api/vendor/form").json()["samples"][0]
    assert other["vendor"] == clean["vendor"] and not other["used"], "another visitor's choice doesn't matter"


def test_a_made_up_gstin_gets_the_demo_message(site):
    vendor, _ = visit(site, "vendor")
    send(vendor, form=VENDORS["V1"]["form"] | {"gstin": "29AAACZ9999Z1Z5"})
    assert vendor.get("/api/vendor/case").json()["demo"] == {"known": False, "fix": None}


def test_nobody_can_open_a_case_from_another_copy(site):
    """Every address that takes a case number, tried by everyone it doesn't belong to."""
    boss, owner, (asha, _), (rohan, _) = real(site, "boss"), real(site, "owner"), visit(site, "approver"), visit(site, "approver")
    with site.state.cases.db.open() as db:
        template = [r["id"] for r in db.execute("SELECT id FROM cases WHERE space = ?", [TEMPLATE])]
    everyone = {"shared": (boss, owner), "asha": (asha,), "rohan": (rohan,)}
    addresses = [(m, p) for m, p, who in ROUTES if "/api/cases/{case_id}" in p]
    assert len(addresses) == 4
    for name, clients in everyone.items():
        hidden = template + [i for other, (first, *_) in everyone.items() if other != name for i in listed(first)]
        assert len(hidden) == 9
        for client in clients:
            for case_id in hidden:
                upload = client.app.state.cases._uploads  # the right upload number still doesn't help
                with site.state.cases.db.open() as db:
                    upload_id = upload(db, case_id)[0]["id"]
                for method, path in addresses:
                    body = {"json": {"action": "reject", "reason": "r", "message": "m"}} if method == "POST" else {}
                    code = client.request(method, path.format(case_id=case_id, upload_id=upload_id), **body).status_code
                    assert code == (403 if client is owner and method == "POST" else 404)
    assert asha.get(f"/api/cases/{min(listed(asha))}").status_code == 200


def test_what_a_visitor_sends_stays_in_their_copy(site):
    asha, _ = visit(site, "vendor")
    case_id = send(asha, form=VENDORS["V8"]["form"]).json()["id"]
    assert asha.get("/api/me").json()["uid"] == "blue.hill.traders"
    visit(site, "approver", asha)
    assert case_id in listed(asha) and len(listed(asha)) == 4
    for other in (real(site, "boss"), visit(site, "approver")[0]):
        assert len(listed(other)) == 3 and len(other.get("/api/compare").json()) == 3


def test_the_same_documents_from_two_visitors_are_not_duplicates(site):
    found = []
    for _ in range(2):
        client, _ = visit(site, "vendor")
        case_id = send(client, form=VENDORS["V4"]["form"]).json()["id"]
        visit(site, "approver", client)
        found.append(client.get(f"/api/cases/{case_id}").json())
    for case in found:
        with site.state.cases.db.open() as db:
            assert db.execute("SELECT linked FROM cases WHERE id = ?", [case["id"]]).fetchone()[0] == "[]"
        assert not any("same" in a["detail"] and a.get("link") for a in case["answers"])


def test_resetting_puts_back_only_the_samples(site):
    asha, _ = visit(site, "vendor")
    own = send(asha, form=VENDORS["V8"]["form"]).json()["id"]
    visit(site, "approver", asha)
    fresh = sorted(s for i, s in listed(asha).items() if i != own)
    for case_id in listed(asha):
        decide(asha, case_id)
    stored = files(site)
    assert asha.post("/api/samples/reset", json={}).status_code == 200
    now_there = listed(asha)
    assert now_there[own] == "rejected" and sorted(s for i, s in now_there.items() if i != own) == fresh
    assert files(site) == stored, "the samples' files are shared, so they must survive"
    sample = next(i for i in now_there if i != own)
    upload = asha.get(f"/api/cases/{sample}").json()["uploads"][0]["id"]
    assert asha.get(f"/api/cases/{sample}/files/{upload}").status_code == 200
    assert real(site, "boss").post("/api/samples/reset", json={}).status_code == 400, "only for visitors"


def test_a_copy_nobody_kept_goes_after_a_day_and_a_kept_one_stays(site):
    before = files(site)
    (gone, _), (kept, _) = visit(site, "vendor"), visit(site, "vendor")
    send(gone, form=VENDORS["V8"]["form"]), send(kept, form=VENDORS["V4"]["form"])
    details = kept.get("/api/account").json()
    assert details["kept"] is False and kept.post("/api/account/keep").status_code == 200
    assert kept.get("/api/account").json()["kept"] is True
    copies = site.state.accounts.copies
    assert copies.clean() == 0, "both were used just now"
    with site.state.cases.db.open() as db:
        db.execute("UPDATE spaces SET last_used = ?", [stamp(now() - timedelta(hours=25))])
        db.execute("UPDATE cases SET status = 'review' WHERE status IN ('checking', 'retrying')")
    assert copies.clean() == 1
    assert gone.get("/api/me").status_code == 401 and gone.get("/api/demo").json()["back"] == []
    assert len(files(site) - before) == 1, "only the kept vendor's file is left"
    elsewhere = TestClient(site)
    assert elsewhere.post("/api/sign-in", json={"uid": details["uid"], "password": details["password"]}).status_code == 200
    assert elsewhere.get("/api/vendor/case").json() is not None
    visit(site, "approver", elsewhere)
    assert len(listed(elsewhere)) == 4, "signing in with a kept password brings the whole copy to the new browser"
    assert len(listed(real(site, "boss"))) == 3


def test_using_a_copy_keeps_it_alive(site):
    asha, _ = visit(site, "approver")
    with site.state.cases.db.open() as db:
        db.execute("UPDATE spaces SET last_used = ?", [stamp(now() - timedelta(hours=23))])
    asha.get("/api/cases")
    with site.state.cases.db.open() as db:
        assert db.execute("SELECT last_used FROM spaces").fetchone()[0] > stamp(now() - timedelta(minutes=1))


def test_a_visitor_can_invite_vendors_into_their_own_copy(site):
    asha, _ = visit(site, "approver")
    made = asha.post("/api/vendors", json={"uid": "my.friend"}).json()
    friend = TestClient(site)
    assert friend.post("/api/sign-in", json={"uid": "my.friend", "password": made["temporary_password"]}).json()["must_change"]
    friend.post("/api/password", json={"current": made["temporary_password"], "new": PASSWORD})
    friend = real(site, "my.friend")
    case_id = send(friend, form=VENDORS["V8"]["form"]).json()["id"]
    assert case_id in listed(asha) and case_id not in listed(real(site, "boss"))
    assert friend.get("/api/account").status_code == 400 and friend.delete("/api/vendor/account").status_code == 400
    assert friend.get("/api/demo").json()["back"] == [], "an invited vendor must not get into the inviter's copy"
    visit(site, "approver", friend)
    assert case_id not in listed(friend)
    assert "my.friend" not in [u["uid"] for u in real(site, "owner").get("/api/users").json()]
    assert asha.post("/api/vendors", json={"uid": "admin"}).status_code == 400, "a staff name stays free for the owner"
    codes = [asha.post("/api/vendors", json={"uid": f"friend{n}"}).status_code for n in range(5)]
    assert codes == [200, 200, 200, 200, 400]


def test_no_email_is_sent_from_a_copy(site):
    sent = []
    site.state.cases.mailer = type("Mail", (), {"send": lambda self, subject, body: sent.append(subject)})()
    asha, _ = visit(site, "approver")
    for case_id in listed(asha):
        decide(asha, case_id, "approve")
    site.state.cases.send_emails()
    with site.state.cases.db.open() as db:
        spaces = {r[0] for r in db.execute("SELECT cases.space FROM emails JOIN cases ON cases.id = case_id WHERE emails.status = 'sent'")}
    assert spaces <= {SHARED, TEMPLATE}
    case = asha.get(f"/api/cases/{min(listed(asha))}").json()
    assert {e["status"] for e in case["emails"]} == {"private"}


def test_starting_again_clears_every_copy_and_brings_the_samples_back(site):
    boss, (asha, _) = real(site, "boss"), visit(site, "vendor")
    send(asha, form=VENDORS["V8"]["form"])
    asha.post("/api/account/keep")
    fresh = sorted(listed(boss).values())
    for case_id in listed(boss):
        decide(boss, case_id)
    assert real(site, "owner").post("/api/reset-demo").status_code == 200
    assert sorted(listed(boss).values()) == fresh and asha.get("/api/me").status_code == 401
    assert len(files(site)) == 3


def test_a_sample_vendor_sees_only_the_shared_case(site):
    visit(site, "approver")
    shared = listed(real(site, "boss"))
    assert real(site, "orchid.labs").get("/api/vendor/case").json()["id"] in shared


def test_a_copy_looks_exactly_like_the_original(site):
    boss, (asha, _) = real(site, "boss"), visit(site, "approver")
    same = ("status", "form", "story", "answers", "failed_checks", "suggested", "decided_by")
    pairs = list(zip(sorted(listed(boss)), sorted(listed(asha))))
    for a, b in pairs:
        one, two = boss.get(f"/api/cases/{a}").json(), asha.get(f"/api/cases/{b}").json()
        assert {k: one[k] for k in same} == {k: two[k] for k in same}
        assert [m["text"] for m in one["messages"]] == [m["text"] for m in two["messages"]]
        log = lambda c, i: [(e["kind"], e["text"], e["created_at"]) for e in c.get(f"/api/cases/{i}/events").json()]
        assert log(boss, a) == log(asha, b)


def test_a_vendor_cannot_open_a_file_from_another_copy(site):
    (first, _), (second, _) = visit(site, "vendor"), visit(site, "vendor")
    send(first), send(second)
    theirs = second.get("/api/vendor/case").json()["files"][0]["id"]
    assert second.get(f"/api/vendor/files/{theirs}").status_code == 200
    assert first.get(f"/api/vendor/files/{theirs}").status_code == 404
    # A sample vendor's cases exist in every copy, but the vendor belongs to the shared one.
    with site.state.cases.db.open() as db:
        copied = db.execute("SELECT uploads.id FROM uploads JOIN cases ON cases.id = case_id JOIN users ON users.id = vendor_id "
                            "WHERE users.uid = 'orchid.labs' AND cases.space NOT IN ('', 'samples')").fetchone()[0]
    orchid = real(site, "orchid.labs")
    shared = orchid.get("/api/vendor/case").json()["files"][0]["id"]
    assert [orchid.get(f"/api/vendor/files/{i}").status_code for i in (shared, copied)] == [200, 404]
