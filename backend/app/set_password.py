"""Create a staff account, or give it a new password. The password is typed here and never stored as text.

On the server:  sudo vendor-app app.set_password admin admin
"""
import sys
from getpass import getpass

from .auth import Accounts, AuthError
from .db import Database
from .settings import Settings


def set_password(accounts: Accounts, uid: str, role: str, password: str) -> str:
    if not accounts.exists(uid):
        accounts.create(uid, role, password)
        return f"Created {uid}"
    user = next(u for u in accounts.all() if u["uid"] == uid)
    if user["role"] != role:
        raise AuthError(f"{uid} exists, but its role is {user['role']}")
    accounts.replace_password(user, password)
    return f"New password set for {uid}"


def main() -> int:
    if len(sys.argv) != 3 or sys.argv[2] not in ("admin", "approver"):
        print("Use: app.set_password <user id> <admin or approver>")
        return 2
    first, again = getpass("New password (nothing shows as you type): "), getpass("Type it again: ")
    if first != again:
        print("Those didn't match. Nothing was changed.")
        return 1
    settings = Settings()
    try:
        print(set_password(Accounts(Database(settings.db_path), settings), sys.argv[1].strip().lower(), sys.argv[2], first))
    except AuthError as problem:
        print(f"{problem}. Nothing was changed.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
