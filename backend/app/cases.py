"""The life of a case: submit, check, ask, re-check, hand over, decide."""
import hashlib
import logging
import re
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import datetime, timedelta
from pathlib import Path

from . import ids
from .ai import AIUnavailable, Doc
from .checks import (CAN_INSIST, DOC_LABELS, ERROR, FIELD_LABELS, FINE, FORM_LABELS, REVIEW, VENDOR, CaseChecks, Finding, a,
                     check_duplicates, sentence)
from .copies import BUSY, Copies, unused
from .db import Database, as_dict, insert, now, stamp, update
from .decide import APPROVED, REJECTED, RETRYING, UNDER_REVIEW, WAITING, decide
from .form_setup import PRESETS, FormSetup
from .history import steps, summary
from .mail import MailError
from .readings import FILLS, PLACE, Readings, accounts_in, fill_in
from .rules_only import better, judge
from .settings import Settings
from .story import answers, document_for, goes_by, lead_problem, short_reason, suggested_ask, suggested_reject, tell, about_papers

log = logging.getLogger(__name__)

CHECKING, CLOSED = "checking", "closed"
SUPPORTING = "supporting"  # a file that only helps a person. The checks never use it
ON_HOLD = "on_hold"  # an email only: an approval was taken back
OPEN = (*BUSY, WAITING, UNDER_REVIEW)

FORM_FIELDS = {
    "business_name", "business_type", "business_type_other", "supplies", "email", "country", "tax_id", "state", "pan", "gstin",
    "no_proof_reason", "company_number", "udyam", "account_number", "ifsc", "enterprise_size",
    "account_abroad", "swift",
}
FREE_TEXT = ("business_name", "business_type_other", "supplies", "no_proof_reason", "country")
ID_FIELDS = {"tax_id", "pan", "gstin", "company_number", "udyam", "ifsc", "account_number", "account_abroad", "swift"}

WHAT_CHANGED = FORM_LABELS | {"tax_id": "tax number", "business_name": "business name", "account_abroad": "bank account", "swift": "SWIFT code"}
EMAIL = re.compile(r"[^\s@]+@[^\s@.]+(\.[^\s@.]+)*\.[A-Za-z]{2,}")

NEUTRAL = "Your application is under review. You'll see the answer here."
# Sent when a vendor writes during a review and the AI has no usable answer.
NOTED = ("Thanks, we've added this to your application. We can't say exactly how long it will take. "
         "You'll see the answer here.")
NOTED_AGAIN = "We've added this too. The person reviewing your application will see it."
FIRM = ("Our team decides based on your documents. Messages like this can't change the result, "
        "and the approver will see it.")
APPROVED_TEXT = "Your application is approved."
SAME_ACCOUNT = "We haven't changed your bank account. A person will check what you wrote about it."
ASKED = "The person reviewing your application will see your question."
ASKED_LATE = "We can't answer questions here, so please ask the person who invited you."

WHAT_VENDOR_SEES = {
    CHECKING: "Checking your details", RETRYING: "Checking your details", WAITING: "Waiting for you",
    UNDER_REVIEW: "Under review", APPROVED: "Approved", REJECTED: "Not approved", CLOSED: "Closed",
}


READABLE = {"gst_certificate": "a GST certificate", "pan_card": "a PAN card", "cheque": "a cancelled cheque",
            "bank_letter": "a bank letter", "shop_licence": "a shop licence", "unknown": "something we didn't ask for"}


class CaseError(Exception):
    """The message is safe to show."""


class NotFound(Exception):
    pass


def clean_form(data: dict) -> dict:
    unknown = set(data) - FORM_FIELDS
    if unknown:
        raise CaseError(f"Unknown fields: {', '.join(sorted(unknown))}")
    form = {}
    for name, value in data.items():
        if not isinstance(value, (str, type(None))):
            raise CaseError(f"{name} must be text")
        value = (value or "").strip()
        if len(value) > 500:
            raise CaseError(f"{name} is too long")
        form[name] = ids.clean(value) if name in ID_FIELDS else value
    if form.get("email") and not EMAIL.fullmatch(form["email"]):
        raise CaseError("The email address isn't complete")
    return form


class Cases:
    def __init__(self, db: Database, settings: Settings, lookups, ai, sleep=time.sleep, mailer=None):
        self.mailer = mailer
        self.db, self.settings, self.lookups, self.ai, self.sleep = db, settings, lookups, ai, sleep
        self.readings = Readings(db, ai, settings)

    # ---------- client setup ----------

    def current_setup(self) -> FormSetup:
        with self.db.read() as db:
            row = as_dict(db.execute("SELECT data FROM setups ORDER BY id DESC LIMIT 1").fetchone())
        return FormSetup(**row["data"]) if row else PRESETS["standard"]

    def save_setup(self, setup: FormSetup, by: str):
        """Applies to new cases only."""
        with self.db.open() as db:
            insert(db, "setups", data=setup.model_dump(), changed_by=by, created_at=stamp())
            insert(db, "events", actor=by, kind="setup", text=f"Changed the form setup to {setup.name}",
                   data=setup.model_dump(), created_at=stamp())

    def gstins_in_use(self, space: str) -> set[str]:
        """Applying with one of these again would be a duplicate."""
        with self.db.read() as db:
            return {as_dict(r)["form"].get("gstin") for r in db.execute(
                "SELECT form FROM cases WHERE space = ? AND status NOT IN (?, ?)", [space, REJECTED, CLOSED])}

    # ---------- vendor ----------

    @staticmethod
    def _may_apply(db, vendor: dict):
        last = db.execute("SELECT status FROM cases WHERE vendor_id = ? AND space = ? ORDER BY id DESC LIMIT 1",
                          [vendor["id"], vendor.get("space", "")]).fetchone()
        if last and last["status"] not in (REJECTED, CLOSED):
            raise CaseError("You already have an application")

    def read_ahead(self, vendor: dict, slot: str, filename: str, content: bytes, ending: str) -> dict:
        """Reads a file they just chose, to fill in the form. It checks nothing and decides nothing."""
        with self.db.read() as db:
            self._may_apply(db, vendor)
        docs = self.readings.ahead(vendor, content, ending, filename, custom_documents(self.current_setup().model_dump()))
        if docs is None:
            return {"read": False, "fields": {}, "note": ""}
        # Only which file to compare with. The number on the cheque never goes back: they'd copy it, and then nothing
        # independent would confirm it.
        file = hashlib.sha256(content).hexdigest() if any(accounts_in(docs)) else ""
        return {"read": True, "fields": fill_in(docs), "note": first_look(slot, docs), "account_file": file}

    def same_account(self, vendor: dict, file: str, number: str) -> bool | None:
        """A hint while they fill in the form. H7 still compares the two after they send it."""
        return self.readings.same_account(vendor["id"], file, number, custom_documents(self.current_setup().model_dump()))

    def submit(self, vendor: dict, form: dict, files: list[dict], filled: dict | None = None) -> int:
        """`files`: [{"slot", "filename", "path"}]. `filled`: the details Arka filled in, and from which document."""
        form, setup = clean_form(form), self.current_setup()
        filled = {k: v for k, v in (filled or {}).items() if k in FILLS and form.get(k) and v in PLACE.values()}
        with self.db.open() as db:
            self._may_apply(db, vendor)
            case_id = insert(db, "cases", vendor_id=vendor["id"], setup=setup.model_dump(), form=form,
                             filled=filled, status=CHECKING, created_at=stamp(), updated_at=stamp(), space=vendor.get("space", ""))
            self._save_files(db, case_id, files)
            self._log(db, case_id, vendor["uid"], "submitted", "Submitted the application")
            if filled:
                names = [WHAT_CHANGED.get(k, k.upper()) for k in filled]
                self._log(db, case_id, "agent", "filled", f"Filled in from their documents: {', '.join(names)}")
        return case_id

    def withdraw_all(self, vendor: dict) -> list[str]:
        """Deletes a visitor's applications for good. Returns the stored files to remove."""
        with self.db.open() as db:
            mine = [as_dict(r) for r in db.execute("SELECT id, status FROM cases WHERE vendor_id = ?", [vendor["id"]])]
            if any(c["status"] in BUSY for c in mine):
                raise CaseError("Your application is still being checked. Please try again when that finishes")
            paths = [r["path"] for r in db.execute(
                "SELECT path FROM uploads WHERE case_id IN (SELECT id FROM cases WHERE vendor_id = ?)", [vendor["id"]])]
            db.execute("DELETE FROM cases WHERE vendor_id = ?", [vendor["id"]])
            return unused(db, paths)

    def reply(self, vendor: dict, case_id: int, text: str = "", changes: dict | None = None,
              files: list[dict] | None = None, insist: list[str] | None = None) -> bool:
        """Returns True if the agent now has something to do.

        `insist` lists the open issues the vendor says are correct as they are.
        """
        text, changes, files = (text or "").strip(), clean_form(changes or {}), files or []
        insist = list(dict.fromkeys(insist or []))
        if not (text or changes or files or insist):
            raise CaseError("Write a message, correct a detail or add a file")
        if len(text) > 3000:
            raise CaseError("The message is too long")
        with self.db.open() as db:
            case = self._own(db, vendor, case_id)
            if case["status"] in BUSY:
                raise CaseError("We're still checking your last update. Please try again in a moment")
            if case["status"] not in OPEN:
                raise CaseError("This application is finished")
            reviewing = case["status"] == UNDER_REVIEW
            if reviewing and changes:
                raise CaseError("Details can't be changed during review. You can still send a message or a file")

            if not set(insist) <= {i["issue"] for i in self._can_insist(db, case)}:
                raise CaseError("We can't take that as it is. Please correct it or send a new file")

            different = {k: {"from": case["form"].get(k, ""), "to": v} for k, v in changes.items()
                         if case["form"].get(k, "") != v}
            if text:
                insert(db, "messages", case_id=case_id, sender="vendor", text=text, read_by_agent=0,
                       created_at=stamp())
            self._save_files(db, case_id, files)
            # Files and corrections belong in the conversation too.
            sent = [f"Sent {f['filename']}" for f in files]
            sent += [f"Changed {WHAT_CHANGED.get(k, k.replace('_', ' '))} to {v['to']}" for k, v in different.items() if v["to"]]
            sent += [f"Said this is correct: {issue_label(i, case['setup'])}" for i in insist]
            if sent:
                insert(db, "messages", case_id=case_id, sender="vendor", text="\n".join(sent), created_at=stamp())
            what = [f"changed {', '.join(WHAT_CHANGED.get(k, k.replace('_', ' ')) for k in different)}"] if different else []
            what += [f"added {len(files)} {'file' if len(files) == 1 else 'files'}"] if files else []
            what += ["sent a message"] if text else []
            what += [f"said {' and '.join(issue_label(i, case['setup']) for i in insist)} is correct"] if insist else []
            self._log(db, case_id, vendor["uid"], "reply", sentence(what, ", ") if what
                      else "Sent the same details again", {"changes": different})
            if reviewing:  # kept for the approver; the agent decides nothing now
                update(db, "cases", case_id, updated_at=stamp())
                return False
            fixes = {f["slot"] for f in files} - {SUPPORTING}
            # A new file or correction is checked afresh; what they insisted on before no longer applies to it.
            kept = [i for i in case["insisted"] if not replaced(i, fixes, bool(different))]
            # A detail they changed, or a new file to compare it with, makes that comparison a real one again.
            filled = {k: v for k, v in case["filled"].items() if k not in different and not fixes & {v, "combined"}}
            update(db, "cases", case_id, form=case["form"] | changes, status=CHECKING, filled=filled, response="",
                   insisted=list(dict.fromkeys(kept + insist)),
                   # a new account on the form is checked like any other, so the request in a message is settled
                   other_account="" if {"account_number", "account_abroad"} & set(different) else case["other_account"],
                   form_scanned=0 if different else case["form_scanned"], replies=case["replies"] + 1,
                   pending_reply="changes" if changes or fixes else "insist" if insist else "message" if text else "extra",
                   updated_at=stamp())
        return True

    def answer_during_review(self, case_id: int):
        """Reply to what the vendor sent while a person has the case. Never touches the decision."""
        with self.db.read() as db:
            case = self._case(db, case_id)
        self._read_uploads(case)  # so the approver sees what a new file is; if the AI is down, it stays unread
        with self.db.open() as db:
            flagged = len(self._case(db, case_id)["instructions_in"]) > len(case["instructions_in"])
            if flagged:  # shown to the approver beside the file it came with
                db.execute("UPDATE messages SET pressure = 1 WHERE id = (SELECT MAX(id) FROM messages WHERE case_id = ? "
                           "AND sender = 'vendor' AND text LIKE 'Sent %')", [case_id])
            unread = db.execute("SELECT id, text FROM messages WHERE case_id = ? AND sender = 'vendor' "
                                "AND read_by_agent = 0 ORDER BY id", [case_id]).fetchall()
            for m in unread:  # claimed here, so two quick messages don't get two answers each
                update(db, "messages", m["id"], read_by_agent=1)
        said, pushed, moved = "", False, False
        if unread:
            try:
                reply = self.ai.answer_during_review("\n".join(m["text"] for m in unread))
                said, pushed, moved = safe_response(reply.answer), reply.instructions, reply.other_account
            except AIUnavailable:
                pass
            for m in unread:  # code looks for an account number too, so it doesn't depend on the AI
                if moved or ids.other_account_in(m["text"], case["form"].get("account_number") or ""):
                    self._wants_other_account(case_id, m["text"])
                    said = SAME_ACCOUNT
        with self.db.open() as db:
            if pushed:
                self._flag(db, case_id, "a message")
                for m in unread:
                    update(db, "messages", m["id"], pressure=1)
            if pushed or flagged:
                self._log(db, case_id, "agent", "note", "The vendor tried to influence the decision")
                said = FIRM
            if self._case(db, case_id)["status"] != UNDER_REVIEW:
                return  # decided in the meantime
            newest = db.execute("SELECT sender, text FROM messages WHERE case_id = ? AND sender != 'vendor' "
                                "ORDER BY id DESC LIMIT 1", [case_id]).fetchone()
            fixed = NOTED_AGAIN if newest and newest["text"] == NOTED else NOTED  # never silence, never the same twice
            self._say(db, case_id, "agent", said or fixed)

    def vendor_view(self, vendor: dict, case_id: int | None = None) -> dict | None:
        """Only what a vendor may know: no findings, no reasons for a review."""
        with self.db.read() as db:
            if case_id is None:
                row = db.execute("SELECT id FROM cases WHERE vendor_id = ? AND space = ? ORDER BY id DESC LIMIT 1",
                                 [vendor["id"], vendor.get("space", "")]).fetchone()
                if not row:
                    return None
                case_id = row["id"]
            case = self._own(db, vendor, case_id)
            messages = db.execute("SELECT sender, text, created_at FROM messages WHERE case_id = ? ORDER BY id",
                                  [case_id]).fetchall()
            can_insist = self._can_insist(db, case)
            files = db.execute("SELECT id, slot, filename, created_at FROM uploads WHERE case_id = ? ORDER BY id",
                               [case_id]).fetchall()
            steps = self._steps(db, case) if case["status"] in BUSY else []
        return {
            "id": case_id, "status": WHAT_VENDOR_SEES[case["status"]], "form": case["form"],
            "to_do": case["asks"] if case["status"] == WAITING else [],
            "can_insist": can_insist,
            "can_reply": case["status"] in (WAITING, UNDER_REVIEW),
            "can_edit": case["status"] == WAITING,
            "busy": case["status"] in BUSY, "busy_for": self._busy_for(case, messages), "steps": steps,
            "can_apply_again": case["status"] in (REJECTED, CLOSED),
            "custom": [{k: c[k] for k in ("id", "label")} for c in case["setup"]["custom"]],
            "business_proof": case["setup"]["business_proof"],
            "messages": [dict(m) | {"sender": "you" if m["sender"] == "vendor" else "us"} for m in messages],
            "files": [dict(f) for f in files],
        }

    def own_file(self, vendor: dict, upload_id: int) -> str:
        """Where a file this vendor sent is stored. Anyone else's answers like one that doesn't exist."""
        with self.db.read() as db:
            row = db.execute("SELECT path FROM uploads JOIN cases ON cases.id = uploads.case_id "
                             "WHERE uploads.id = ? AND cases.vendor_id = ? AND cases.space = ?",
                             [upload_id, vendor["id"], vendor.get("space", "")]).fetchone()
        if not row or not Path(row["path"]).is_file():
            raise NotFound("Not found")
        return row["path"]

    def _steps(self, db, case) -> list[dict]:
        """How far the check has come, for the vendor. It says that a step is finished, never how it went."""
        run = db.execute("SELECT id FROM runs WHERE case_id = ? AND finished_at IS NULL ORDER BY id DESC LIMIT 1",
                         [case["id"]]).fetchone()
        seen = {as_dict(e)["data"].get("check") for e in db.execute(
            "SELECT data FROM events WHERE case_id = ? AND run_id = ? AND kind = 'finding'",
            [case["id"], run["id"]])} if run else set()
        uploads = self._uploads(db, case["id"])
        read, total = sum(u["docs"] is not None for u in uploads), len(uploads)
        first = "Reading what you sent" if case["pending_reply"] else "Reading your documents" if uploads else "Reading your form"
        if case["form"].get("country") not in ("", None, "India"):  # its registry and bank can't be looked up
            names, at = [first, "Checking your details", "Finishing up"], 0 if not seen else 1 if "CHECKS" not in seen else 2
        else:
            names = [first, "Checking your business registration", "Confirming your bank account", "Finishing up"]
            at = 0 if not seen else 1 if "B4" not in seen else 2 if "E1" not in seen else 3
        return [{"label": n, "state": "done" if i < at else "now" if i == at else "later",
                 "count": f"{read} of {total} read" if i == at == 0 and read < total > 1 and not case["pending_reply"] else ""}
                for i, n in enumerate(names)]

    def _stages(self, db, case) -> list[dict]:
        """The same for the approver, with every stage named."""
        run = db.execute("SELECT id FROM runs WHERE case_id = ? AND finished_at IS NULL ORDER BY id DESC LIMIT 1",
                         [case["id"]]).fetchone()
        seen = {as_dict(e)["data"].get("check") for e in db.execute(
            "SELECT data FROM events WHERE case_id = ? AND run_id = ? AND kind = 'finding'",
            [case["id"], run["id"]])} if run else set()
        uploads = self._uploads(db, case["id"])
        read, total = sum(u["docs"] is not None for u in uploads), len(uploads)
        names = ["Reading what they sent" if case["pending_reply"] else "Reading the documents" if uploads else "Reading the form",
                 "Looking for hidden instructions"]
        ends = [] if not seen else ["B4", "E1", "E3"]
        if case["form"].get("country") not in ("", None, "India"):
            names, ends = names + ["Checking the details"], ends and ["CHECKS"]
        else:
            names += ["Checking the registration", "Confirming the bank account", "Comparing what they sell"]
        names.append("Deciding")
        at = (0 if read < total else 1) if not seen else 2 + sum(all(e in seen for e in ends[:n + 1]) for n in range(len(ends)))
        return [{"label": n, "state": "done" if i < at else "now" if i == at else "later",
                 "count": f"{read} of {total} read" if i == at == 0 and total > 1 else ""} for i, n in enumerate(names)]

    @staticmethod
    def _busy_for(case, messages) -> int:
        """Seconds since the vendor last sent something, so the page can say when a check is slow."""
        if case["status"] not in BUSY:
            return 0
        sent = max([case["created_at"], *(m["created_at"] for m in messages if m["sender"] == "vendor")])
        return max(0, int((now() - datetime.fromisoformat(sent)).total_seconds()))

    # ---------- the agent ----------

    def process(self, case_id: int) -> str:
        """Run until there is a result. If our own code breaks, a person gets the case."""
        try:
            return self._process(case_id)
        except NotFound:
            raise
        except Exception:
            log.exception("Case %s failed", case_id)
            with self.db.open() as db:
                case = self._case(db, case_id)
                reason = "Something went wrong on our side while checking this case"
                update(db, "cases", case_id, status=UNDER_REVIEW, pending_reply=None, updated_at=stamp())
                self._log(db, case_id, "agent", "decision", reason, {"status": UNDER_REVIEW})
                self._say(db, case_id, "agent", NEUTRAL)
                self._email(db, case, UNDER_REVIEW, [reason])
            return UNDER_REVIEW

    def _process(self, case_id: int) -> str:
        """A failed lookup is tried again, then given to a person."""
        for attempt in range(1, self.settings.max_tries + 1):
            status = self._run_once(case_id, tries_left=attempt < self.settings.max_tries)
            if status != RETRYING:
                return status
            waits = self.settings.retry_waits
            self.sleep(waits[min(attempt - 1, len(waits) - 1)])
        return status

    def send_emails(self, case_id: int | None = None):
        """Runs after a decision is saved, so a slow or broken mailbox can't hold it up."""
        with self.db.open() as db:
            rows = [dict(r) for r in db.execute(
                "SELECT id, case_id, subject, body FROM emails WHERE status = 'waiting' "
                "AND (? IS NULL OR case_id = ?) ORDER BY id", [case_id, case_id])]
            for row in rows:  # claimed here, so no email is sent twice
                update(db, "emails", row["id"], status="sending" if self.mailer else "not_set_up")
        for row in rows if self.mailer else []:
            error = ""
            for _ in range(2):
                try:
                    self.mailer.send(row["subject"], row["body"])
                    error = ""
                    break
                except MailError as problem:
                    error = str(problem)
            with self.db.open() as db:
                update(db, "emails", row["id"], status="failed" if error else "sent", error=error)
                if error:
                    self._log(db, row["case_id"], "agent", "email", f"Email not sent: {error}")

    def unfinished(self) -> list[int]:
        """Cases that were being checked when the server stopped."""
        with self.db.read() as db:
            return [r["id"] for r in db.execute("SELECT id FROM cases WHERE status IN (?, ?)", BUSY)]

    def _run_once(self, case_id: int, tries_left: bool) -> str:
        with self.db.open() as db:
            case = self._case(db, case_id)
            if case["status"] not in BUSY:
                return case["status"]
            run_id = insert(db, "runs", case_id=case_id, started_at=stamp())

        # Slow part: reading, lookups and AI. No database lock is held.
        failures = self._read_uploads(case)
        failures += self._scan_form(case)
        reply_failures, question, asked = self._read_replies(case)
        failures += reply_failures
        if question and not failures:
            return self._answer_question(case_id, run_id, question)

        with self.db.open() as db:
            case = self._case(db, case_id)
            uploads = self._uploads(db, case_id)
        spent = getattr(self.ai, "spent", lambda: False)
        if failures and spent():
            failures = ["The AI's free allowance for today is used up"]
        checks = CaseChecks(
            setup=FormSetup(**case["setup"]), form=case["form"], slots={u["slot"] for u in uploads},
            docs=current_documents(uploads), unread=any(u["docs"] is None for u in uploads) or bool(failures),
            instructions_in=case["instructions_in"], insisted=case["insisted"], filled=case["filled"],
            other_account=case["other_account"], lookups=self.lookups, ai=self.ai,
            on_finding=lambda f: self._show(case_id, run_id, f))
        for failure in failures:
            checks.add("AI", ERROR, failure)
        findings = checks.run()

        # Fast part: compare with other cases, decide and save together.
        with self.db.open() as db:
            case = self._case(db, case_id)
            if case["status"] not in BUSY:
                return case["status"]  # another worker finished it first
            others = [as_dict(r) for r in db.execute(
                "SELECT id, status, pan, account, ids, vendor_id = ? AS own, decided_by, (SELECT text FROM events WHERE "
                "case_id = cases.id AND kind = 'reject' ORDER BY id DESC LIMIT 1) AS why FROM cases WHERE id != ? AND space = ? ORDER BY id",
                [case["vendor_id"], case_id, case["space"]])]
            for other in others:
                other["why"] = (other["why"] or "").removeprefix("Rejected: ")
            duplicate, linked = check_duplicates(checks.keys, others)
            findings.append(duplicate)
            self._log(db, case_id, "agent", "finding", duplicate.text, duplicate.to_dict(), run_id)
            status = self._conclude(db, case, run_id, findings, checks, linked, tries_left and not spent(), bool(asked))
        if asked and status == UNDER_REVIEW:
            self._answer_too(case_id, asked)
        return status

    def _answer_too(self, case_id: int, text: str):
        """They asked something beside a correction, and a person now has the case."""
        try:
            said = safe_response(self.ai.answer_during_review(text).answer)
        except AIUnavailable:
            said = ""
        with self.db.open() as db:
            if self._case(db, case_id)["status"] == UNDER_REVIEW:
                self._say(db, case_id, "agent", said or ASKED)

    def _conclude(self, db, case, run_id, findings: list[Finding], checks, linked, tries_left, asked=False) -> str:
        attempts = dict(case["attempts"])
        errors = any(f.status == ERROR for f in findings)
        if case["pending_reply"] not in (None, "extra") and not (errors and tries_left):
            # A try counts only against an issue we had asked about and that is still wrong.
            # A supporting document by itself isn't a try.
            still_open = {f.issue for f in findings if f.status == VENDOR}
            for issue in still_open & set(case["open_issues"]):
                attempts[issue] = attempts.get(issue, 0) + 1

        too_many = []
        if case["replies"] >= self.settings.max_replies and any(f.status == VENDOR for f in findings):
            too_many.append(f"The vendor has replied {case['replies']} times without settling everything")
        decision = decide(findings, tries_left=tries_left, attempts=attempts, limits=self.settings.limits,
                          other_limits=tuple(too_many))
        status, reasons = decision.status, decision.reasons
        if case["approver_asked"] and status != RETRYING:
            # A person took this case over, so it always goes back to them.
            status = UNDER_REVIEW
            reasons = ["The vendor answered the approver's request"] + reasons

        update(db, "runs", run_id, findings=[f.to_dict() for f in findings], status=status,
               rule=decision.rule, reasons=reasons, finished_at=stamp())
        self._log(db, case["id"], "agent", "decision", f"{status}: " + "; ".join(reasons),
                  {"status": status, "rule": decision.rule, "reasons": reasons}, run_id)
        keys = dict(pan=checks.keys.pan, account=checks.keys.account, ids=checks.keys.ids, linked=linked)
        if status == RETRYING:
            update(db, "cases", case["id"], status=status, updated_at=stamp(), **keys)
            return status

        asks = list(dict.fromkeys(f.ask for f in findings if f.status == VENDOR and f.ask))
        update(db, "cases", case["id"], status=status, attempts=attempts, pending_reply=None,
               open_issues=[f.issue for f in findings if f.status == VENDOR], asks=asks,
               decided_by="agent" if status in (APPROVED, REJECTED) else None,
               waiting_since=stamp() if status == WAITING else None, updated_at=stamp(), **keys)
        if status == WAITING:
            self._say(db, case["id"], "agent", self._request(case, findings, asks))
        elif status == UNDER_REVIEW:
            self._say(db, case["id"], "agent", NEUTRAL)
            if any(f.check == "D4" and f.status == REVIEW for f in findings):
                self._say(db, case["id"], "agent", SAME_ACCOUNT)
        elif status == APPROVED:
            self._say(db, case["id"], "agent", f"{APPROVED_TEXT} {ASKED_LATE}" if asked else APPROVED_TEXT)
        elif status == REJECTED:
            why = " ".join(f.ask for f in findings if f.status == "reject")
            self._say(db, case["id"], "agent", f"We can't approve your application. {why}".strip())
        if status != WAITING:
            self._email(db, case, status, reasons)
        return status

    @staticmethod
    def _request(case, findings: list[Finding], asks: list[str]) -> str:
        """The AI may write the opening. What we need always comes from the rules."""
        if case["pending_reply"] == "insist":
            start = "Thanks. A person will check what you said is correct. We still need this:"
        elif case["pending_reply"] == "message":
            start = safe_response(case["response"]) or \
                "Thanks for your message. We still need this:"
        elif case["pending_reply"] == "extra":
            start = "Thanks, we've added that to your application. We still need this:"
        elif case["pending_reply"] == "changes":
            still = {f.issue for f in findings if f.status == VENDOR}
            settled = len(set(case["open_issues"]) - still)
            start = ("Thanks, that fixed part of it. We still need this:" if settled
                     else "Thanks. We checked again and still need this:")
            said = safe_response(case["response"])  # only kept when they also asked something
            start = f"{said} We still need this:" if said else start
        else:
            start = "Thanks for applying. We need this from you:"
        if len(asks) == 1:
            # Don't say the same sentence twice when the opening already explained it.
            first, _, rest = asks[0].partition(". ")
            if rest and first[-28:] in start:
                asks = [rest]
        if any(f.check == "D4" and f.status == REVIEW for f in findings):
            start = f"{SAME_ACCOUNT}\n\n{start}"
        return f"{start}\n\n{listed(asks)}"

    def _read_uploads(self, case) -> list[str]:
        custom = custom_documents(case["setup"])
        with self.db.open() as db:
            unread = [u for u in self._uploads(db, case["id"]) if u["docs"] is None]
        if not unread:
            return []

        def read(upload) -> bool:
            extra, twice = upload["slot"] == SUPPORTING, False
            earlier = None if extra else self.readings.take(case["vendor_id"], upload["path"], custom)
            try:
                docs = earlier or ([self.ai.describe_document(upload["path"])] if extra
                                   else self.ai.read_documents(upload["path"], upload["filename"], custom))
            except AIUnavailable:
                return False
            if extra:
                docs[0].fields["about"] = safe_about(docs[0])
            else:
                docs, twice = self._second_look(case, upload, docs, custom)
            flagged = any(d.instructions for d in docs)
            with self.db.open() as db:
                update(db, "uploads", upload["id"], docs=[asdict(d) for d in docs], read_twice=int(twice))
                kinds = " and ".join(READABLE.get(d.type, "a document you asked for") for d in docs)
                self._log(db, case["id"], "agent", "reading", f"Read {upload['filename']}, a supporting document"
                          if extra else f"Read {upload['filename']}{' when it was chosen' if earlier else ''}: found {kinds}")
                if twice:
                    self._log(db, case["id"], "agent", "reading",
                              f"Read {upload['filename']} a second time to be sure")
                if flagged:
                    self._flag(db, case["id"], f"the file {upload['filename']}")
            return True

        with ThreadPoolExecutor(3) as pool:  # side by side, so the vendor waits less
            done = list(pool.map(read, unread))
        return [] if all(done) else ["The AI couldn't read the documents"]

    def _second_look(self, case, upload, docs: list[Doc], custom) -> tuple[list[Doc], bool]:
        """Don't blame the vendor for our misreading.

        The second reader isn't shown the form or told what looked wrong, so it can't be led to agree.
        """
        def reading_doubts(found, form):  # an upload that isn't what they said it is deserves a second look too
            wanted = {"bank_proof": {"cheque", "bank_letter"}}.get(upload["slot"], {upload["slot"]})
            wrong_type = upload["slot"] != "combined" and not wanted & {d.type for d in found}
            return doubts_in(found, form) + wrong_type

        first = reading_doubts(docs, case["form"])
        if not first:
            return docs, False
        try:
            again = self.ai.read_documents(upload["path"], upload["filename"], custom, careful=True)
        except AIUnavailable:
            return docs, False
        flagged = any(d.instructions for d in docs)
        better = again if again and reading_doubts(again, case["form"]) <= first else docs
        if flagged:  # either reader noticing hidden orders is enough
            better[0].instructions = True
        return better, True

    def _scan_form(self, case) -> list[str]:
        if case["form_scanned"]:
            return []
        try:
            # Only what a person can write freely. ID and account numbers never go to the AI from here.
            flagged = self.ai.has_instructions([case["form"][k] for k in FREE_TEXT if case["form"].get(k)])
        except AIUnavailable:
            return ["The AI couldn't read the form text"]
        with self.db.open() as db:
            update(db, "cases", case["id"], form_scanned=1)
            if flagged:
                self._flag(db, case["id"], "the form")
        return []

    def _wants_other_account(self, case_id: int, text: str):
        """Kept until they put a new account on the form, where it is checked."""
        with self.db.open() as db:
            update(db, "cases", case_id, other_account=text[:500])
            self._log(db, case_id, "agent", "note", "The vendor asked to be paid into a different bank account")

    def _read_replies(self, case) -> tuple[list[str], str, str]:
        """Returns failures, our answer if the vendor only asked a question, and any question beside something else."""
        with self.db.open() as db:
            last = db.execute("SELECT data FROM events WHERE case_id = ? AND kind = 'reply' ORDER BY id DESC LIMIT 1", [case["id"]]).fetchone()
            new_account = {"account_number", "account_abroad"} & set((as_dict(last)["data"] or {}).get("changes", {}) if last else {})
            unread = db.execute("SELECT id, text FROM messages WHERE case_id = ? AND read_by_agent = 0 "
                                "ORDER BY id", [case["id"]]).fetchall()
        answer, response, asked, flagged, insisted, moved = "", "", "", False, False, False
        for message in unread:
            try:
                reply = self.ai.read_reply(message["text"], case["asks"])
            except AIUnavailable:
                return ["The AI couldn't read the vendor's message"], "", ""
            flagged = flagged or reply.instructions
            answer = reply.answer if reply.kind == "question" else ""
            also = reply.kind == "question" or reply.asks
            asked = message["text"] if also else asked
            if case["pending_reply"] == "message":
                response = reply.response or reply.answer or response
            elif reply.kind == "question":  # beside a correction, only an answer is worth saying
                response = reply.answer or response
            # Code looks for an account number too, so this never depends on the AI alone. Once we have asked for
            # another account, "please use it" is about the one they gave, unless they write a new number.
            settled = new_account or {"E1", "H9"} & set(case["open_issues"])
            if ids.other_account_in(message["text"], case["form"].get("account_number") or "") or reply.other_account and not settled:
                self._wants_other_account(case["id"], message["text"])
                moved = True
            with self.db.open() as db:
                update(db, "messages", message["id"], read_by_agent=1)
                could = [i["issue"] for i in self._can_insist(db, case)]
                if reply.insists and len(could) == 1:  # with several open, we can't tell which one they mean
                    update(db, "cases", case["id"], insisted=list(dict.fromkeys(case["insisted"] + could)),
                           pending_reply="insist" if case["pending_reply"] == "message" else case["pending_reply"])
                    insisted = True
                if reply.instructions:
                    update(db, "messages", message["id"], pressure=1)
                    self._flag(db, case["id"], "a message")
        if unread:
            with self.db.open() as db:
                update(db, "cases", case["id"], response=response)
        only_message = case["pending_reply"] == "message" and not case["approver_asked"]
        plain = not flagged and not insisted and not moved
        return [], answer if only_message and plain else "", "" if flagged or moved else asked

    def _answer_question(self, case_id: int, run_id: int, answer: str) -> str:
        with self.db.open() as db:
            case = self._case(db, case_id)
            questions = case["questions"] + 1
            status = WAITING if questions <= self.settings.max_questions else UNDER_REVIEW
            reasons = ["Answered a question"] if status == WAITING else [
                f"The vendor has asked more than {self.settings.max_questions} questions"]
            update(db, "runs", run_id, status=status, rule="question", reasons=reasons, finished_at=stamp())
            update(db, "cases", case_id, status=status, questions=questions, pending_reply=None,
                   replies=case["replies"] - 1,  # a question isn't an unsuccessful reply
                   waiting_since=stamp() if status == WAITING else None, updated_at=stamp())
            self._log(db, case_id, "agent", "decision", reasons[0], {"status": status}, run_id)
            self._say(db, case_id, "agent", f"{answer}\n\nWe still need this:\n\n{listed(case['asks'])}"
                      if status == WAITING else NEUTRAL)
            if status == UNDER_REVIEW:
                self._email(db, case, status, reasons)
        return status

    # ---------- approver ----------

    def decide_as_approver(self, approver: dict, case_id: int, action: str, reason: str,
                           message: str = "", confirm_failed_checks: bool = False) -> str:
        reason, message = (reason or "").strip(), (message or "").strip()
        if not reason:
            raise CaseError("Please write a reason")
        with self.db.open() as db:
            case = self._case(db, case_id)
            allowed = self._actions(case)
            if action not in allowed:
                raise CaseError("That action isn't available for this case now")
            last = self._last_run(db, case_id)
            problems = open_problems(last, case)
            if action == "approve":
                if problems and not confirm_failed_checks:
                    raise CaseError("These checks haven't passed: " + "; ".join(p["text"] for p in problems)
                                    + ". Confirm that you want to approve anyway")
                status, said = APPROVED, APPROVED_TEXT
            elif action == "reject":
                if not message:
                    raise CaseError("Please write what to tell the vendor")
                status, said = REJECTED, message
            elif action == "ask":
                if not message:
                    raise CaseError("Please write what to ask the vendor")
                status, said = WAITING, message
            elif action == "close":
                status, said = CLOSED, ("This application is closed because we didn't hear from you." if self._is_silent(case)
                                        else "This application is closed. You can apply again if you still want to work with us.")
            else:  # reopen
                status, said = UNDER_REVIEW, NEUTRAL

            update(db, "cases", case_id, status=status, updated_at=stamp(),
                   decided_by=approver["uid"] if status in (APPROVED, REJECTED, CLOSED) else None,
                   approver_asked=1 if action in ("ask", "reopen") else case["approver_asked"],
                   asks=[message] if action == "ask" else case["asks"],
                   waiting_since=stamp() if status == WAITING else None)
            names = {"approve": "Approved", "reject": "Rejected", "ask": "Asked the vendor",
                     "close": "Closed", "reopen": "Reopened"}
            self._log(db, case_id, approver["uid"], action, f"{names[action]}: {reason}", {
                "agent_result": {k: last[k] for k in ("status", "rule", "reasons")} if last else None,
                "failed_checks": problems})
            # Only what they typed is signed by them. The fixed sentences are ours.
            self._say(db, case_id, "approver" if action in ("ask", "reject") else "agent", said)
            if status == APPROVED:  # an approval always sends "clear to proceed"
                self._email(db, case, APPROVED, [f"Approved by {approver['uid']}: {reason}"])
            elif action == "reopen" and case["status"] == APPROVED:  # that email is no longer true
                self._email(db, case, ON_HOLD, [f"Reopened by {approver['uid']}: {reason}"])
        return status

    @staticmethod
    def _actions(case) -> list[str]:
        """An approver can do anything, at any time. Only two things stop them: the agent is
        checking the case at this moment, or the vendor has since sent a newer application."""
        if case["status"] in (UNDER_REVIEW, WAITING):
            return ["approve", "reject", "ask", "close"]
        if case["status"] in (APPROVED, REJECTED, CLOSED) and case["newest"]:
            return ["reopen"]
        return []

    def _can_insist(self, db, case) -> list[dict]:
        """Open requests where our reading or a lookup could be the mistake, with what we asked."""
        if case["status"] not in (WAITING, *BUSY) or case["approver_asked"]:
            return []
        last = self._last_run(db, case["id"])
        return [{"issue": f["issue"], "ask": f["ask"]} for f in (last or {}).get("findings", [])
                if f["status"] == VENDOR and f["check"] in CAN_INSIST and f["ask"]]

    def _is_silent(self, case) -> bool:
        return (case["status"] == WAITING and bool(case["waiting_since"]) and
                now() - datetime.fromisoformat(case["waiting_since"]) >= timedelta(days=self.settings.silent_days))

    @staticmethod
    def _unseen(db, case) -> bool:
        """Has the vendor written since the review began, and no approver opened it yet?"""
        began = db.execute("SELECT MAX(id) FROM messages WHERE case_id = ? AND text = ?",
                           [case["id"], NEUTRAL]).fetchone()[0] or 0
        return db.execute("SELECT 1 FROM messages WHERE case_id = ? AND sender = 'vendor' AND id > ? LIMIT 1",
                          [case["id"], max(began, case["message_seen"])]).fetchone() is not None

    @staticmethod
    def _names(db, space: str) -> dict[int, str]:
        """What to call each case in a list. Two with the same name also show their state."""
        rows = {r["id"]: as_dict(r)["form"] for r in db.execute("SELECT * FROM cases WHERE space = ?", [space])}
        plain = {i: called(i, f) for i, f in rows.items()}
        same = Counter(n.casefold() for n in plain.values())
        return {i: f"{n} ({rows[i]['state']})" if same[n.casefold()] > 1 and rows[i].get("state") else n
                for i, n in plain.items()}

    def _related(self, db, case) -> list[dict]:
        """Every other case that has this one's confirmed PAN, bank account or registration number."""
        out = []
        for other in map(as_dict, db.execute("SELECT * FROM cases WHERE id != ? AND space = ? ORDER BY id",
                                             [case["id"], case["space"]])):
            same = {"same_pan": bool(case["pan"]) and case["pan"] == other["pan"],
                    "same_account": bool(case["account"]) and case["account"] == other["account"],
                    "same_id": bool(set(case["ids"]) & set(other["ids"]))}
            if any(same.values()):
                out.append(same | {"id": other["id"], "status": other["status"], "own": other["vendor_id"] == case["vendor_id"],
                                   "name": called(other["id"], other["form"]),
                                   "state": other["form"].get("state") or ""})
        return out

    def check_space(self, case_id: int, space: str):
        """Someone else's case answers exactly like one that doesn't exist."""
        with self.db.read() as db:
            if self._case(db, case_id)["space"] != space:
                raise NotFound("Not found")

    def dashboard(self, space: str = "") -> dict:
        groups = {"needs_attention": [], "approved": [], "in_progress": [], "finished": []}
        with self.db.read() as db:
            names = self._names(db, space)
            for row in db.execute("SELECT * FROM cases WHERE space = ? ORDER BY updated_at DESC", [space]).fetchall():
                case = as_dict(row)
                silent = self._is_silent(case)
                last = self._last_run(db, case["id"])
                item = {
                    "id": case["id"], "name": names[case["id"]], "status": case["status"],
                    "updated_at": case["updated_at"], "decided_by": case["decided_by"],
                    "short": short_reason(case, last, silent),
                    "pressure": case["status"] == UNDER_REVIEW and db.execute(
                        "SELECT 1 FROM messages WHERE case_id = ? AND pressure = 1 LIMIT 1", [case["id"]]).fetchone() is not None,
                    "new_message": case["status"] == UNDER_REVIEW and self._unseen(db, case),
                    "other_account": case["status"] == UNDER_REVIEW and bool(case["other_account"])
                    and (lead_problem(case, last) or {}).get("check") != "D4",  # then the reason already says it
                }
                if case["status"] == UNDER_REVIEW or silent:
                    groups["needs_attention"].append(item)
                elif case["status"] == APPROVED:
                    groups["approved"].append(item)
                elif case["status"] in (REJECTED, CLOSED):
                    groups["finished"].append(item)
                else:
                    groups["in_progress"].append(item)
        return groups

    def history(self, space: str = "") -> dict:
        """Every run for every vendor, for the dashboard."""
        with self.db.read() as db:
            names, vendors = self._names(db, space), []
            for case in map(as_dict, db.execute("SELECT * FROM cases WHERE space = ? ORDER BY updated_at DESC", [space])):
                rows = {t: [as_dict(r) for r in db.execute(f"SELECT * FROM {t} WHERE case_id = ? ORDER BY id", [case["id"]])]
                        for t in ("runs", "events")}
                vendors.append({"id": case["id"], "name": names[case["id"]], "status": case["status"],
                                "decided_by": case["decided_by"], "steps": steps(rows["runs"], rows["events"])})
        vendors.sort(key=lambda v: v["status"] not in BUSY)  # what is happening now comes first
        return {"summary": summary(vendors), "vendors": vendors}

    def full_view(self, case_id: int, can_act: bool) -> dict:
        with self.db.read() as db:
            case = self._case(db, case_id)
            last = self._last_run(db, case_id)
            uploads = [{k: u[k] for k in ("id", "slot", "filename", "docs", "created_at")}
                       for u in self._uploads(db, case_id)]
            messages = [dict(m) for m in db.execute(
                "SELECT sender, text, pressure, created_at FROM messages WHERE case_id = ? ORDER BY id", [case_id])]
            emails = [dict(e) for e in db.execute(
                "SELECT milestone, subject, body, status, error, created_at FROM emails WHERE case_id = ? ORDER BY id",
                [case_id])]
            newest = db.execute("SELECT MAX(id) FROM messages WHERE case_id = ?", [case_id]).fetchone()[0] or 0
            others = {i: called(i, self._case(db, i)["form"]) for i in case["linked"]
                      if db.execute("SELECT 1 FROM cases WHERE id = ?", [i]).fetchone()}
            related = self._related(db, case)
            stages = self._stages(db, case) if case["status"] in BUSY else []
            said = db.execute("SELECT text FROM events WHERE case_id = ? AND kind IN ('approve', 'reject', 'close') ORDER BY id DESC LIMIT 1",
                              [case_id]).fetchone()
            why = said["text"].partition(": ")[2] if said and case["decided_by"] not in (None, "agent") else ""
        if can_act and newest > case["message_seen"]:  # an approver opened it; an admin looking doesn't count
            with self.db.open() as db:
                update(db, "cases", case_id, message_seen=newest)
        lead, story = lead_problem(case, last), tell(case, last, others)
        listed_already = (story["feature"] or {}).get("kind") == "list"
        return {k: case[k] for k in ("id", "status", "form", "asks", "decided_by", "updated_at")} | {
            "story": story, "answers": answers(last, lead, bool(story["feature"]), listed_already, related),
            "document": document_for(about_papers(lead, last), uploads), "busy": case["status"] in BUSY, "stages": stages, "silent": self._is_silent(case),
            "actions": self._actions(case) if can_act else [], "failed_checks": open_problems(last, case),
            "other_account": case["other_account"] if any(p["issue"] == "D4" for p in open_problems(last, case))
            and case["status"] in (UNDER_REVIEW, WAITING) else "",
            "suggested_reject": suggested_reject(case, last), "decided_why": why,
            "suggested": suggested_ask(case, last), "uploads": uploads, "messages": messages, "emails": emails,
            "email_on": bool(self.mailer), "simulated": getattr(self.lookups, "simulated", False)}

    def compare(self, space: str = "") -> list[dict]:
        """Arka beside a rules-only system, on every case we have."""
        with self.db.read() as db:
            cases = [as_dict(r) for r in db.execute("SELECT * FROM cases WHERE space = ? ORDER BY id", [space])]
            runs = {c["id"]: [] for c in cases}
            for run in map(as_dict, db.execute(
                    "SELECT * FROM runs WHERE case_id IN (SELECT id FROM cases WHERE space = ?) "
                    "AND finished_at IS NOT NULL AND rule != 'question' ORDER BY id", [space])):
                runs[run["case_id"]].append(run)
            names = self._names(db, space)
        out, accounts = [], {}
        for case in cases:
            result, why = judge(case["form"], self.lookups, accounts)
            if case["account"]:
                accounts.setdefault(case["account"], case["pan"])
            busy, last = case["status"] in BUSY, (runs[case["id"]] or [None])[-1]
            out.append({"id": case["id"], "name": names[case["id"]], "rules": result,
                        "rules_why": why, "short": short_reason(case | {"status": last["status"]} if last and not busy else case, last),
                        "better": "" if busy else better(case, runs[case["id"]], result, why),
                        # what Arka said, even if an approver decided differently later
                        "agent": case["status"] if busy else (last or case)["status"]})
        return out[::-1]

    def events(self, case_id: int, after: int = 0) -> list[dict]:
        """The live run view asks for this every second."""
        with self.db.read() as db:
            self._case(db, case_id)
            return [as_dict(e) for e in db.execute(
                "SELECT * FROM events WHERE case_id = ? AND id > ? ORDER BY id", [case_id, after])]

    def reset_demo(self, by: str) -> list[str]:
        """Deletes every case and every visitor's copy, then puts the sample cases back. Returns the files to remove."""
        with self.db.open() as db:
            paths = Copies(self.db, self.settings).start_again(db)
            insert(db, "events", actor=by, kind="reset", text="Reset the demo", created_at=stamp())
        return paths

    # ---------- small helpers ----------

    def _case(self, db, case_id: int) -> dict:
        case = as_dict(db.execute("SELECT * FROM cases WHERE id = ?", [case_id]).fetchone())
        if not case:
            raise NotFound("Not found")
        # An older application stays closed once the vendor has applied again.
        case["newest"] = db.execute("SELECT 1 FROM cases WHERE vendor_id = ? AND id > ? AND space = ?",
                                    [case["vendor_id"], case_id, case["space"]]).fetchone() is None
        return case

    def _own(self, db, vendor: dict, case_id: int) -> dict:
        case = self._case(db, case_id)
        if case["vendor_id"] != vendor["id"] or case["space"] != vendor.get("space", ""):
            raise NotFound("Not found")  # same answer as a case that doesn't exist
        return case

    @staticmethod
    def _uploads(db, case_id: int) -> list[dict]:
        return [as_dict(u) for u in db.execute("SELECT * FROM uploads WHERE case_id = ? ORDER BY id", [case_id])]

    @staticmethod
    def _last_run(db, case_id: int) -> dict | None:
        return as_dict(db.execute("SELECT * FROM runs WHERE case_id = ? AND finished_at IS NOT NULL "
                                  "AND rule != 'question' ORDER BY id DESC LIMIT 1", [case_id]).fetchone())

    @staticmethod
    def _save_files(db, case_id: int, files: list[dict]):
        batch = db.execute("SELECT COALESCE(MAX(batch), 0) + 1 AS n FROM uploads WHERE case_id = ?",
                           [case_id]).fetchone()["n"]
        for f in files:
            insert(db, "uploads", case_id=case_id, batch=batch, slot=f["slot"], filename=f["filename"],
                   path=str(f["path"]), created_at=stamp())

    @staticmethod
    def _flag(db, case_id: int, place: str):
        """Stays on the case even if the file is replaced later."""
        places = as_dict(db.execute("SELECT instructions_in FROM cases WHERE id = ?",
                                    [case_id]).fetchone())["instructions_in"]
        if place not in places:
            update(db, "cases", case_id, instructions_in=places + [place])

    @staticmethod
    def _log(db, case_id, actor, kind, text, data=None, run_id=None):
        insert(db, "events", case_id=case_id, run_id=run_id, actor=actor, kind=kind, text=text,
               data=data or {}, created_at=stamp())

    def _show(self, case_id: int, run_id: int, finding: Finding):
        with self.db.open() as db:
            self._log(db, case_id, "agent", "finding", finding.text, finding.to_dict(), run_id)

    @staticmethod
    def _say(db, case_id, sender, text):
        insert(db, "messages", case_id=case_id, sender=sender, text=text, created_at=stamp())

    def _email(self, db, case, milestone, reasons: list[str]):
        """Saved with the decision; send_emails() posts it afterwards."""
        name = " ".join(called(case["id"], case["form"]).split())  # no line breaks in a subject
        if other := goes_by(self._last_run(db, case["id"])):
            name = f"{other} (applied as {name})"
        subject = {APPROVED: f"{name} is clear to proceed", UNDER_REVIEW: f"{name} needs your decision",
                   REJECTED: f"{name} was rejected", ON_HOLD: f"{name} is on hold"}[milestone]
        opening = {APPROVED: "This vendor is approved. You can go ahead with them.",
                   UNDER_REVIEW: "Arka stopped here because a person needs to decide.",
                   ON_HOLD: "The approval was taken back. Please don't go ahead with this vendor for now.",
                   REJECTED: "Arka rejected this vendor. You can reopen the case if this looks wrong."}[milestone]
        lines = [opening, "", "Why:", *(f"- {r}" for r in reasons)]
        if self.settings.app_url:
            lines += ["", f"Open the case: {self.settings.app_url.rstrip('/')}/case/{case['id']}"]
        if getattr(self.lookups, "simulated", False):
            lines += ["", "Prototype: registry and bank answers are simulated."]
        insert(db, "emails", case_id=case["id"], milestone=milestone, subject=subject, body="\n".join(lines),
               created_at=stamp(), status="private" if case["space"] else "waiting")


def called(case_id: int, form: dict) -> str:
    return form.get("business_name") or f"Case {case_id}"


def doubts_in(docs: list[Doc], form: dict) -> int:
    """How many values are missing or differ from the form."""
    numbers = {"gst_certificate": {"gstin": ids.clean}, "pan_card": {"pan": ids.clean},
               "cheque": {"account_number": ids.clean_account, "ifsc": ids.clean},
               "bank_letter": {"account_number": ids.clean_account, "ifsc": ids.clean}}
    names = {"gst_certificate": "legal_name"}
    doubts = 0
    for doc in docs:
        for field, tidy in numbers.get(doc.type, {}).items():
            doubts += not doc.fields.get(field) or tidy(doc.fields[field]) != tidy(form.get(field))
        if doc.type in numbers or doc.type == "shop_licence":
            doubts += not doc.fields.get(names.get(doc.type, "name"))
    return doubts


def issue_label(issue: str, setup: dict) -> str:
    """What the vendor calls it."""
    check, _, item = issue.partition(".")
    if check in ("D1", "D2") and item in DOC_LABELS:
        return DOC_LABELS[item]
    custom = {c["id"]: c["label"] for c in setup["custom"]}
    if item.removeprefix("custom:") in custom:
        return custom[item.removeprefix("custom:")]
    return {"H12": "tax number", "E5": "business name", "E5.type": "business type", "H7.pan": "PAN", "H7.gstin": "GSTIN", "H8": "GSTIN", "B1": "company or LLP number",
            "B2": "Udyam number"}.get(issue, "bank account details")


def replaced(issue: str, slots: set[str], corrected: bool) -> bool:
    """Did this reply bring something new for the issue?"""
    check, _, item = issue.partition(".")
    if check in ("H12", "H7", "H8", "H9", "B1", "B2", "E5"):
        return corrected or bool(slots)
    return bool(slots & {item, f"custom:{item}", "combined"})


def listed(asks: list[str]) -> str:
    return asks[0] if len(asks) == 1 else "\n".join(f"{i}. {ask}" for i, ask in enumerate(asks, 1))


# Words that would promise a result, reveal a suspicion or send the vendor somewhere else.
NOT_ALLOWED = re.compile(r"approv|accepted|we (can |will |\'ll )?accept (it|this|that|your)|guarantee|fraud|suspici|"
                         r"risk|fake|forg|https?:|www\.|@|\d{4,}", re.IGNORECASE)


def safe_response(text: str) -> str:
    """Use the AI's opening only if it is short and harmless. Otherwise the fixed wording is used."""
    text = " ".join((text or "").split())
    return "" if len(text) > 350 or NOT_ALLOWED.search(text) else text


# A description that vouches for a document would make a forged one look better.
VOUCHES = re.compile(r"genuine|authentic|verif|valid|legit|approv|trust|correct|proves|https?:|www\.", re.IGNORECASE)


def safe_about(doc: Doc) -> str:
    """The AI's one line about a supporting document, or nothing if it says more than what it looks like."""
    about = doc.fields.get("about") or ""
    about = re.sub(r"\ban official (?=[^aeiou])", "a ", about, flags=re.IGNORECASE)  # it likes this word, and can't know
    about = re.sub(r"\bofficial ", "", about, flags=re.IGNORECASE)
    return "" if doc.instructions or len(about) > 140 or VOUCHES.search(about) else about


def custom_documents(setup: dict) -> list[dict]:
    return [{"id": c["id"], "label": c["label"]} for c in setup["custom"]]


def first_look(slot: str, docs: list[Doc]) -> str:
    """Something the vendor can put right before sending. It's one quick reading, so it only suggests."""
    if slot not in PLACE.values():
        return ""
    label, right = DOC_LABELS[slot], [d for d in docs if PLACE.get(d.type) == slot]
    if not right:
        seen = [d.type for d in docs if d.type in READABLE and d.type != "unknown"]
        return f"This looks like {READABLE[seen[0]]}. We need {a(label)} here." if seen else \
            f"This doesn't look like {a(label)}. Please check the file."
    key = {"gst_certificate": "gstin", "pan_card": "pan"}.get(slot)
    if key and not all(d.fields.get(key) for d in right):
        return f"We couldn't read the {FIELD_LABELS[key]}. Send a clearer copy if you have one."
    return ""


def current_documents(uploads: list[dict]) -> list[Doc]:
    """A newer upload replaces older documents of the same type.

    Documents sent together all count, so a second cheque can't hide behind the first.
    Supporting documents never count.
    """
    newest: dict[str, tuple[int, list[Doc]]] = {}
    for upload in uploads:
        if upload["slot"] == SUPPORTING:
            continue
        for raw in upload["docs"] or []:
            doc = Doc(**raw)
            kind = "bank_proof" if doc.type in ("cheque", "bank_letter") else doc.type
            batch, docs = newest.get(kind, (0, []))
            if upload["batch"] > batch:
                newest[kind] = (upload["batch"], [doc])
            else:
                docs.append(doc)
    return [doc for _, docs in newest.values() for doc in docs]


def open_problems(run: dict | None, case: dict) -> list[dict]:
    """What the approver must be warned about before approving."""
    if not run:
        return [{"issue": "", "text": "No checks have finished"}]
    found = [{"issue": f["issue"], "text": f["text"], "status": f["status"]}
             for f in run["findings"] if f["status"] not in FINE]
    if case["other_account"] and not any(f["issue"] == "D4" for f in run["findings"]):  # they wrote it during the review
        found.insert(0, {"issue": "D4", "text": "A message asks to be paid into a different bank account", "status": REVIEW})
    return found
