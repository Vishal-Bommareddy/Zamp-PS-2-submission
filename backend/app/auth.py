"""User IDs, passwords and sessions. Google sign-in would replace only this file."""
import hashlib
import hmac
import os
import re
import secrets
import unicodedata
from datetime import datetime, timedelta

from .copies import Copies
from .db import Database, as_dict, insert, now, stamp, update
from .settings import Settings

ROLES = ("vendor", "approver", "admin")
UID = re.compile(r"[a-z0-9._-]{3,40}")
MIN_PASSWORD = 10
# A visitor's vendor starts as guest-ab12cd and takes its business name on applying.
GUEST, TICKET_DAYS = "guest-", 60
HASH_COST = dict(n=2**14, r=8, p=5, maxmem=64 * 1024 * 1024)  # slow on purpose


class AuthError(Exception):
    """The message is safe to show."""


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    return f"{salt.hex()}:{_scrypt(password, salt).hex()}"


def check_password(password: str, stored: str) -> bool:
    salt, digest = stored.split(":")
    return hmac.compare_digest(_scrypt(password, bytes.fromhex(salt)), bytes.fromhex(digest))


def _scrypt(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, **HASH_COST)


_NOBODY = hash_password(secrets.token_hex(16))


class Accounts:
    def __init__(self, db: Database, settings: Settings):
        self.db, self.settings, self.copies = db, settings, Copies(db, settings)

    def create(self, uid: str, role: str, password: str | None = None, simple_ok: bool = False,
               space: str = "") -> str:
        """Returns the password. A generated one must be changed at first sign-in."""
        uid = uid.strip().lower()
        if not UID.fullmatch(uid):
            raise AuthError("Use 3 to 40 letters, numbers, dots, dashes or underscores for the user ID")
        if role not in ROLES:
            raise AuthError("Unknown role")
        generated = password is None
        password = password or secrets.token_urlsafe(12)
        if not simple_ok:
            self._check_strength(uid, password)
        hashed = hash_password(password)
        with self.db.open() as db:
            if db.execute("SELECT 1 FROM users WHERE uid = ?", [uid]).fetchone() or space and uid in reserved():
                raise AuthError("That user ID is taken")
            if space and db.execute("SELECT COUNT(*) FROM users WHERE space = ? AND demo = 0",
                                    [space]).fetchone()[0] >= self.settings.demo_invites_each:
                raise AuthError(f"You can add {self.settings.demo_invites_each} vendors to your copy")
            insert(db, "users", uid=uid, role=role, password=hashed,
                   must_change=int(generated), created_at=stamp(), space=space)
        return password

    def exists(self, uid: str) -> bool:
        with self.db.read() as db:
            return db.execute("SELECT 1 FROM users WHERE uid = ?", [uid.strip().lower()]).fetchone() is not None

    def sign_in(self, uid: str, password: str) -> tuple[str, dict]:
        wrong = AuthError("Wrong user ID or password")
        with self.db.open() as db:
            user = as_dict(db.execute("SELECT * FROM users WHERE uid = ?", [uid.strip().lower()]).fetchone())
        # Always do the slow check, so timing doesn't reveal which IDs exist.
        correct = check_password(password, user["password"] if user else _NOBODY)
        if not user:
            raise wrong
        with self.db.open() as db:
            user = as_dict(db.execute("SELECT * FROM users WHERE id = ?", [user["id"]]).fetchone())
            if user["locked_until"] and datetime.fromisoformat(user["locked_until"]) > now():
                raise AuthError("Too many wrong tries. Please wait 15 minutes and try again")
            if correct:
                token = self._start(db, user["id"], timedelta(hours=self.settings.session_hours))
                update(db, "users", user["id"], bad_tries=0, locked_until=None)
                return token, _public(user)
            tries = user["bad_tries"] + 1
            if tries >= self.settings.max_bad_passwords:
                until = stamp(now() + timedelta(minutes=self.settings.lock_minutes))
                update(db, "users", user["id"], bad_tries=0, locked_until=until)
            else:
                update(db, "users", user["id"], bad_tries=tries)
        raise wrong

    @staticmethod
    def _start(db, user_id: int, lasts: timedelta) -> str:
        token = secrets.token_urlsafe(32)
        db.execute("DELETE FROM sessions WHERE expires_at < ?", [stamp()])
        db.execute("INSERT INTO sessions (token, user_id, expires_at) VALUES (?, ?, ?)",
                   [_digest(token), user_id, stamp(now() + lasts)])
        return token

    def try_demo(self, role: str, ticket: str | None = None, back: str = "") -> tuple[str, dict, str]:
        """One click, no password. Returns the session, the user and the ticket their browser keeps.

        The first click makes a private copy of Arka. Later ones from the same browser return to it: always
        to the same approver, and to a new vendor unless they go `back` to one that has applied.
        """
        if not self.settings.demo or role not in ("vendor", "approver"):
            raise AuthError("The demo isn't open")
        lasts = timedelta(hours=self.settings.session_hours)
        with self.db.open() as db:
            space = self.copies.find(db, ticket)
            mine = "SELECT * FROM users WHERE space = ? AND demo = 1 AND role = ?"
            if back:
                user = db.execute(mine + " AND uid = ?", [space["id"], role, back]).fetchone() if space else None
                if not user:
                    raise AuthError("That vendor is no longer here")
            elif not space:
                user = None
                today = db.execute("SELECT COUNT(*) FROM spaces WHERE created_at > ?",
                                   [stamp(now() - timedelta(days=1))]).fetchone()[0]
                if today >= self.settings.demo_visitors_a_day:
                    raise AuthError("The demo has had too many visitors today. Please try again tomorrow")
            else:
                user = db.execute(mine + (" AND id NOT IN (SELECT vendor_id FROM cases)" if role == "vendor" else ""),
                                  [space["id"], role]).fetchone()
                made = db.execute(mine.replace("*", "COUNT(*)"), [space["id"], role]).fetchone()[0]
                if not user and made >= self.settings.demo_vendors_each:
                    raise AuthError("You've made as many vendors as the demo allows. Go back to one, or delete one first")
            if user:
                self.copies.used(db, space["id"])
                return self._start(db, user["id"], lasts), _public(as_dict(user)), space["ticket"]
        password = easy_password()
        hashed = hash_password(password)  # slow on purpose, so not while others wait for the database
        uid = ("approver." if role == "approver" else GUEST) + secrets.token_hex(3)
        with self.db.open() as db:
            space = self.copies.find(db, ticket) or self.copies.new(db)
            user_id = insert(db, "users", uid=uid, role=role, password=hashed, must_change=0, created_at=stamp(),
                             demo=1, space=space["id"], shown_password=password)
            user = as_dict(db.execute("SELECT * FROM users WHERE id = ?", [user_id]).fetchone())
            return self._start(db, user_id, lasts), _public(user), space["ticket"]

    def can_go_back(self, ticket: str | None) -> list[str]:
        """The vendors this browser applied as, newest first."""
        with self.db.read() as db:
            space = self.copies.find(db, ticket)
            return [r["uid"] for r in db.execute(
                "SELECT uid FROM users WHERE space = ? AND demo = 1 AND role = 'vendor' "
                "AND id IN (SELECT vendor_id FROM cases) ORDER BY id DESC LIMIT 3", [space["id"]])] if space else []

    def sample_vendor(self, user: dict) -> dict:
        """A vendor in this visitor's copy, for an approver who wants to see a check without applying themselves."""
        self.only_visitor(user, "approver")
        token, vendor, _ = self.try_demo("vendor", self.ticket_of(user))
        self.sign_out(token)  # they stay signed in as the approver
        return vendor

    def other_side(self, user: dict, case_id: int) -> str:
        """The visitor's own vendor behind a case, so they can switch to it. The ready-made cases have none."""
        if not user["demo"]:
            return ""
        with self.db.read() as db:
            row = db.execute("SELECT uid FROM users WHERE demo = 1 AND space = ? AND id = (SELECT vendor_id FROM cases WHERE id = ?)",
                             [user["space"], case_id]).fetchone()
        return row["uid"] if row else ""

    def ticket_of(self, user: dict) -> str | None:
        """So signing in with a kept password also brings the rest of that copy to this browser."""
        if not user["demo"]:
            return None  # someone invited as a vendor must not become the approver
        with self.db.read() as db:
            row = db.execute("SELECT ticket FROM spaces WHERE id = ?", [user["space"]]).fetchone()
        return row["ticket"] if row else None

    @staticmethod
    def only_visitor(user: dict, role: str = ""):
        if not user["demo"] or role and user["role"] != role:
            raise AuthError("This is only for people trying Arka")

    def name_guest(self, user: dict, business: str, case_id: int):
        """guest-ab12cd becomes sunrise.traders, or sunrise.traders.2 if that is taken."""
        if not (user["demo"] and user["uid"].startswith(GUEST)):
            return
        plain = unicodedata.normalize("NFKD", business).encode("ascii", "ignore").decode().lower()
        name = re.sub(r"[^a-z0-9]+", ".", plain).strip(".")
        if len(name) > 30:  # stop at a full word when there is one
            name = name[:31].rsplit(".", 1)[0][:30]
        if len(name) < 3:
            name = "vendor." + user["uid"].removeprefix(GUEST)
        with self.db.open() as db:
            uid, n = name, 1
            while uid in reserved() or db.execute("SELECT 1 FROM users WHERE uid = ?", [uid]).fetchone():
                n += 1
                uid = f"{name}.{n}"
            update(db, "users", user["id"], uid=uid)
            db.execute("UPDATE events SET actor = ? WHERE case_id = ? AND actor = ?", [uid, case_id, user["uid"]])

    def sign_in_details(self, user: dict) -> dict:
        self.only_visitor(user)
        with self.db.read() as db:
            shown = db.execute("SELECT shown_password FROM users WHERE id = ?", [user["id"]]).fetchone()[0]
            space = db.execute("SELECT kept FROM spaces WHERE id = ?", [user["space"]]).fetchone()
        return {"uid": user["uid"], "password": shown, "named": not user["uid"].startswith(GUEST),
                "kept": bool(space and space["kept"])}

    def delete_guest(self, user: dict):
        self.only_visitor(user, "vendor")
        with self.db.open() as db:
            db.execute("DELETE FROM users WHERE id = ?", [user["id"]])  # and its sessions

    def who(self, token: str | None) -> dict | None:
        if not token:
            return None
        with self.db.read() as db:
            row = db.execute("SELECT users.* FROM sessions JOIN users ON users.id = sessions.user_id "
                             "WHERE sessions.token = ? AND sessions.expires_at > ?",
                             [_digest(token), stamp()]).fetchone()
            idle = row and self.copies.idle(db, row["space"])
        if idle:
            with self.db.open() as db:
                self.copies.used(db, row["space"])
        return _public(as_dict(row)) if row else None

    def sign_out(self, token: str | None):
        if token:
            with self.db.open() as db:
                db.execute("DELETE FROM sessions WHERE token = ?", [_digest(token)])

    def change_password(self, user: dict, old: str, new: str):
        if user["demo"]:
            raise AuthError("A demo account keeps the password it was given")
        with self.db.open() as db:
            stored = db.execute("SELECT password FROM users WHERE id = ?", [user["id"]]).fetchone()["password"]
        if not check_password(old, stored):
            raise AuthError("The current password is wrong")
        if old == new:
            raise AuthError("Choose a different password")
        self._check_strength(user["uid"], new)
        self._set(user["id"], new, must_change=0)

    def replace_password(self, user: dict, password: str):
        """For the person who runs the server. Everyone using the account is signed out."""
        self._check_strength(user["uid"], password)
        self._set(user["id"], password, must_change=0)

    def reset_password(self, uid: str) -> str:
        with self.db.open() as db:
            row = db.execute("SELECT id FROM users WHERE uid = ? AND space = ''", [uid.strip().lower()]).fetchone()
        if not row:
            raise AuthError("No such user")
        password = secrets.token_urlsafe(12)
        self._set(row["id"], password, must_change=1)
        return password

    def all(self) -> list[dict]:
        with self.db.read() as db:
            return [_public(as_dict(r)) for r in db.execute("SELECT * FROM users WHERE space = '' ORDER BY role, uid")]

    def _set(self, user_id: int, password: str, must_change: int):
        hashed = hash_password(password)
        with self.db.open() as db:
            update(db, "users", user_id, password=hashed, must_change=must_change, bad_tries=0, locked_until=None)
            db.execute("DELETE FROM sessions WHERE user_id = ?", [user_id])  # sign out everywhere

    @staticmethod
    def _check_strength(uid: str, password: str):
        if len(password) < MIN_PASSWORD or len(password) > 200:
            raise AuthError(f"Use a password of at least {MIN_PASSWORD} characters")
        if password.lower() == uid.lower():
            raise AuthError("The password can't be the user ID")


def reserved() -> set[str]:
    """User IDs a visitor can't take, even before the real account exists."""
    return {*ROLES, "reviewer", "demo", "guest", "arka", "support",
            *(os.getenv(f"{r.upper()}_UID", "").strip().lower() for r in ROLES)}


def easy_password() -> str:
    """Random, but easy to read and type: no letters or numbers that look alike."""
    pick = lambda: "".join(secrets.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(4))
    return f"{pick()}-{pick()}-{pick()}"


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _public(user: dict) -> dict:
    return {k: user[k] for k in ("id", "uid", "role", "must_change", "created_at", "space")} | {
        "demo": bool(user["demo"]), "private": bool(user["space"])}
