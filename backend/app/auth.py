"""User IDs, passwords and sessions. Google sign-in would replace only this file."""
import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta

from .db import Database, as_dict, insert, now, stamp, update
from .settings import Settings

ROLES = ("vendor", "approver", "admin")
UID = re.compile(r"[a-z0-9._-]{3,40}")
MIN_PASSWORD = 10
# Demo accounts have a random password nobody ever sees, so the only way in is the button.
DEMO_APPROVER, GUEST, GUEST_DAYS = "demo.approver", "guest-", 14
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
        self.db, self.settings = db, settings

    def create(self, uid: str, role: str, password: str | None = None, simple_ok: bool = False) -> str:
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
            if db.execute("SELECT 1 FROM users WHERE uid = ?", [uid]).fetchone():
                raise AuthError("That user ID is taken")
            insert(db, "users", uid=uid, role=role, password=hashed,
                   must_change=int(generated), created_at=stamp())
        return password

    def exists(self, uid: str) -> bool:
        with self.db.open() as db:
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

    def try_demo(self, role: str, ticket: str | None = None) -> tuple[str, dict, str | None]:
        """One click, no password. Returns the session, the user and a vendor's ticket.

        Every visitor gets a vendor account of their own. The ticket lets the same browser come back to
        it, so someone can apply, look at it as the approver, and return to answer.
        """
        if not self.settings.demo or role not in ("vendor", "approver"):
            raise AuthError("The demo isn't open")
        lasts = timedelta(hours=self.settings.session_hours)
        guest = self.who(ticket) if role == "vendor" else None
        if guest and guest["uid"].startswith(GUEST):
            with self.db.open() as db:
                return self._start(db, guest["id"], lasts), guest, ticket
        uid = DEMO_APPROVER if role == "approver" else GUEST + secrets.token_hex(3)
        hashed = hash_password(secrets.token_urlsafe(32))
        with self.db.open() as db:
            find = lambda: as_dict(db.execute("SELECT * FROM users WHERE uid = ?", [uid]).fetchone())
            if role == "vendor":
                today = db.execute("SELECT COUNT(*) FROM users WHERE uid LIKE ? AND created_at > ?",
                                   [GUEST + "%", stamp(now() - timedelta(days=1))]).fetchone()[0]
                if today >= self.settings.demo_vendors_a_day:
                    raise AuthError("The demo has had too many visitors today. Please try again tomorrow")
            if not find():
                insert(db, "users", uid=uid, role=role, password=hashed, must_change=0, created_at=stamp())
            user = find()
            if user["role"] != role:
                raise AuthError("The demo isn't open")
            new_ticket = self._start(db, user["id"], timedelta(days=GUEST_DAYS)) if role == "vendor" else None
            return self._start(db, user["id"], lasts), _public(user), new_ticket

    def who(self, token: str | None) -> dict | None:
        if not token:
            return None
        with self.db.open() as db:
            row = db.execute("SELECT users.* FROM sessions JOIN users ON users.id = sessions.user_id "
                             "WHERE sessions.token = ? AND sessions.expires_at > ?",
                             [_digest(token), stamp()]).fetchone()
        return _public(as_dict(row)) if row else None

    def sign_out(self, token: str | None):
        if token:
            with self.db.open() as db:
                db.execute("DELETE FROM sessions WHERE token = ?", [_digest(token)])

    def change_password(self, user: dict, old: str, new: str):
        if user["demo"]:
            raise AuthError("Demo accounts have no password to change")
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
            row = db.execute("SELECT id FROM users WHERE uid = ?", [uid.strip().lower()]).fetchone()
        if not row:
            raise AuthError("No such user")
        password = secrets.token_urlsafe(12)
        self._set(row["id"], password, must_change=1)
        return password

    def all(self) -> list[dict]:
        with self.db.open() as db:
            return [_public(as_dict(r)) for r in db.execute("SELECT * FROM users ORDER BY role, uid")]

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


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _public(user: dict) -> dict:
    demo = user["uid"] == DEMO_APPROVER or user["uid"].startswith(GUEST)
    return {k: user[k] for k in ("id", "uid", "role", "must_change", "created_at")} | {"demo": demo}
