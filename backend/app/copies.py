"""Private copies of Arka, for people who press "Try".

Every account and case belongs to one space. The shared space is "" and is used by people who sign in
with a real login. Each visitor gets a space of their own, with its own approver, vendors and sample cases.
Nothing in one space can see another.
"""
import json
import secrets
from datetime import timedelta
from pathlib import Path

from .db import Database, insert, now, stamp, update
from .settings import Settings

SHARED = ""
TEMPLATE = "samples"  # an untouched set of the sample cases, which nobody can open
SAMPLES = ("trident.pumps", "sharma.displays", "nilgiri.office.supplies", "nilgiri.office.supplies.mh", "mahi.textiles",
           "kaveri.packaging", "orchid.labs", "falcon.interiors", "crestline.ventures", "verma.signs")
_IS_SAMPLE = f"vendor_id IN (SELECT id FROM users WHERE space = '' AND uid IN ({', '.join('?' for _ in SAMPLES)}))"
BUSY = ("checking", "retrying")


class Copies:
    def __init__(self, db: Database, settings: Settings):
        self.db, self.settings = db, settings

    # ---------- a visitor's space ----------

    def find(self, db, ticket: str | None):
        """The space this browser used before, if it still exists."""
        return db.execute("SELECT * FROM spaces WHERE ticket = ?", [ticket]).fetchone() if ticket else None

    def new(self, db):
        space = secrets.token_hex(8)
        db.execute("INSERT INTO spaces (id, ticket, kept, last_used, created_at) VALUES (?, ?, 0, ?, ?)",
                   [space, secrets.token_urlsafe(32), stamp(), stamp()])
        self._make_template(db)
        self.copy_samples(db, TEMPLATE, space)
        return db.execute("SELECT * FROM spaces WHERE id = ?", [space]).fetchone()

    def used(self, db, space: str):
        """Written at most every ten minutes, because an open page asks for news every few seconds."""
        if space:
            db.execute("UPDATE spaces SET last_used = ? WHERE id = ? AND last_used < ?",
                       [stamp(), space, stamp(now() - timedelta(minutes=10))])

    def keep(self, space: str):
        with self.db.open() as db:
            db.execute("UPDATE spaces SET kept = 1 WHERE id = ?", [space])

    # ---------- the sample cases ----------

    def prepare(self):
        """At start-up: save the untouched samples, and close the demo accounts that used to be shared."""
        with self.db.open() as db:
            self._make_template(db)
            old = "demo = 1 AND space = ''"
            db.execute(f"DELETE FROM sessions WHERE user_id IN (SELECT id FROM users WHERE {old})")
            db.execute(f"DELETE FROM users WHERE {old} AND id NOT IN (SELECT vendor_id FROM cases)")

    def _make_template(self, db):
        if not db.execute("SELECT 1 FROM cases WHERE space = ? LIMIT 1", [TEMPLATE]).fetchone():
            self.copy_samples(db, SHARED, TEMPLATE)

    @staticmethod
    def copy_samples(db, source: str, target: str):
        """The stored files are not copied. Both cases point at the same ones."""
        def again(table: str, row, **changes) -> int:
            return insert(db, table, **({k: row[k] for k in row.keys() if k != "id"} | changes))

        cases, links = {}, {}
        rows = db.execute(f"SELECT * FROM cases WHERE space = ? AND status NOT IN (?, ?) AND {_IS_SAMPLE} ORDER BY id",
                          [source, *BUSY, *SAMPLES]).fetchall()
        for row in rows:
            fresh = {"space": target, "linked": "[]"}
            if row["waiting_since"] and target != TEMPLATE:
                fresh["waiting_since"] = stamp()  # or it would look like a week of silence
            case_id = cases[row["id"]] = again("cases", row, **fresh)
            links[case_id] = json.loads(row["linked"])
            part = lambda table: db.execute(f"SELECT * FROM {table} WHERE case_id = ? ORDER BY id", [row["id"]]).fetchall()
            for upload in part("uploads"):
                again("uploads", upload, case_id=case_id)
            runs = {run["id"]: again("runs", run, case_id=case_id) for run in part("runs")}
            for event in part("events"):
                again("events", event, case_id=case_id, run_id=runs.get(event["run_id"]))
            messages = {m["id"]: again("messages", m, case_id=case_id) for m in part("messages")}
            update(db, "cases", case_id, message_seen=messages.get(row["message_seen"], 0))
            for email in part("emails"):
                again("emails", email, case_id=case_id, **({} if target in (SHARED, TEMPLATE) else {"status": "private"}))
        for case_id, linked in links.items():
            update(db, "cases", case_id, linked=[cases[i] for i in linked if i in cases])

    def reset_samples(self, space: str):
        """Only the sample cases go back. Vendors the visitor made stay as they are."""
        with self.db.open() as db:
            paths = _paths(db, f"space = ? AND {_IS_SAMPLE}", [space, *SAMPLES])
            db.execute(f"DELETE FROM cases WHERE space = ? AND {_IS_SAMPLE}", [space, *SAMPLES])
            self.copy_samples(db, TEMPLATE, space)
            paths = unused(db, paths)
        remove(paths)

    # ---------- clearing up ----------

    def clean(self) -> int:
        """Deletes the copies nobody chose to keep, a day after they were last used."""
        with self.db.open() as db:
            old = [r["id"] for r in db.execute(
                "SELECT id FROM spaces WHERE kept = 0 AND last_used < ? AND id NOT IN "
                "(SELECT space FROM cases WHERE status IN (?, ?))",
                [stamp(now() - timedelta(hours=self.settings.demo_hours)), *BUSY])]
            paths = []
            for space in old:
                paths += _paths(db, "space = ?", [space])
                self._delete(db, space)
            paths = unused(db, paths)
        remove(paths)
        return len(old)

    @staticmethod
    def _delete(db, space: str):
        db.execute("DELETE FROM cases WHERE space = ?", [space])
        db.execute("DELETE FROM users WHERE space = ?", [space])
        db.execute("DELETE FROM spaces WHERE id = ?", [space])

    def start_again(self, db) -> list[str]:
        """For the admin: every copy and every shared case goes, and the shared samples come back."""
        self._make_template(db)
        paths = _paths(db, "space != ?", [TEMPLATE])
        for row in db.execute("SELECT id FROM spaces").fetchall():
            self._delete(db, row["id"])
        db.execute("DELETE FROM cases WHERE space != ?", [TEMPLATE])
        self.copy_samples(db, TEMPLATE, SHARED)
        return unused(db, paths)


def _paths(db, which: str, values: list) -> list[str]:
    return [r["path"] for r in db.execute(
        f"SELECT path FROM uploads WHERE case_id IN (SELECT id FROM cases WHERE {which})", values)]


def unused(db, paths: list[str]) -> list[str]:
    """Several copies can point at one stored file, so it goes only with the last of them."""
    return [p for p in dict.fromkeys(paths) if not db.execute("SELECT 1 FROM uploads WHERE path = ?", [p]).fetchone()]


def remove(paths: list[str]):
    for path in paths:
        try:
            Path(path).unlink(missing_ok=True)
        except OSError:
            pass  # open in a viewer; the application itself is already gone
