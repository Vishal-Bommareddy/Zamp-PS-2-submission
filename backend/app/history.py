"""The dashboard: every time Arka checked a vendor, what it did about it, and what a person decided after."""
import re
from datetime import datetime
from statistics import median

from .checks import DOC_LABELS, VENDOR
from .decide import APPROVED, REJECTED, RETRYING, UNDER_REVIEW, WAITING
from .story import goes_by, lower_first, short_reason

ACTIONS = ("approve", "reject", "ask", "close", "reopen")

# What we asked a vendor for, in a few words.
NEEDS = {
    "H2": "the right PAN", "H3": "the right GSTIN", "H4": "a matching PAN and GSTIN", "H5": "the right state",
    "H6": "the right IFSC", "H7.pan": "the right PAN", "H7.gstin": "the right GSTIN",
    "H7.account": "the right account number", "H8": "a GSTIN we can find", "H9": "a working bank account",
    "H12": "the right tax number", "H13": "bank details", "E1": "an account in the business's name", "E3": "a clearer description", "E5": "the right business name", "E5.type": "the right business type",
    "B1": "the right company number", "B2": "the right Udyam number", "C": "a document that meets your rule",
}


def needed(findings: list[dict]) -> list[str]:
    open_ones = [f for f in findings if f["status"] == VENDOR]
    if any(f["issue"] in ("H7.pan", "H7.gstin") for f in open_ones):
        open_ones = [f for f in open_ones if f["check"] != "H4"]  # it says which of the two is wrong
    out = []
    for f in open_ones:
        document = DOC_LABELS.get(f["item"])
        if f["check"] == "D2" and document:
            out.append(f"a clearer {document}")
        elif f["check"] in ("H1", "D1"):
            out.append(f"the {document}" if document else "a missing detail" if f["check"] == "H1" else "a document")
        else:
            out.append(NEEDS.get(f["issue"]) or NEEDS.get(f["check"], "a correction"))
    return list(dict.fromkeys(out))


def what_arka_did(run: dict) -> str:
    if run["rule"] == "question":
        return "Answered a question" if run["status"] == WAITING else "Sent to a person. Too many questions"
    if run["status"] == APPROVED:
        name = goes_by(run)
        return f"Approved. Registered as {name}" if name else "Approved"
    if run["status"] == WAITING:
        things = needed(run["findings"])
        return f"Asked for {' and '.join(things)}" if len(things) <= 2 else f"Asked for {len(things)} things"
    why = short_reason({"status": run["status"], "attempts": {}}, run) or (run["reasons"] or [""])[0]
    return f"{'Rejected' if run['status'] == REJECTED else 'Sent to a person'}. {why}"


def why_it_ran(replies: list[dict], began: str) -> str:
    """'Changed account_number, sent a message' -> 'Vendor changed account number, sent a message'"""
    said = next((r["text"] for r in reversed(replies) if r["created_at"] <= began), "")
    said = re.sub(r"\b(pan|gstin|ifsc)\b", lambda m: m[0].upper(), said.replace("_", " "))
    said = re.sub(r"\bsaid .+ is correct", "said what they sent is correct", said, flags=re.IGNORECASE)
    return f"Vendor {lower_first(said)}" if said else "Checked again"


def seconds(start: str, end: str) -> float:
    return (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds()


def steps(runs: list[dict], events: list[dict]) -> list[dict]:
    """Everything that happened to one vendor, newest first. A lookup that was tried again is one run, not two."""
    replies, out, began = [e for e in events if e["kind"] == "reply"], [], None
    for run in runs:
        if not run["finished_at"]:
            continue
        began = began or run["started_at"]
        if run["status"] == RETRYING:
            continue
        out.append({"run": run["id"], "why": why_it_ran(replies, began) if out else "New application",
                    "did": what_arka_did(run), "seconds": seconds(began, run["finished_at"]), "at": run["finished_at"]})
        began = None
    for e in events:
        if e["kind"] in ACTIONS:
            before = (e["data"].get("agent_result") or {}).get("status")
            out.append({"run": None, "who": e["actor"], "did": e["text"], "at": e["created_at"],
                        # Only a decision Arka made can be overruled. A case it passed on had none.
                        "overruled": e["kind"] == "reopen" and before in (APPROVED, REJECTED),
                        "over_a_check": e["kind"] == "approve" and bool(e["data"].get("failed_checks"))})
    return sorted(out, key=lambda s: s["at"], reverse=True)


def summary(vendors: list[dict]) -> dict:
    runs = [s for v in vendors for s in v["steps"] if s["run"]]
    having = lambda *statuses: sum(v["status"] in statuses for v in vendors)
    return {
        "vendors": len(vendors), "runs": len(runs), "typical": median(r["seconds"] for r in runs) if runs else 0,
        "alone": sum(v["decided_by"] == "agent" for v in vendors),
        "by_person": sum(v["decided_by"] not in (None, "agent") for v in vendors),
        "needs": having(UNDER_REVIEW), "waiting": having(WAITING), "busy": having("checking", RETRYING),
        "overruled": sum(bool(s.get("overruled")) for v in vendors for s in v["steps"]),
    }
