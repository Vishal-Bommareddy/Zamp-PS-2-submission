"""The web server. Every route states which role may use it.

Run from the backend folder:  .venv\\Scripts\\python -m uvicorn app.main:app
"""
import json
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from threading import Event, Thread

from fastapi import BackgroundTasks, Cookie, Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .ai import NoAI
from .auth import TICKET_DAYS, Accounts, AuthError
from .cases import SUPPORTING, CaseError, Cases, NotFound
from .copies import remove
from .db import Database
from .demo_samples import DemoSamples
from .files import FileError, check_file, first_page, store_file
from .form_setup import PRESETS, PROOF_LABELS, FormSetup
from .gemini import DEFAULT_MODEL, GeminiAI
from .ids import GST_STATES
from .lookups import SimulatedLookups
from .mail import connect_mail
from .settings import Settings
from .tax_ids import COUNTRIES

log = logging.getLogger(__name__)
COOKIE, TICKET = "session", "guest"
FRONTEND = Path(__file__).resolve().parent.parent.parent / "frontend"
SLOTS = {"gst_certificate", "pan_card", "bank_proof", "shop_licence", "combined", SUPPORTING}


def show(path: str, preview: bool) -> Response:
    """The file itself, or a picture of it for the page."""
    if not preview or not path.endswith(".pdf"):
        return FileResponse(path)
    picture = first_page(path)
    if not picture:
        raise NotFound
    return Response(picture, media_type="image/jpeg")


class SignIn(BaseModel):
    uid: str
    password: str


class TryDemo(BaseModel):
    role: str
    back: str = ""


class TypedAccount(BaseModel):
    file: str
    number: str


class Sample(BaseModel):
    story: str


class NewPassword(BaseModel):
    current: str
    new: str


class NewUser(BaseModel):
    uid: str
    role: str = "vendor"


class ApproverAction(BaseModel):
    action: str
    reason: str
    message: str = ""
    confirm_failed_checks: bool = False


def connect_ai():
    key = (os.getenv("GEMINI_API_KEY") or "").strip()
    if not key:
        log.warning("No GEMINI_API_KEY in backend/.env, so every case will go to a person")
        return NoAI()
    return GeminiAI(key, os.getenv("GEMINI_MODEL") or DEFAULT_MODEL, int(os.getenv("GEMINI_PER_MINUTE") or 14))


def create_app(settings: Settings | None = None, lookups=None, ai=None, sleep=None, mailer=None) -> FastAPI:
    settings = settings or Settings()
    db = Database(settings.db_path)
    accounts = Accounts(db, settings)
    cases = Cases(db, settings, lookups or SimulatedLookups(), ai or NoAI(), mailer=mailer, **({"sleep": sleep} if sleep else {}))

    samples = DemoSamples(settings.demo and getattr(cases.lookups, "simulated", False))

    @asynccontextmanager
    async def lifespan(_app):
        for role in ("admin", "approver", "vendor"):  # demo accounts come from .env only
            uid, password = os.getenv(f"{role.upper()}_UID"), os.getenv(f"{role.upper()}_PASSWORD")
            if uid and password and not accounts.exists(uid):
                try:  # simple passwords are fine on a laptop, never on the live site
                    accounts.create(uid, role, password, simple_ok=not settings.secure_cookie)
                except AuthError as problem:
                    log.error("The %s account from .env wasn't created: %s", role, problem)
        accounts.copies.prepare()
        accounts.copies.clean()
        stopped_midway = cases.unfinished()
        if stopped_midway:
            Thread(target=lambda: [work_on(i) for i in stopped_midway], daemon=True).start()
        closing = Event()

        def tidy():
            while not closing.wait(1800):
                try:
                    accounts.copies.clean()
                except Exception:  # try again in half an hour
                    log.exception("Couldn't clear old copies")
        Thread(target=tidy, daemon=True).start()
        yield
        closing.set()

    def work_on(case_id: int):
        cases.process(case_id)
        cases.send_emails(case_id)

    app = FastAPI(title="Arka", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.accounts, app.state.cases = accounts, cases

    # ---------- errors ----------

    for error in (AuthError, CaseError, FileError):
        @app.exception_handler(error)
        async def refuse(_request, exc):
            return JSONResponse({"detail": str(exc)}, status_code=400)

    @app.exception_handler(NotFound)
    async def missing(_request, _exc):
        return JSONResponse({"detail": "Not found"}, status_code=404)

    @app.middleware("http")
    async def headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "SAMEORIGIN"  # PDFs open inside our own page
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; "
            "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'self'")
        response.headers["Referrer-Policy"] = "same-origin"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        else:
            response.headers["Cache-Control"] = "no-cache"  # always check for a newer version
        return response

    # ---------- who is asking ----------

    def signed_in(session: str | None = Cookie(None)) -> dict:
        user = accounts.who(session)
        if not user:
            raise HTTPException(401, "Please sign in")
        return user

    def role(*allowed: str):
        def check(user: dict = Depends(signed_in)) -> dict:
            if user["must_change"]:
                raise HTTPException(403, "Please change your temporary password first")
            if user["role"] not in allowed:
                raise HTTPException(403, "Your account can't do this")
            return user
        return check

    vendor, approver, admin = role("vendor"), role("approver"), role("admin")
    staff = role("approver", "admin")

    # A case in another copy answers "not found", whoever asks.
    def may_see(case_id: int, user: dict = Depends(staff)) -> dict:
        cases.check_space(case_id, user["space"])
        return user

    def may_decide(case_id: int, user: dict = Depends(approver)) -> dict:
        cases.check_space(case_id, user["space"])
        return user

    # ---------- signing in ----------

    private = {"httponly": True, "samesite": "strict", "secure": settings.secure_cookie}

    def remember(response: Response, ticket: str):
        response.set_cookie(TICKET, ticket, max_age=TICKET_DAYS * 86400, path="/api/demo", **private)

    def start(response: Response, token: str):
        response.set_cookie(COOKIE, token, max_age=settings.session_hours * 3600, **private)

    @app.post("/api/sign-in")
    def sign_in(body: SignIn, response: Response):
        token, user = accounts.sign_in(body.uid, body.password)
        start(response, token)
        if ticket := accounts.ticket_of(user):
            remember(response, ticket)
        return user

    @app.get("/api/demo")
    def demo(guest: str | None = Cookie(None)):
        return {"on": True, "back": accounts.can_go_back(guest)} if settings.demo else {"on": False}

    @app.post("/api/demo")
    def try_demo(body: TryDemo, response: Response, guest: str | None = Cookie(None)):
        token, user, ticket = accounts.try_demo(body.role, guest, body.back)
        start(response, token)
        remember(response, ticket)
        return user

    @app.get("/api/samples")
    def offered(user: dict = Depends(approver)):
        accounts.only_visitor(user)
        return [{k: s[k] for k in ("id", "title", "about", "used")} for s in samples.offer(cases.gstins_in_use(user["space"]))]

    @app.post("/api/samples/check")
    def check_sample(body: Sample, background: BackgroundTasks, user: dict = Depends(approver)):
        """Sends one of the ready-made applications, as its vendor would, so the approver can watch the check."""
        accounts.only_visitor(user)
        pick = next((s for s in samples.offer(cases.gstins_in_use(user["space"])) if s["id"] == body.story), None)
        if not pick:
            raise NotFound
        vendor, saved = accounts.sample_vendor(user), []
        for slot, name in pick["files"].items():
            content = samples.file(pick["vendor"], name).read_bytes()
            saved.append({"slot": slot, "filename": name,
                          "path": store_file(settings.uploads, content, check_file(name, content, settings.max_file_mb))})
        case_id = keep_or_delete(saved, lambda: cases.submit(vendor, pick["form"], saved))
        accounts.name_guest(vendor, pick["form"]["business_name"], case_id)
        background.add_task(work_on, case_id)
        return {"id": case_id}

    @app.post("/api/sign-out")
    def sign_out(response: Response, session: str | None = Cookie(None)):
        accounts.sign_out(session)
        response.delete_cookie(COOKIE)
        return {"ok": True}

    @app.get("/api/me")
    def me(user: dict = Depends(signed_in)):
        return user

    @app.get("/api/account")
    def account(user: dict = Depends(signed_in)):
        """A visitor's own user ID and password, to come back with later."""
        return accounts.sign_in_details(user)

    @app.post("/api/account/keep")
    def keep_copy(user: dict = Depends(signed_in)):
        accounts.only_visitor(user)
        accounts.copies.keep(user["space"])
        return {"ok": True}

    @app.post("/api/samples/reset")
    def reset_samples(user: dict = Depends(approver)):
        """The visitor's sample cases go back to how they were. The vendors they made stay."""
        accounts.only_visitor(user)
        accounts.copies.reset_samples(user["space"])
        return {"ok": True}

    @app.post("/api/password")
    def change_password(body: NewPassword, response: Response, user: dict = Depends(signed_in)):
        accounts.change_password(user, body.current, body.new)
        response.delete_cookie(COOKIE)
        return {"ok": True, "detail": "Password changed. Please sign in again"}

    # ---------- vendor ----------

    def save_files(files: list[UploadFile], slots: str) -> list[dict]:
        files = [f for f in files if f.filename]
        try:
            places = json.loads(slots or "[]")
        except ValueError:
            places = None
        if not isinstance(places, list) or len(places) != len(files):
            raise FileError("Say what each file is")
        if len(files) > settings.max_files:
            raise FileError(f"Send at most {settings.max_files} files at a time")
        checked = []
        for f, slot in zip(files, places):
            if not isinstance(slot, str) or (slot not in SLOTS and not slot.startswith("custom:")):
                raise FileError("Unknown document type")
            content = f.file.read(settings.max_file_mb * 1024 * 1024 + 1)
            name = Path(f.filename).name[:120]
            checked.append((slot, name, content, check_file(name, content, settings.max_file_mb)))
        return [{"slot": slot, "filename": name, "path": store_file(settings.uploads, content, ending)}
                for slot, name, content, ending in checked]

    def keep_or_delete(files: list[dict], action):
        """If the case refuses the files, don't leave them on disk."""
        try:
            return action()
        except Exception:
            for f in files:
                Path(f["path"]).unlink(missing_ok=True)
            raise

    def form_data(text: str) -> dict:
        try:
            data = json.loads(text or "{}")
        except ValueError:
            data = None
        if not isinstance(data, dict):
            raise CaseError("The form couldn't be read")
        return data

    @app.get("/api/vendor/form")
    def vendor_form(user: dict = Depends(vendor)):
        """What to ask. The rule text helps the vendor send the right document."""
        setup = cases.current_setup()
        return {"samples": samples.offer(cases.gstins_in_use(user["space"])) if samples.vendors else [], "reads_files": cases.readings.on(),
                "business_proof": setup.business_proof.model_dump(), "proof_labels": PROOF_LABELS,
                "custom": [c.model_dump(include={"id", "label", "rule", "required"}) for c in setup.custom],
                "states": sorted(GST_STATES.values()),
                "countries": [{"name": c, "label": label, "hint": hint} for c, (label, hint, _) in COUNTRIES.items()]}

    @app.get("/api/vendor/case")
    def vendor_case(user: dict = Depends(vendor)):
        view = cases.vendor_view(user)
        return view and view | {"demo": samples.note(view, cases.lookups)}

    @app.get("/api/vendor/samples/{sample}/{name}")
    def sample_file(sample: str, name: str, user: dict = Depends(vendor)):
        path = samples.file(sample, name)
        if not path or not path.is_file():
            raise NotFound
        return FileResponse(path)

    @app.get("/api/vendor/files/{upload_id}")
    def own_file(upload_id: int, preview: bool = False, user: dict = Depends(vendor)):
        return show(cases.own_file(user, upload_id), preview)

    @app.post("/api/vendor/read")
    def read_file(slot: str = Form(...), file: UploadFile = File(...), user: dict = Depends(vendor)):
        """Reads one file to fill in the form. Only the reading is kept, not the file."""
        if slot not in SLOTS - {SUPPORTING}:
            raise FileError("Unknown document type")
        content, name = file.file.read(settings.max_file_mb * 1024 * 1024 + 1), Path(file.filename or "").name[:120]
        return cases.read_ahead(user, slot, name, content, check_file(name, content, settings.max_file_mb))

    @app.post("/api/vendor/account")
    def compare_account(body: TypedAccount, user: dict = Depends(vendor)):
        """Yes, no or can't tell. It never says what the cheque shows."""
        return {"same": cases.same_account(user, body.file, body.number)}

    @app.post("/api/vendor/case")
    def submit(background: BackgroundTasks, form: str = Form(...), slots: str = Form("[]"), filled: str = Form("{}"),
               files: list[UploadFile] = File([]), user: dict = Depends(vendor)):
        data, saved = form_data(form), save_files(files, slots)
        case_id = keep_or_delete(saved, lambda: cases.submit(user, data, saved, form_data(filled)))
        accounts.name_guest(user, str(data.get("business_name", "")), case_id)
        background.add_task(work_on, case_id)
        return {"id": case_id}

    @app.delete("/api/vendor/account")
    def delete_vendor(response: Response, user: dict = Depends(vendor)):
        """A visitor's vendor removes itself, its applications and its files."""
        accounts.only_visitor(user, "vendor")
        remove(cases.withdraw_all(user))
        accounts.delete_guest(user)
        response.delete_cookie(COOKIE)
        return {"ok": True}

    @app.post("/api/vendor/case/{case_id}/reply")
    def reply(case_id: int, background: BackgroundTasks, text: str = Form(""), changes: str = Form("{}"),
              slots: str = Form("[]"), insist: str = Form("[]"), files: list[UploadFile] = File([]),
              user: dict = Depends(vendor)):
        cases.vendor_view(user, case_id)  # not found, before any file is stored
        try:
            sure = json.loads(insist or "[]")
        except ValueError:
            sure = None
        if not isinstance(sure, list) or not all(isinstance(i, str) for i in sure):
            raise CaseError("The form couldn't be read")
        data, saved = form_data(changes), save_files(files, slots)
        if keep_or_delete(saved, lambda: cases.reply(user, case_id, text, data, saved, sure)):
            background.add_task(work_on, case_id)
        else:
            background.add_task(cases.answer_during_review, case_id)
        return {"ok": True}

    # ---------- approver; admin can look but not decide ----------

    @app.get("/api/cases")
    def dashboard(user: dict = Depends(staff)):
        return cases.dashboard(user["space"])

    @app.get("/api/history")
    def history(user: dict = Depends(staff)):
        return cases.history(user["space"])

    @app.get("/api/compare")
    def compare(user: dict = Depends(staff)):
        return cases.compare(user["space"])

    @app.get("/api/cases/{case_id}")
    def case(case_id: int, user: dict = Depends(may_see)):
        return cases.full_view(case_id, can_act=user["role"] == "approver") | {"other_side": accounts.other_side(user, case_id)}

    @app.get("/api/cases/{case_id}/events")
    def events(case_id: int, after: int = 0, user: dict = Depends(may_see)):
        return cases.events(case_id, after)

    @app.get("/api/cases/{case_id}/files/{upload_id}")
    def view_file(case_id: int, upload_id: int, preview: bool = False, user: dict = Depends(may_see)):
        with db.read() as conn:
            row = conn.execute("SELECT path FROM uploads WHERE id = ? AND case_id = ?",
                               [upload_id, case_id]).fetchone()
        if not row or not Path(row["path"]).is_file():
            raise NotFound
        return show(row["path"], preview)

    @app.post("/api/cases/{case_id}/decision")
    def decision(case_id: int, body: ApproverAction, background: BackgroundTasks, user: dict = Depends(may_decide)):
        status = cases.decide_as_approver(user, case_id, body.action, body.reason, body.message,
                                          body.confirm_failed_checks)
        background.add_task(cases.send_emails, case_id)
        return {"status": status}

    @app.post("/api/vendors")
    def add_vendor(body: NewUser, user: dict = Depends(staff)):
        """The temporary password is shown once and never stored as text."""
        return {"uid": body.uid.strip().lower(),
                "temporary_password": accounts.create(body.uid, "vendor", space=user["space"])}

    # ---------- admin ----------

    @app.get("/api/setup")
    def get_setup(user: dict = Depends(admin)):
        return {"current": cases.current_setup().model_dump(), "proof_labels": PROOF_LABELS,
                "presets": {k: v.model_dump() for k, v in PRESETS.items()}}

    @app.put("/api/setup")
    def put_setup(body: FormSetup, user: dict = Depends(admin)):
        cases.save_setup(body, user["uid"])
        return body

    @app.get("/api/users")
    def users(user: dict = Depends(admin)):
        return accounts.all()

    @app.post("/api/users")
    def add_user(body: NewUser, user: dict = Depends(admin)):
        return {"uid": body.uid.strip().lower(), "temporary_password": accounts.create(body.uid, body.role)}

    @app.post("/api/users/{uid}/reset-password")
    def reset_password(uid: str, user: dict = Depends(admin)):
        return {"uid": uid, "temporary_password": accounts.reset_password(uid)}

    @app.post("/api/reset-demo")
    def reset_demo(user: dict = Depends(admin)):
        remove(cases.reset_demo(user["uid"]))
        return {"ok": True}

    # ---------- the pages ----------

    if FRONTEND.is_dir():
        app.mount("/assets", StaticFiles(directory=FRONTEND / "assets"), name="assets")

    @app.get("/{page:path}")
    def any_page(page: str):
        """Every address opens the same page; its script decides what to show."""
        if page.startswith(("api/", "assets/")):
            raise NotFound
        return FileResponse(FRONTEND / "index.html")

    return app


def __getattr__(name: str):
    """Build the real app only when the server asks for it, not when tests import this file."""
    if name == "app":
        globals()["app"] = create_app(ai=connect_ai(), mailer=connect_mail())
        return globals()["app"]
    raise AttributeError(name)
