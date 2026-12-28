"""Numbers you may want to tune, and private values from backend/.env."""
import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

BACKEND = Path(__file__).resolve().parent.parent
load_dotenv(BACKEND / ".env")
DATA = Path(os.getenv("DATA_DIR") or BACKEND)  # on the server, data lives apart from the code


@dataclass
class Settings:
    db_path: Path = DATA / "app.db"
    uploads: Path = DATA / "uploads"

    # Unsuccessful replies allowed per issue before a person takes over.
    limits: dict = field(default_factory=lambda: {"general": 3, "bank": 2, "activity": 1})
    max_questions: int = 5
    max_replies: int = 10  # whole case, so nobody can loop forever

    max_tries: int = 3  # for a failed lookup or AI call
    retry_waits: tuple = (2, 5)  # seconds between tries

    silent_days: int = 7
    max_file_mb: int = 5
    max_files: int = 16  # five standard places plus ten of the client's own

    # Files read while the form is being filled in. Past these the vendor types, so Send still has AI calls left.
    reads_each: int = 15  # per vendor, or per visitor, in 24 hours
    reads_a_day: int = 300  # the whole site

    session_hours: int = 12
    demo: bool = os.getenv("DEMO", "false").strip().lower() == "true"  # "Try it" buttons on the sign-in page
    demo_visitors_a_day: int = 60
    demo_hours: int = 24  # a visitor's copy is deleted this long after its last use, unless they keep it
    demo_vendors_each: int = 10
    demo_invites_each: int = 5
    max_bad_passwords: int = 5
    lock_minutes: int = 15
    app_url: str = os.getenv("APP_URL", "").strip()  # used for links in emails
    secure_cookie: bool = os.getenv("SECURE_COOKIE", "false").lower() == "true"
