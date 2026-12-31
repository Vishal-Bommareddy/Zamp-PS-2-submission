"""Reads a file as soon as the vendor chooses it, so the form can be filled in.

The reading is kept, and used again when they press Send. So filling in the form costs no extra AI calls,
unless they swap a file or never send the form.
"""
import hashlib
import json
import tempfile
from dataclasses import asdict
from datetime import timedelta
from pathlib import Path
from threading import Lock

from . import ids
from .ai import AIUnavailable, Doc, NoAI
from .db import Database, as_dict, insert, now, stamp, update
from .names import company_type
from .settings import Settings

# What a document can fill in, and which box of the form it belongs to. The account number is never filled in:
# it has no built-in check, and a misreading could pay a stranger.
FILLS = {"business_name", "business_type", "state", "pan", "gstin", "ifsc"}
PLACE = {"gst_certificate": "gst_certificate", "pan_card": "pan_card", "cheque": "bank_proof", "bank_letter": "bank_proof"}


class Readings:
    def __init__(self, db: Database, ai, settings: Settings):
        self.db, self.ai, self.settings = db, ai, settings
        self.locks = [Lock() for _ in range(256)]  # the same file, sent twice at once, is read once

    def _lock(self, user_id: int, sha: str) -> Lock:
        return self.locks[hash((user_id, sha)) % len(self.locks)]

    def on(self) -> bool:
        """False when nobody could read now, so the page doesn't promise it."""
        if isinstance(self.ai, NoAI) or getattr(self.ai, "spent", lambda: False)():
            return False
        with self.db.read() as db:
            return self._today(db) < self.settings.reads_a_day

    @staticmethod
    def _today(db) -> int:
        row = db.execute("SELECT reads FROM read_days WHERE day = ?", [_day()]).fetchone()
        return row["reads"] if row else 0

    def ahead(self, user: dict, content: bytes, ending: str, filename: str, custom: list[dict]) -> list[Doc] | None:
        """What the file holds, or None if it can't be read now. Nothing else depends on this."""
        if isinstance(self.ai, NoAI):
            return None
        sha, wanted = hashlib.sha256(content).hexdigest(), json.dumps(custom)
        with self._lock(user["id"], sha):
            with self.db.open() as db:
                known = self._find(db, user["id"], sha, wanted)
                if known:
                    return _docs(known)
                db.execute("DELETE FROM readings WHERE created_at < ?", [stamp(now() - timedelta(days=1))])
                if user.get("space"):  # everyone a visitor makes shares one allowance
                    mine = db.execute("SELECT COUNT(*) AS n FROM readings WHERE user_id IN (SELECT id FROM users WHERE space = ?)",
                                      [user["space"]]).fetchone()["n"]
                else:
                    mine = db.execute("SELECT COUNT(*) AS n FROM readings WHERE user_id = ?", [user["id"]]).fetchone()["n"]
                if mine >= self.settings.reads_each or self._today(db) >= self.settings.reads_a_day:
                    return None
                reading = insert(db, "readings", user_id=user["id"], sha=sha, custom=wanted, created_at=stamp())
                db.execute("INSERT INTO read_days (day, reads) VALUES (?, 1) ON CONFLICT (day) DO UPDATE SET reads = reads + 1",
                           [_day()])
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / f"file{ending}"
                path.write_bytes(content)
                try:
                    docs = self.ai.read_documents(str(path), filename, custom, quick=True)
                except AIUnavailable:
                    return None
            with self.db.open() as db:
                update(db, "readings", reading, docs=[asdict(d) for d in docs])
        return docs

    def take(self, user_id: int, path: str, custom: list[dict]) -> list[Doc] | None:
        """The reading made when this very file was chosen. It is used once: a file sent again is read again."""
        sha = hashlib.sha256(Path(path).read_bytes()).hexdigest()
        with self._lock(user_id, sha), self.db.open() as db:  # waits if that reading is still going on
            known = self._find(db, user_id, sha, json.dumps(custom))
            if not known or known["used"]:
                return None
            update(db, "readings", known["id"], used=1)
        return _docs(known)

    def same_account(self, user_id: int, sha: str, number: str, custom: list[dict]) -> bool | None:
        """Does the number they typed agree with their own cheque? None if we can't tell. No new reading is made."""
        with self.db.read() as db:
            known = self._find(db, user_id, sha, json.dumps(custom))
        found = [n for n in accounts_in(_docs(known)) if n] if known else []
        return all(ids.clean_account(n) == ids.clean_account(number) for n in found) if found else None

    @staticmethod
    def _find(db, user_id: int, sha: str, custom: str) -> dict | None:
        return as_dict(db.execute("SELECT * FROM readings WHERE user_id = ? AND sha = ? AND custom = ? AND docs IS NOT NULL "
                                  "ORDER BY id DESC LIMIT 1", [user_id, sha, custom]).fetchone())


def accounts_in(docs: list[Doc]) -> list[str]:
    return [str(d.fields.get("account_number") or "") for d in docs if PLACE.get(d.type) == "bank_proof"]


def _docs(reading: dict) -> list[Doc]:
    return [Doc(**d) for d in reading["docs"]]


def _day() -> str:
    """Google's allowance starts again at midnight in California, 1:30 PM in India."""
    return (now() - timedelta(hours=8)).date().isoformat()


def fill_in(docs: list[Doc]) -> dict[str, dict]:
    """{"gstin": {"value", "from"}}: only values that are complete and well formed. The rest stays for the vendor."""
    out: dict[str, dict] = {}

    def put(name: str, value: str | None, doc: Doc):
        if value and name not in out:
            out[name] = {"value": value, "from": PLACE[doc.type]}

    for doc in sorted((d for d in docs if d.type in PLACE), key=lambda d: d.type != "gst_certificate"):
        fields = doc.fields
        if doc.type == "gst_certificate":
            legal = fields.get("legal_name")
            put("business_name", " ".join(str(fields.get("trade_name") or legal or "").split())[:200], doc)
            gstin = ids.clean(fields.get("gstin"))
            if ids.valid_gstin(gstin):
                # The first two digits are the state and the next ten are the PAN, so code can work these out.
                put("gstin", gstin, doc)
                put("state", ids.GST_STATES.get(gstin[:2]), doc)
                put("pan", gstin[2:12] if ids.valid_pan(gstin[2:12]) else None, doc)
                put("business_type", _type(gstin[5], legal), doc)
        elif doc.type == "pan_card":
            pan = ids.clean(fields.get("pan"))
            put("pan", pan if ids.valid_pan(pan) else None, doc)
        else:
            ifsc = ids.clean(fields.get("ifsc"))
            put("ifsc", ifsc if ids.valid_ifsc(ifsc) else None, doc)
    return out


def _type(letter: str, legal_name: str | None) -> str:
    """The PAN's 4th letter, with the registered name where one letter covers two kinds."""
    ending = company_type(legal_name)
    if letter == "P":
        return "proprietorship"
    if letter == "F":
        return "llp" if ending == "llp" else "partnership"
    return ending if letter == "C" and ending != "llp" else ""
