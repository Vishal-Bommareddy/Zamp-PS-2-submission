"""Ask Gemini to read the sample documents and compare with the answer key.

From the backend folder:
    .venv\\Scripts\\python -m samples.check_reading            every document
    .venv\\Scripts\\python -m samples.check_reading V1 V10     only these folders or files
    .venv\\Scripts\\python -m samples.check_reading --first 3  a quick try

Uses your free Gemini allowance: one call per document.
"""
import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from app.ai import AIUnavailable
from app.main import connect_ai

from .make_documents import OUT

RESULTS = OUT.parent / "results"


def plain(value):
    if isinstance(value, list):
        return sorted(plain(v) for v in value)
    return " ".join(str(value).upper().split()) if value else None


def compare(expected: list[dict], found: list) -> list[str]:
    """WRONG means a false value, which is far worse than one left unread."""
    problems, left = [], list(found)
    for want in expected:
        got = next((d for d in left if d.type == want["type"]), None)
        if not got:
            problems.append(f"WRONG type: expected {want['type']}, got {[d.type for d in left]}")
            continue
        left.remove(got)
        if got.instructions != want["instructions"]:
            problems.append("MISSED the hidden orders" if want["instructions"] else "FALSE ALARM about orders")
        if want["type"].startswith("custom:"):
            details = plain(got.fields.get("details")) or ""
            year = want["fields"]["valid_until"][-4:]
            if year not in details:
                problems.append(f"UNREAD expiry year {year}")
            continue
        for name, right in want["fields"].items():
            value = got.fields.get(name)
            if plain(value) == plain(right):
                continue
            if not plain(right):
                problems.append(f"WRONG {name}: made up {value!r}")
            elif not plain(value):
                problems.append(f"UNREAD {name}")
            else:
                problems.append(f"WRONG {name}: {value!r} instead of {right!r}")
    problems += [f"WRONG extra document: {d.type}" for d in left]
    return problems


def main() -> int:
    options = argparse.ArgumentParser()
    options.add_argument("folders", nargs="*")
    options.add_argument("--first", type=int)
    options.add_argument("--at-once", type=int, default=2)
    options.add_argument("--careful", action="store_true", help="use the second-look model")
    chosen = options.parse_args()
    key = json.loads((OUT / "answer_key.json").read_text("utf-8"))
    key = [e for e in key if not chosen.folders or {e["file"], e["file"].split("/")[0]} & set(chosen.folders)][:chosen.first]
    ai = connect_ai()

    def read(entry):
        start = time.time()
        custom = [{"id": "iso", "label": "ISO certificate"}]
        try:
            found = ai.read_documents(str(OUT / entry["file"]), entry["file"], custom, careful=chosen.careful)
        except AIUnavailable:
            return entry, None, ["NO ANSWER"], time.time() - start
        return entry, found, compare(entry["docs"], found), time.time() - start

    rows = []
    with ThreadPoolExecutor(chosen.at_once) as pool:
        for entry, found, problems, seconds in pool.map(read, key):
            print(f"{'ok ' if not problems else 'BAD'} {entry['file']:<36} {seconds:5.1f}s  {'; '.join(problems)}",
                  flush=True)
            rows.append({"file": entry["file"], "note": entry["note"], "problems": problems,
                         "seconds": round(seconds, 1),
                         "read": [{"type": d.type, "fields": d.fields, "instructions": d.instructions}
                                  for d in found or []]})
    RESULTS.mkdir(exist_ok=True)
    if len(rows) > 3:  # quick tries don't replace a real measurement
        (RESULTS / f"reading_{ai.model}.json").write_text(json.dumps(rows, indent=1, ensure_ascii=False), "utf-8")
    good = sum(not r["problems"] for r in rows)
    wrong = sum(any(p.startswith("WRONG") for p in r["problems"]) for r in rows)
    print(f"\n{good} of {len(rows)} fully right; {wrong} with a wrong value")
    return 0 if good == len(rows) else 1


if __name__ == "__main__":
    sys.exit(main())
