"""A fair rules-only system, to compare the agent with.

It gets the same form, format checks, registry and bank answers. It can't read documents,
explain a mismatch or understand a reply.
"""
from . import ids
from .checks import CLEARED, ERROR, VENDOR
from .decide import APPROVED, REJECTED, UNDER_REVIEW, WAITING
from .history import needed
from .lookups import LookupUnavailable
from .names import tidy
from .story import lead_problem, lower_first, short_reason, value

NOT_EXACT = "isn't an exact match"


def judge(form: dict, lookups, other_accounts: dict[str, str]) -> tuple[str, str]:
    """Returns (approved | rejected | stopped, why). `other_accounts` maps account key to PAN."""
    pan, gstin, ifsc = form.get("pan", ""), form.get("gstin", ""), form.get("ifsc", "")
    number = form.get("account_number", "")
    if not (pan and gstin and ifsc and number):
        return "stopped", "A field is missing"
    if not ids.valid_pan(pan) or not ids.valid_gstin(gstin) or not ids.valid_ifsc(ifsc):
        return "stopped", "An ID isn't in the right format"
    if gstin[2:12] != pan:
        return "stopped", "PAN and GSTIN don't belong together"
    try:
        registry = lookups.gst(gstin)
        bank = lookups.bank(ifsc, ids.clean_account(number))
    except LookupUnavailable:
        return "stopped", "A lookup failed"
    if not registry:
        return "stopped", "GSTIN not found"
    if registry["status"] != "active":
        return ("rejected" if registry["status"] == "cancelled" else "stopped"), f"GSTIN is {registry['status']}"
    if not bank or not bank.get("valid"):
        return "stopped", "Bank account not found"
    if other_accounts.get(ids.account_key(ifsc, number), pan) != pan:
        return "stopped", "Bank account already used"
    allowed = [registry["legal_name"]]
    if form.get("business_type") == "proprietorship":
        allowed.append(registry.get("trade_name") or "")
    if tidy(bank.get("name")) not in [tidy(a) for a in allowed if a]:
        return "stopped", f"“{bank.get('name') or 'No name'}” {NOT_EXACT}"
    return "approved", "Every rule passed"


def better(case: dict, runs: list[dict], rules: str, why: str) -> str:
    """What Arka got right here that rules alone got wrong, or nothing.

    Only clear wins count. A missing file, a repeated GSTIN or a failed lookup could be handled by rules too,
    and a win stops counting once a person has decided the other way.
    """
    last = runs[-1] if runs else None
    if not last:
        return ""
    if rules == "approved" and last["status"] == APPROVED and case["status"] == APPROVED:
        return _wrong_paper(runs)
    if rules == "approved" and last["status"] in (UNDER_REVIEW, WAITING, REJECTED) and case["status"] != APPROVED:
        return _missed(case | {"status": last["status"]}, last)
    if rules == "stopped" and why.endswith(NOT_EXACT) and last["status"] == APPROVED and case["status"] == APPROVED:
        return _same_holder(last)
    return ""


def _missed(case: dict, run: dict) -> str:
    f = lead_problem(case, run)
    if not f or f["status"] == ERROR or f.get("kind") == "insisted":
        return ""
    if f["check"] == "E3" and f.get("kind") == "conflict":
        registered = " and ".join(lower_first(a) for a in (value(f, "registry", "activities") or [])[:2])
        return f"Registered for {registered}, but offers {lower_first(value(f, 'form', 'item') or case['form'].get('supplies', ''))}"
    return short_reason(case, run) if f["check"] in ("D1", "D2", "D3", "D4", "E2", "E4", "H7") else ""


def _same_holder(run: dict) -> str:
    f = next((f for f in run["findings"] if f["check"] == "E1"), None)
    if not f:
        return ""
    owner = next((e["value"] for e in f["evidence"] if e["source"] != "bank"), "")
    return f"The account belongs to the owner, {owner}" if f["status"] == CLEARED else f["text"]


def _wrong_paper(runs: list[dict]) -> str:
    for run in runs:
        asked = [f for f in run["findings"] if f["check"] in ("D1", "D2") and f["status"] == VENDOR]
        if asked:
            first = "the wrong document" if any(f["check"] == "D1" for f in asked) else "a document nobody could read"
            return f"Sent {first} first. Arka asked for {' and '.join(needed(asked))}"
    return ""
