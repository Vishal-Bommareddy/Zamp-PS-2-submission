"""Sign-in, roles and uploads, through the real web server code."""
import io
import json
import sqlite3
import time

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pypdf import PdfWriter

from app import auth
from app.files import first_page
from app.main import create_app
from app.settings import Settings
from samples.vendors import VENDORS

PASSWORD = "a-long-test-password"


def pdf(locked=False) -> bytes:
    writer, out = PdfWriter(), io.BytesIO()
    writer.add_blank_page(100, 100)
    if locked:
        writer.encrypt("secret", algorithm="RC4-128")
    writer.write(out)
    return out.getvalue()


def png() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (10, 10)).save(out, "PNG")
    return out.getvalue()


def test_real_password_cost_works():
    assert auth.HASH_COST["n"] == 2**14
    assert auth.check_password(PASSWORD, auth.hash_password(PASSWORD))


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setitem(auth.HASH_COST, "n", 2**8)  # cheaper hashing, tests only
    app = create_app(Settings(db_path=tmp_path / "web.db", uploads=tmp_path / "uploads", demo=False), sleep=lambda s: None)
    for role in ("admin", "approver", "vendor"):
        app.state.accounts.create(role, role, PASSWORD)
    app.state.accounts.create("vendor2", "vendor", PASSWORD)
    return app


@pytest.fixture
def sign_in(app):
    def go(uid, password=PASSWORD):
        client = TestClient(app)
        answer = client.post("/api/sign-in", json={"uid": uid, "password": password})
        assert answer.status_code == 200, answer.text
        return client
    return go


def send(client, files=None, slots=None, form=None):
    files = [("a.pdf", pdf())] if files is None else files
    slots = ["combined"] * len(files) if slots is None else slots
    return client.post("/api/vendor/case",
                       data={"form": json.dumps(form or VENDORS["V1"]["form"]), "slots": json.dumps(slots)},
                       files=[("files", f) for f in files])


# Every route, and the only roles that may use it. A new route must be added here.
ROUTES = [
    ("GET", "/api/vendor/samples/{sample}/{name}", {"vendor"}), ("GET", "/api/vendor/form", {"vendor"}), ("GET", "/api/vendor/case", {"vendor"}),
    ("POST", "/api/vendor/case", {"vendor"}), ("POST", "/api/vendor/read", {"vendor"}), ("POST", "/api/vendor/account", {"vendor"}), ("GET", "/api/vendor/files/{upload_id}", {"vendor"}),
    ("POST", "/api/vendor/case/{case_id}/reply", {"vendor"}),
    ("GET", "/api/account", {"vendor", "approver", "admin"}), ("POST", "/api/account/keep", {"vendor", "approver", "admin"}),
    ("GET", "/api/samples", {"approver"}), ("POST", "/api/samples/check", {"approver"}), ("POST", "/api/samples/reset", {"approver"}), ("DELETE", "/api/vendor/account", {"vendor"}),
    ("GET", "/api/cases", {"approver", "admin"}), ("GET", "/api/compare", {"approver", "admin"}), ("GET", "/api/history", {"approver", "admin"}), ("GET", "/api/cases/{case_id}", {"approver", "admin"}),
    ("GET", "/api/cases/{case_id}/events", {"approver", "admin"}),
    ("GET", "/api/cases/{case_id}/files/{upload_id}", {"approver", "admin"}),
    ("POST", "/api/cases/{case_id}/decision", {"approver"}), ("POST", "/api/vendors", {"approver", "admin"}),
    ("GET", "/api/setup", {"admin"}), ("PUT", "/api/setup", {"admin"}), ("GET", "/api/users", {"admin"}),
    ("POST", "/api/users", {"admin"}), ("POST", "/api/users/{uid}/reset-password", {"admin"}),
    ("POST", "/api/reset-demo", {"admin"}),
]
FOR_EVERYONE = {"/api/demo", "/api/sign-in", "/api/sign-out", "/api/me", "/api/password", "/{page:path}"}


def test_every_route_is_in_the_table(app):
    real = {(m, r.path) for r in app.routes if hasattr(r, "methods") for m in r.methods - {"HEAD"}
            if r.path not in FOR_EVERYONE}
    assert real == {(m, p) for m, p, _ in ROUTES}


@pytest.mark.parametrize("method, path, allowed", ROUTES, ids=[f"{m} {p}" for m, p, _ in ROUTES])
def test_roles(app, sign_in, method, path, allowed):
    url = path.format(case_id=999, upload_id=999, uid="nobody", sample="x", name="y")
    assert TestClient(app).request(method, url).status_code == 401
    for uid in ("vendor", "approver", "admin"):
        code = sign_in(uid).request(method, url).status_code
        assert (code == 403) == (uid not in allowed), f"{uid} got {code}"


def test_vendor_cannot_reach_another_vendors_case(sign_in):
    case_id = send(sign_in("vendor")).json()["id"]
    other = sign_in("vendor2")
    assert other.post(f"/api/vendor/case/{case_id}/reply", data={"text": "hi"}).status_code == 404
    assert other.get("/api/vendor/case").json() is None


def test_without_an_ai_the_case_goes_to_a_person(sign_in):
    case_id = send(sign_in("vendor")).json()["id"]
    case = sign_in("approver").get(f"/api/cases/{case_id}").json()
    log = sign_in("approver").get(f"/api/cases/{case_id}/events").json()
    assert case["status"] == "review" and [e["kind"] for e in log].count("decision") == 3
    assert case["actions"] == ["approve", "reject", "ask", "close"]
    assert sign_in("admin").get(f"/api/cases/{case_id}").json()["actions"] == []


def test_five_wrong_passwords_lock_the_account(app):
    client = TestClient(app)
    for _ in range(5):
        assert client.post("/api/sign-in", json={"uid": "vendor", "password": "wrong"}).status_code == 400
    answer = client.post("/api/sign-in", json={"uid": "vendor", "password": PASSWORD})
    assert answer.status_code == 400 and "15 minutes" in answer.json()["detail"]


def test_wrong_id_and_wrong_password_look_the_same(app):
    client = TestClient(app)
    a = client.post("/api/sign-in", json={"uid": "vendor", "password": "wrong"}).json()
    b = client.post("/api/sign-in", json={"uid": "nobody", "password": "wrong"}).json()
    assert a == b


def test_temporary_password_must_be_changed(app, sign_in):
    made = sign_in("approver").post("/api/vendors", json={"uid": "New.Vendor"}).json()
    client = sign_in(made["uid"], made["temporary_password"])
    assert client.get("/api/vendor/case").status_code == 403
    changed = client.post("/api/password", json={"current": made["temporary_password"], "new": "another-long-one"})
    assert changed.status_code == 200
    assert client.get("/api/me").status_code == 401  # signed out everywhere
    assert sign_in(made["uid"], "another-long-one").get("/api/vendor/case").status_code == 200


def test_approver_cannot_create_a_approver(sign_in):
    made = sign_in("approver").post("/api/vendors", json={"uid": "sneaky", "role": "admin"}).json()
    assert sign_in("sneaky", made["temporary_password"]).get("/api/me").json()["role"] == "vendor"


def test_passwords_and_sessions_are_not_stored_as_text(app, sign_in):
    token = sign_in("vendor").cookies["session"]
    with app.state.accounts.db.open() as db:
        stored = str([tuple(r) for t in ("users", "sessions") for r in db.execute(f"SELECT * FROM {t}")])
    assert PASSWORD not in stored and token not in stored


@pytest.mark.parametrize("name, content, message", [
    ("a.pdf", b"", "empty"), ("a.pdf", b"hello", "isn't a PDF"), ("photo.heic", b"\0\0\0\x18ftypheic", "isn't a PDF"),
    ("a.pdf", b"%PDF-1.7 broken", "damaged"), ("a.png", b"\x89PNG\r\n\x1a\nbroken", "damaged"),
    ("a.pdf", b"%PDF-" + b"0" * (5 * 1024 * 1024), "larger than 5 MB")])
def test_bad_files_are_refused(sign_in, name, content, message):
    answer = send(sign_in("vendor"), [(name, content)])
    assert answer.status_code == 400 and message in answer.json()["detail"]


def test_locked_pdf_is_refused(sign_in):
    answer = send(sign_in("vendor"), [("a.pdf", pdf(locked=True))])
    assert answer.status_code == 400 and "password-protected" in answer.json()["detail"]


def test_file_names_cannot_escape_the_folder(app, sign_in, tmp_path):
    case_id = send(sign_in("vendor"), [("../../evil.png", png())]).json()["id"]
    saved = list((tmp_path / "uploads").iterdir())
    assert len(saved) == 1 and saved[0].suffix == ".png" and "evil" not in saved[0].name
    assert sign_in("approver").get(f"/api/cases/{case_id}/files/1").content == png()


def test_refused_submission_leaves_no_files(sign_in, tmp_path):
    client = sign_in("vendor")
    send(client)
    before = len(list((tmp_path / "uploads").iterdir()))
    assert send(client).status_code == 400  # already has an application
    assert len(list((tmp_path / "uploads").iterdir())) == before


def test_admin_changes_the_form(sign_in):
    admin = sign_in("admin")
    setup = admin.get("/api/setup").json()["presets"]["flexible"]
    setup["custom"] = [{"id": "iso", "label": "ISO certificate", "rule": "Must not be expired"}]
    assert admin.put("/api/setup", json=setup).status_code == 200
    form = sign_in("vendor").get("/api/vendor/form").json()
    assert form["business_proof"]["must"] == [] and form["custom"][0]["label"] == "ISO certificate"
    setup["bank_check"] = False  # there is no such switch
    assert admin.put("/api/setup", json=setup).status_code == 422


def test_reset_demo_removes_cases_and_files(sign_in, tmp_path):
    send(sign_in("vendor"))
    assert sign_in("admin").post("/api/reset-demo").status_code == 200
    assert not list((tmp_path / "uploads").iterdir())
    assert sign_in("vendor").get("/api/vendor/case").json() is None


# ---------- the demo buttons ----------

@pytest.fixture
def demo(tmp_path, monkeypatch):
    monkeypatch.setitem(auth.HASH_COST, "n", 2**8)
    return create_app(Settings(db_path=tmp_path / "demo.db", uploads=tmp_path / "uploads", demo=True,
                               demo_visitors_a_day=2), sleep=lambda s: None)


def visit(app, role, client=None, **more):
    client = client or TestClient(app)
    return client, client.post("/api/demo", json={"role": role} | more)


def listed(client):
    return {c["id"]: c["status"] for group in client.get("/api/cases").json().values() for c in group}


def test_the_demo_is_closed_unless_switched_on(app):
    client, answer = visit(app, "vendor")
    assert client.get("/api/demo").json() == {"on": False}
    assert answer.status_code == 400 and client.get("/api/me").status_code == 401


def test_a_visitor_can_apply_review_it_and_come_back(demo):
    client, answer = visit(demo, "vendor")
    assert client.get("/api/demo").json() == {"on": True, "back": []}
    guest = answer.json()["uid"]
    client.post("/api/sign-out")
    assert visit(demo, "vendor", client)[1].json()["uid"] == guest, "nothing sent yet, so no need for another vendor"
    case_id = send(client).json()["id"]
    client.post("/api/sign-out")
    assert client.get("/api/me").status_code == 401
    visit(demo, "approver", client)
    assert case_id in listed(client)
    client.post("/api/sign-out")
    assert client.get("/api/demo").json()["back"] == ["nilgiri.office.supplies"]
    assert visit(demo, "vendor", client, back="nilgiri.office.supplies")[1].status_code == 200
    assert client.get("/api/vendor/case").json()["id"] == case_id
    assert demo.state.cases.events(case_id)[0]["actor"] == "nilgiri.office.supplies"
    client.post("/api/sign-out")
    assert visit(demo, "vendor", client)[1].json()["uid"].startswith("guest-")
    assert client.get("/api/vendor/case").json() is None


def test_a_demo_vendor_can_sign_in_again_from_anywhere(demo):
    client, _ = visit(demo, "vendor")
    assert client.get("/api/account").json()["named"] is False
    case_id = send(client).json()["id"]
    own = client.get("/api/account").json()
    assert own["uid"] == "nilgiri.office.supplies" and own["named"]
    assert "password" not in client.get("/api/me").json() and "shown_password" not in client.get("/api/me").json()
    elsewhere = TestClient(demo)
    assert elsewhere.post("/api/sign-in", json={"uid": own["uid"], "password": own["password"]}).status_code == 200
    assert elsewhere.get("/api/vendor/case").json()["id"] == case_id
    other, _ = visit(demo, "vendor")
    send(other)
    assert other.get("/api/account").json()["uid"] == "nilgiri.office.supplies.2"


@pytest.mark.parametrize("business, uid", [("Admin", "admin.2"), ("Approver!", "approver.2"), ("Café & Co", "cafe.co"),
                                           ("शर्मा", "vendor."), ("X" * 80, "x" * 30),
                                           ("Deccan Test Traders Private Limited", "deccan.test.traders.private"),
                                           ("A" * 30 + " Ltd", "a" * 30)])
def test_a_demo_vendor_never_takes_a_staff_name(demo, business, uid):
    client, _ = visit(demo, "vendor")
    send(client, form=VENDORS["V1"]["form"] | {"business_name": business})
    got = client.get("/api/me").json()["uid"]
    assert got.startswith(uid) if uid == "vendor." else got == uid
    assert client.get("/api/me").json()["role"] == "vendor"


def test_a_demo_vendor_can_delete_what_they_sent(demo):
    client, _ = visit(demo, "vendor")
    case_id, own = send(client).json()["id"], client.get("/api/account").json()
    uploads = demo.state.cases.settings.uploads
    assert [p for p in uploads.rglob("*") if p.is_file()]
    with demo.state.cases.db.open() as db:
        db.execute("UPDATE cases SET status = 'checking' WHERE id = ?", [case_id])
    assert client.delete("/api/vendor/account").status_code == 400, "not while it is being checked"
    with demo.state.cases.db.open() as db:
        db.execute("UPDATE cases SET status = 'review' WHERE id = ?", [case_id])
    assert client.delete("/api/vendor/account").json() == {"ok": True}
    assert client.get("/api/me").status_code == 401 and client.get("/api/demo").json()["back"] == []
    assert not [p for p in uploads.rglob("*") if p.is_file()]
    assert TestClient(demo).post("/api/sign-in", json={"uid": own["uid"], "password": own["password"]}).status_code == 400
    visit(demo, "approver", client)
    assert client.get(f"/api/cases/{case_id}").status_code == 404


def test_an_approver_can_send_a_sample_and_switch_to_its_vendor(demo):
    client, _ = visit(demo, "approver")
    me, stories = client.get("/api/me").json()["uid"], client.get("/api/samples").json()
    assert [s["id"] for s in stories] == ["clean", "wrong_document", "brother", "caterer"] and not stories[0]["used"]
    case_id = client.post("/api/samples/check", json={"story": "brother"}).json()["id"]
    assert client.get("/api/me").json()["uid"] == me, "still the approver"
    seen = client.get(f"/api/cases/{case_id}").json()
    assert len(seen["uploads"]) == 3 and seen["form"]["business_name"] and seen["other_side"]
    ready_made = next(i for i in listed(client) if i != case_id) if len(listed(client)) > 1 else None
    assert ready_made is None or client.get(f"/api/cases/{ready_made}").json()["other_side"] == ""
    assert visit(demo, "vendor", client, back=seen["other_side"])[1].status_code == 200
    assert client.get("/api/vendor/case").json()["id"] == case_id
    assert client.post("/api/samples/check", json={"story": "clean"}).status_code == 403
    visit(demo, "approver", client)
    assert client.post("/api/samples/check", json={"story": "nope"}).status_code == 404


def test_only_visitors_get_samples_to_check(sign_in):
    client = sign_in("approver")
    assert client.get("/api/samples").status_code == 400
    assert client.post("/api/samples/check", json={"story": "clean"}).status_code == 400


def test_a_real_vendor_cannot_see_a_password_or_delete_themselves(sign_in):
    client = sign_in("vendor")
    case_id = send(client).json()["id"]
    assert client.get("/api/account").status_code == 400
    assert client.delete("/api/vendor/account").status_code == 400
    assert client.get("/api/vendor/case").json()["id"] == case_id


def test_two_visitors_do_not_share_a_vendor(demo):
    first, _ = visit(demo, "vendor")
    case_id = send(first).json()["id"]
    second, _ = visit(demo, "vendor")
    assert second.get("/api/vendor/case").json() is None
    assert second.post(f"/api/vendor/case/{case_id}/reply", data={"text": "hi"}).status_code == 404


def test_the_demo_never_opens_the_admin_and_has_limits(demo):
    assert visit(demo, "admin")[1].status_code == 400
    client, _ = visit(demo, "approver")
    assert client.get("/api/setup").status_code == 403
    assert client.post("/api/reset-demo").status_code == 403
    assert client.post("/api/password", json={"current": "x", "new": PASSWORD}).status_code == 400
    assert [visit(demo, "vendor")[1].status_code for _ in range(2)] == [200, 400], "two visitors a day here"


@pytest.mark.parametrize("live, expected", [(False, 200), (True, 400)])
def test_simple_passwords_work_on_a_laptop_but_never_on_the_live_site(tmp_path, monkeypatch, live, expected):
    monkeypatch.setitem(auth.HASH_COST, "n", 2**8)
    for role in ("ADMIN", "APPROVER", "VENDOR"):
        monkeypatch.setenv(f"{role}_UID", role.lower())
        monkeypatch.setenv(f"{role}_PASSWORD", role.lower())
    settings = Settings(db_path=tmp_path / "x.db", uploads=tmp_path / "uploads", secure_cookie=live, demo=False)
    with TestClient(create_app(settings, sleep=lambda s: None)) as client:  # runs the start-up step
        for uid in ("admin", "approver", "vendor"):
            assert client.post("/api/sign-in", json={"uid": uid, "password": uid}).status_code == expected


def test_setting_a_password_on_the_server(app):
    from app.set_password import set_password
    accounts = app.state.accounts
    assert set_password(accounts, "boss", "admin", PASSWORD) == "Created boss"
    assert set_password(accounts, "boss", "admin", PASSWORD + "2") == "New password set for boss"
    client = TestClient(app)
    assert client.post("/api/sign-in", json={"uid": "boss", "password": PASSWORD}).status_code == 400
    assert client.post("/api/sign-in", json={"uid": "boss", "password": PASSWORD + "2"}).json()["role"] == "admin"
    for uid, role, password in (("boss", "admin", "short"), ("boss", "approver", PASSWORD), ("admin2", "admin", "admin2")):
        with pytest.raises(auth.AuthError):
            set_password(accounts, uid, role, password)


def test_photos_are_opened_one_at_a_time(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from time import sleep
    from app import files
    open_now, most, real = [], [], files.Image.open

    def slow(*args, **more):
        open_now.append(1)
        most.append(len(open_now))
        sleep(0.03)
        open_now.pop()
        return real(*args, **more)
    monkeypatch.setattr(files.Image, "open", slow)
    with ThreadPoolExecutor(4) as pool:
        assert set(pool.map(lambda _: files.check_file("a.png", png(), 5), range(4))) == {".png"}
    assert max(most) == 1


def test_pages_open_while_someone_else_is_saving(sign_in):
    vendor = sign_in("vendor")
    case_id = send(vendor).json()["id"]
    approver, db = sign_in("approver"), vendor.app.state.cases.db
    approver.get(f"/api/cases/{case_id}")  # the newest message is noted once, on the first look
    with db.open():  # holds the lock until the end of this block
        start = time.monotonic()
        for client, path in ((approver, "cases"), (approver, "compare"), (approver, f"cases/{case_id}"),
                             (approver, f"cases/{case_id}/events"), (vendor, "vendor/case"), (vendor, "vendor/form")):
            assert client.get(f"/api/{path}").status_code == 200
        assert time.monotonic() - start < 5  # waiting for the lock would take 15 seconds each


def test_a_page_that_only_looks_cannot_write(sign_in):
    db = sign_in("vendor").app.state.cases.db
    with pytest.raises(sqlite3.OperationalError), db.read() as conn:
        conn.execute("DELETE FROM cases")


def test_a_pdf_shows_its_first_page_only_to_those_who_may_open_it(sign_in):
    first, second = sign_in("vendor"), sign_in("vendor2")
    case_id = send(first, [("a.pdf", pdf())]).json()["id"]
    upload = first.get("/api/vendor/case").json()["files"][0]["id"]
    mine, theirs = f"/api/vendor/files/{upload}?preview=1", f"/api/cases/{case_id}/files/{upload}?preview=1"
    for answer in (first.get(mine), sign_in("approver").get(theirs)):
        assert answer.headers["content-type"] == "image/jpeg" and answer.content.startswith(b"\xff\xd8\xff")
    assert second.get(mine).status_code == 404 and first.get(theirs).status_code == 403


def test_a_pdf_that_cannot_be_drawn_is_simply_missing(tmp_path):
    broken = tmp_path / "broken.pdf"
    broken.write_bytes(b"%PDF-1.7 broken")
    assert first_page(str(broken)) is None


def test_a_vendor_opens_only_their_own_files(sign_in):
    first, second = sign_in("vendor"), sign_in("vendor2")
    send(first), send(second)
    own = [c.get("/api/vendor/case").json()["files"][0]["id"] for c in (first, second)]
    assert first.get(f"/api/vendor/files/{own[0]}").content.startswith(b"%PDF")
    for client, upload in ((first, own[1]), (second, own[0]), (first, 999)):
        assert client.get(f"/api/vendor/files/{upload}").status_code == 404
    assert sign_in("approver").get(f"/api/vendor/files/{own[0]}").status_code == 403
