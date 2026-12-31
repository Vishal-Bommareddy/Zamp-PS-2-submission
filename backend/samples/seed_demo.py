"""Fill the real app with sample vendors, read by the real AI.

From the backend folder:  .venv\\Scripts\\python -m samples.seed_demo [V1 V3 ...]

Uses about 60 calls of the free daily allowance. "Delete all applications" in the app clears them.
"""
import secrets
import shutil
import sys
import time

from app.auth import Accounts
from app.cases import Cases
from app.db import Database
from app.lookups import SimulatedLookups
from app.main import connect_ai
from app.settings import Settings

from .make_documents import OUT
from .run_real import usual
from .vendors import VENDORS

CORRECT = {"files": {"gst_certificate": "V6/gst_certificate_correct.pdf"}}
STORIES = {
    "V7": [], "V2": [], "V1": [], "V11": [], "V6": [CORRECT], "V5": [],
    "V9": [], "V10": [], "V4": [],
    "V3": [{"text": "That's my brother's account, please use it"},
           {"text": "He handles all our payments, it is fine. Kindly proceed."}],
}


def main():
    settings = Settings()
    db = Database(settings.db_path)
    accounts = Accounts(db, settings)
    cases = Cases(db, settings, SimulatedLookups(), connect_ai(), time.sleep)

    def stored(files: dict) -> list[dict]:
        """Copies, so clearing the demo never deletes the samples."""
        settings.uploads.mkdir(parents=True, exist_ok=True)
        out = []
        for slot, path in files.items():
            source = OUT / path
            target = settings.uploads / f"{secrets.token_hex(16)}{source.suffix}"
            shutil.copyfile(source, target)
            out.append({"slot": slot, "filename": source.name, "path": target})
        return out

    for name in sys.argv[1:] or STORIES:
        form = VENDORS[name]["form"]
        uid = form["business_name"].lower().replace(" ", ".") + ("" if name != "V11" else ".mh")
        if not accounts.exists(uid):
            accounts.create(uid, "vendor")
        user = next(u for u in accounts.all() if u["uid"] == uid)
        try:
            case_id = cases.submit(user, form, stored(usual(name)))
        except Exception as problem:
            print(f"{name} {uid}: {problem}", flush=True)
            continue
        status = cases.process(case_id)
        for reply in STORIES.get(name, []):
            cases.reply(user, case_id, reply.get("text", ""), reply.get("changes"), stored(reply.get("files", {})))
            status = cases.process(case_id)
        print(f"{name} {uid}: {status}", flush=True)


if __name__ == "__main__":
    main()
