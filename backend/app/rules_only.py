"""A fair rules-only system, to compare the agent with.

It gets the same form, format checks, registry and bank answers. It can't read documents,
explain a mismatch or understand a reply.
"""
from . import ids
from .lookups import LookupUnavailable
from .names import tidy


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
        return "stopped", f"“{bank.get('name') or 'No name'}” isn't an exact match"
    return "approved", "Every rule passed"
