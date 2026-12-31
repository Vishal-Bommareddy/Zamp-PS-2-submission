"""Run every sample vendor and print expected against actual.

From the backend folder:  .venv\\Scripts\\python -m samples.run
"""
import json
import sys
import tempfile
from pathlib import Path

from app.auth import Accounts
from app.cases import Cases
from app.db import Database, as_dict
from app.lookups import SimulatedLookups
from app.settings import Settings

from .typed_ai import TypedAI
from .vendors import SCENARIOS, VENDORS


class Bench:
    """A fresh, empty system in a temporary folder."""

    def __init__(self, folder: Path, down=(), ai_down=False):
        self.folder = folder
        self.settings = Settings(db_path=folder / "test.db", uploads=folder / "uploads")
        self.db = Database(self.settings.db_path)
        self.accounts = Accounts(self.db, self.settings)
        self.lookups, self.ai = SimulatedLookups(down=set(down)), TypedAI(ai_down)
        self.cases = Cases(self.db, self.settings, self.lookups, self.ai, sleep=lambda s: None)
        self.count = 0

    def new_vendor(self) -> dict:
        self.count += 1
        uid = f"vendor{self.count}"
        with self.db.open() as db:  # skips slow password hashing
            db.execute("INSERT INTO users (uid, role, password, created_at) VALUES (?, 'vendor', '-', '-')", [uid])
            return dict(db.execute("SELECT id, uid, role FROM users WHERE uid = ?", [uid]).fetchone())

    def files(self, found: dict) -> list[dict]:
        out = []
        for slot, docs in found.items():
            self.count += 1
            path = self.folder / f"{self.count}.json"
            path.write_text(json.dumps(docs), "utf-8")
            out.append({"slot": slot, "filename": f"{slot}.pdf", "path": path})
        return out

    def submit(self, sample: dict, user: dict | None = None) -> tuple[dict, int, str]:
        user = user or self.new_vendor()
        case_id = self.cases.submit(user, sample["form"], self.files(sample["files"]))
        return user, case_id, self.cases.process(case_id)

    def reply(self, user: dict, case_id: int, text="", changes=None, files=None) -> str:
        if self.cases.reply(user, case_id, text, changes, self.files(files or {})):
            return self.cases.process(case_id)
        self.cases.answer_during_review(case_id)
        return self.view(case_id)["status"]

    def view(self, case_id: int) -> dict:
        """What an approver sees, plus what only the database keeps."""
        with self.db.open() as db:
            case = self.cases._case(db, case_id)
            runs = [as_dict(r) for r in db.execute("SELECT * FROM runs WHERE case_id = ? ORDER BY id", [case_id])]
        return self.cases.full_view(case_id, can_act=True) | {"runs": runs} | {
            k: case[k] for k in ("setup", "attempts", "linked")}


def play(sample: dict, folder: Path) -> tuple[Bench, int, list[str], list[str], list[dict]]:
    """Returns the bench, the case, expected and actual statuses, and the first findings."""
    bench = Bench(folder, sample.get("down", ()), sample.get("ai_down", False))
    for name in sample["before"]:
        bench.submit(VENDORS[name])
    user, case_id, status = bench.submit(sample)
    first = bench.view(case_id)["runs"][-1]["findings"]
    expected, actual = [sample["expected"]], [status]
    for step, wanted in sample["then"]:
        expected.append(wanted)
        actual.append(bench.reply(user, case_id, **step))
    return bench, case_id, expected, actual, first


def main() -> int:
    wrong = 0
    for sample in SCENARIOS:
        with tempfile.TemporaryDirectory() as folder:
            bench, case_id, expected, actual, _ = play(sample, Path(folder))
            why = bench.view(case_id)["runs"][-1]["reasons"]
        good = expected == actual
        wrong += not good
        print(f"{'ok   ' if good else 'WRONG'} {sample['title']:<48} {' -> '.join(actual)}")
        if not good:
            print(f"      expected {' -> '.join(expected)}")
        print(f"      {why[0][:120] if why else ''}")
    print(f"\n{len(SCENARIOS) - wrong} of {len(SCENARIOS)} as expected (typed-in AI answers, simulated lookups)")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
