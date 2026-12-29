"""The words on the case page. Change headlines and labels here; nothing here affects a decision."""
from .checks import DOC_LABELS, ERROR, REJECT, REVIEW, VENDOR
from .names import tidy
from .tax_ids import known, the

# Which problem leads the page when there are several.
ORDER = ["D3", "D4", "E1", "H10", "E5", "H8", "E3", "E2", "E4", "H9", "H12", "H13", "H11", "B4", "B1", "B2", "B3", "C",
         "H1", "D1", "D2", "H2", "H3", "H4", "H5", "H6", "H7", "AI"]

# The queue shows one short line per vendor.
SHORT = {
    "D3": "Text telling us to approve", "D4": "Wants a different bank account", "H13": "Bank details missing or wrong", "H10": "Shares details with another vendor", "E2": "Certificate doesn't match",
    "E4": "Cheque shows another name", "H9": "Bank account problem", "H11": "Needs a person to decide",
    "B4": "Not enough proof of business", "B1": "Company registration problem", "B2": "Udyam problem",
    "B3": "Licence names another business", "C": "Your own requirement not met", "H1": "Something is missing",
    "D1": "Wrong document", "D2": "Document can't be read", "AI": "We couldn't finish checking",
}
SHORT_HOLDER = {"stranger": "Account in another name", "unsure": "Account name is incomplete",
                "joint": "Joint bank account", "related": "Director's or partner's own account"}

# "Everything else checks out": the questions we asked, and the checks behind each.
QUESTIONS = [
    ("business", "Real, active business", ("H3", "H4", "H5", "H8", "H12", "B1", "B2", "B3", "B4", "H11")),
    ("owner", "Registered to", ("E2", "E5")),
    ("documents", "Documents match the form", ("H1", "D1", "D2", "H2", "H6", "H7")),
    ("bank", "Bank account is theirs", ("H9", "E1", "E4", "H13", "D4")),
    ("activity", "Sells what we're buying", ("E3",)),
    ("known", "New to us", ("H10",)),
    ("orders", "No hidden instructions", ("D3",)),
    ("own", "Meets your own requirements", ("C",)),
]
# The document worth looking at for each problem.
DOCUMENT = {"E1": "bank_proof", "E4": "bank_proof", "H9": "bank_proof", "H10": "bank_proof",
            "H7.account": "bank_proof", "H7.pan": "pan_card", "H2": "pan_card"}


def nice(name: str) -> str:
    """'MR VIKAS VERMA' -> 'Vikas Verma'"""
    return " ".join(tidy(name)).title()


def lower_first(text: str) -> str:
    """'Shop signs' -> 'shop signs', but 'LED lights' stays."""
    return text if text[1:2].isupper() else text[:1].lower() + text[1:]


def own(name: str) -> str:
    return name + ("'" if name.endswith("s") else "'s")


def value(finding: dict | None, source: str, field: str) -> str:
    for e in (finding or {}).get("evidence", []):
        if e["field"] == field and (e["source"] == source or (source == "registry" and e["source"].endswith("registry"))):
            return e["value"]
    return ""


def problems_in(run: dict | None) -> list[dict]:
    rank = {REJECT: 0, REVIEW: 1, VENDOR: 2, ERROR: 3}
    found = [f for f in (run or {}).get("findings", []) if f["status"] in rank]
    return sorted(found, key=lambda f: (rank[f["status"]], ORDER.index(f["check"]) if f["check"] in ORDER else 99))


def lead_problem(case: dict, run: dict | None) -> dict | None:
    found = problems_in(run)
    if case["status"] == "waiting":  # lead with what the vendor has to fix
        found = [f for f in found if f["status"] == VENDOR] or found
    # A case that ran out of tries is about that issue, not a smaller one.
    tired = [f for f in found if case["attempts"].get(f["issue"]) and case["status"] == "review"]
    if found and found[0]["status"] in (REJECT, REVIEW):
        return found[0]
    return (tired or found or [None])[0]


def goes_by(run: dict | None) -> str:
    """The registered name, when it isn't the one they typed."""
    f = next((f for f in (run or {}).get("findings", []) if f["check"] == "E5" and f.get("kind") in ("brand", "famous", "claims")), None)
    return value(f, "registry", "registered name")


def short_reason(case: dict, run: dict | None, silent: bool = False) -> str:
    if silent:
        return "No reply for a week"
    if case["status"] in ("checking", "retrying"):
        return "Being checked now"
    f = lead_problem(case, run)
    if f and case["status"] == "approved" and case.get("decided_by") not in (None, "agent"):  # a person accepted it
        return "Accepted: " + lower_first(short_reason(case | {"decided_by": None}, run))
    if not f:
        name = goes_by(run)
        return (f"Registered as {name}" if name else "Every check passed") if case["status"] == "approved" else ""
    if f.get("kind") == "insisted":
        return "Says their details are correct" if f["check"] not in ("D1", "D2", "C") else "Says the document is correct"
    if f["check"] == "E5":
        return {"famous": "Uses a well-known name", "type": "Business type doesn't match"}.get(f["kind"], "Business name doesn't match")
    if f["check"] == "H10" and f.get("kind") == "rejected":
        return "Rejected before"
    if f["check"] == "H12":
        return "No tax number" if f.get("kind") == "missing" else "Tax number doesn't fit the country"
    if f["check"] == "H11" and f.get("kind"):
        return {"foreign": "Outside India", "type": "Unusual type of business"}.get(f["kind"], "Can't give the required proof")
    if f["check"] == "E1":
        return SHORT_HOLDER.get(f.get("kind"), "Bank account problem")
    if f["check"] == "H8":
        return f"GSTIN is {f['kind']}" if f.get("kind") else "GSTIN not found"
    if f["check"] == "E3":
        return "Business doesn't match" if f.get("kind") == "conflict" else "Unclear what they supply"
    return SHORT.get(f["check"], "Details don't match")


def tell(case: dict, run: dict | None, other_names: dict[int, str]) -> dict:
    """headline, note and the main feature of the page."""
    form = case["form"]
    who = form.get("business_name") or "This vendor"
    by_check = {}
    for f in (run or {}).get("findings", []):
        by_check.setdefault(f["check"], f)
    f = lead_problem(case, run)

    if case["status"] in ("checking", "retrying") and not run:
        return {"headline": f"We're checking {who} now", "note": "", "feature": None}
    if not f:
        return _all_good(case, who, by_check)

    make = {"D4": _other_account, "E1": _holder, "E3": _activity, "H8": _registry, "H10": _duplicate, "E5": _declared, "E2": _official, "E4": _cheque} | ({"H12": _tax_number} if f.get("kind") == "wrong" else {}) | (
        {"H11": _abroad} if f.get("kind") == "foreign" and by_check.get("H12", {}).get("status") in ("pass", "info") else {})
    told = make[f["check"]](f, who, form, by_check, other_names) if f["check"] in make and f.get("kind") != "insisted" else _plain(f, who, run, case)
    if case["status"] == "rejected" and case["decided_by"] == "agent":
        told["note"] = "Rejected by Arka. You can reopen the case if this looks wrong."
    return told


def _names(rows):
    return {"kind": "names", "rows": [{"label": a, "name": b, "ok": ok} for a, b, ok in rows]}


def _facts(rows):
    return {"kind": "facts", "rows": [{"label": a, "value": b, "ok": ok} for a, b, ok in rows]}


def _registered(by_check) -> str:
    return value(by_check.get("E2"), "registry", "legal name")


def _all_good(case, who, by_check):
    holder = value(by_check.get("H9"), "bank", "name")
    registered = _registered(by_check)
    sole = case["form"].get("business_type") == "proprietorship"
    rows = []
    if registered:
        rows.append(("Registered owner" if sole else "Registered name", registered, True))
    if holder:
        rows.append(("Bank account holder", nice(holder), True))
    done = case["status"] == "approved"
    other = value(by_check.get("E5"), "registry", "registered name") if by_check.get("E5", {}).get("kind") == "brand" else ""
    notes = [f"Applied as {who}." if other else "",
             by_check["E1"]["text"] if by_check.get("E1", {}).get("status") == "cleared" else ""]
    who = other or who
    return {"headline": f"{who} is clear to proceed" if done else f"{who} passed every check",
            "note": " ".join(n for n in notes if n),
            "feature": _names(rows) if rows else None}


def _other_account(f, who, form, by_check, _others):
    theirs = value(f, "message", "account number")
    return {"headline": f"{who} asked to be paid into a different account",
            "note": "The account on file hasn't changed. Confirm this with them another way, such as a call to a number you already have.",
            "feature": _facts([("Account on file", value(f, "form", "account number"), None),
                               ("Account in their message", theirs, False)][:2 if theirs else 1])}


def _holder(f, who, form, by_check, _others):
    holder, kind = nice(value(f, "bank", "account holder")), f.get("kind")
    registered = _registered(by_check) or who
    sole = form.get("business_type") == "proprietorship"
    label = "Registered owner" if sole else "Registered name"
    rows = [(label, registered, True), ("Bank account holder", holder, False)]
    headline = (f"The bank account is {own(holder)}, but {registered} owns the business" if sole
                else f"The bank account is {own(holder)}, not {own(who)}")
    note = f"No registration document names {holder}."
    if kind == "unsure":
        headline, note = f"“{holder}” could be {registered}, or someone else", "The bank's name isn't complete enough to be sure."
    elif kind == "joint":
        headline, note = f"{own(who)} bank account looks shared", "More than one person's name is on the account."
    elif kind == "related":
        note = f"{holder} is named as a partner or director. Some companies allow this and others don't."
    # What an approver can ask for: names from the registry only, never the name typed in the form.
    trade = value(by_check.get("E2"), "registry", "trade name")
    allowed = [n for n in dict.fromkeys([trade if sole and trade != "none" else "", registered]) if n]
    return {"headline": headline, "note": note, "feature": _names(rows), "account_names": allowed}


def _activity(f, who, form, by_check, _others):
    offer = value(f, "form", "item") or form.get("supplies", "")
    if f.get("kind") == "unchecked":
        return {"headline": f"We couldn't compare everything {who} supplies", "note": "Please check the rest yourself.",
                "feature": _facts([("Registered for", ", ".join(value(f, "registry", "activities") or []), None), ("Not compared", offer, False)])}
    registered = ", ".join(value(f, "registry", "activities") or [])
    clash = f.get("kind") != "unclear"
    return {"headline": f"{who} offers {lower_first(offer)}, but isn't registered for it" if clash
            else f"It isn't clear what {who} would supply",
            "note": f["text"].split("registration. ")[-1] if clash else "",
            "feature": _facts([("Registered for", registered, True), ("Offering to us", offer, False)])}


def _registry(f, who, form, by_check, _others):
    state = f.get("kind")
    return {"headline": f"{own(who)} GSTIN is {state}" if state else f"The GST registry doesn't know {own(who)} GSTIN",
            "note": "" if state else f["text"],
            "feature": _facts([("GSTIN they gave", form.get("gstin", ""), None),
                               ("GST registry says", (state or "not found").capitalize(), False)])}


def _tax_number(f, who, form, by_check, _others):
    place = the(known(form.get("country")) or form.get("country", ""))
    return {"headline": f"{own(who)} tax number doesn't fit {place}", "note": f["text"] + ".",
            "feature": _facts([("Country they gave", form.get("country", ""), None), ("Tax number they gave", form.get("tax_id", ""), False)])}


def _abroad(f, who, form, by_check, _others):
    """Being abroad isn't a fault, but it means almost nothing could be confirmed."""
    place = the(known(form.get("country")) or form.get("country", ""))
    shape = "has the right format, but" if by_check["H12"]["status"] == "pass" else "can't be checked for its format, and"
    return {"headline": f"{who} is based in {place}", "partial": True,
            "note": f"The tax number {shape} we can't look up businesses or bank accounts there. Please check this vendor yourself.",
            "feature": _facts([(label, form[key], None) for label, key in (
                ("Tax number they gave", "tax_id"), ("Bank account they gave", "account_abroad"), ("SWIFT code", "swift")) if form.get(key)])}


def _declared(f, who, form, by_check, _others):
    """They go by a name that isn't theirs, or chose a type the registry contradicts."""
    registered = value(f, "registry", "registered name")
    if f["kind"] == "type":
        return {"headline": f"{own(who)} business type doesn't fit its registration", "note": "",
                "feature": _facts([("Registered as", registered, True), ("Type they chose", form.get("business_type", "").replace("_", " "), False)])}
    famous = f["kind"] == "famous"
    return {"headline": f"The papers belong to {registered}, not {who}",
            "note": f"{who} is a well-known company. This may be someone using its name." if famous else "",
            "feature": _facts([("Registered as", registered, True), ("Applied as", who, False)])}


def _duplicate(f, who, form, by_check, others):
    link = value(f, "case", "id") or next(iter(others), None)
    other = others.get(link, "another vendor")
    if f.get("kind") == "rejected":
        return {"headline": f"{who} was rejected before", "note": f"{value(f, 'case', 'decided by')} rejected them, so Arka won't approve them by itself.",
                "link": link, "feature": _facts([("Reason given then", value(f, "case", "reason"), False)])}
    same_id = "already uses" in f["text"]
    return {"headline": f"Someone already applied with {own(who)} GSTIN" if same_id
            else f"{who} uses the same bank account as {other}",
            "link": link, "note": "It could be a repeat application, or someone imitating the vendor." if same_id
            else "The other application's PAN isn't confirmed yet, so it could be the same business." if f.get("kind") == "unconfirmed"
            else "The two have different PANs, so they're registered as different businesses.",
            "feature": _facts([("Already with us", other, True), ("Now applying", who, False)])}


def _official(f, who, form, by_check, _others):
    pairs = [("trade name", "Trade name"), ("legal name", "Legal name")]
    for field, label in pairs:
        registry, paper = value(f, "registry", field), value(f, "gst_certificate", field)
        if registry and paper and tidy(registry) != tidy(paper):
            return {"headline": f"{own(who)} certificate and the GST registry show different names",
                    "note": "The registry is the official record. A PDF can be edited.",
                    "feature": _names([(f"{label} in the registry", registry, True),
                                       (f"{label} on their certificate", paper, False)])}
    return {"headline": f"{own(who)} PAN card belongs to a different name", "note": f["text"],
            "feature": _names([("Name in the registry", value(f, "registry", "legal name"), True),
                               ("Name on the PAN card", value(f, "pan_card", "name").title(), False)])}


def _cheque(f, who, form, by_check, _others):
    return {"headline": f"{own(who)} cheque shows a different name from the bank's", "note": "The cheque may have been altered.",
            "feature": _names([("Bank account holder", nice(value(f, "bank", "account holder")), True),
                               ("Printed on the cheque", nice(value(f, "cheque", "name")), False)])}


def _plain(f, who, run, case):
    asks = [p for p in problems_in(run) if p["status"] == VENDOR]
    headline = {
        "D3": f"Something {who} sent tells us to approve them", "H11": f"{who} needs a person to decide",
        "B4": f"There isn't enough proof that {who} is registered", "AI": f"We couldn't finish checking {who}",
        "H9": f"The bank gave no name for {own(who)} account" if f["status"] == REVIEW else f"The bank can't find {own(who)} account",
    }.get(f["check"])
    if f["check"] == "H11" and f.get("kind"):
        must, kind = case["setup"]["business_proof"]["must"], case["form"].get("business_type_other")
        headline = {
            "foreign": f"{who} is based in {the(known(case['form'].get('country')) or case['form'].get('country', ''))}",
            "type": f"{who} is a {lower_first(kind)}" if kind else f"{who} isn't a standard type of business",
            "proof": f"{who} doesn't have a GSTIN" if must == ["gstin"] else f"{who} can't give the proof of business you require",
        }[f["kind"]]
    if f.get("kind") == "insisted":
        custom = {f"custom:{c['id']}": c["label"] for c in case["setup"]["custom"]}
        label = DOC_LABELS.get(f["item"]) or custom.get(f["item"]) or custom.get(f"custom:{f['item']}")
        headline = f"{who} says their {label} is correct" if label else f"{who} says their details are correct"
    if not headline:
        headline = f"{who} has {len(asks)} things to fix" if len(asks) > 1 else f"{who} has one thing to fix" if asks else f["text"]
    if f["status"] == ERROR:
        headline = f"We couldn't finish checking {who}"
    items = [p["text"] for p in problems_in(run)]
    return {"headline": headline, "note": "", "feature": {"kind": "list", "items": items}}


# A first draft for "Ask", for the approver to change. The vendor reads it, so it never mentions a suspicion.
ASK = {
    "D3": "Please send your documents again, exactly as they were issued to you.",
    "D4": "To change your bank account, please send the new account number and IFSC, with a cancelled cheque or bank letter for it.",
    "E1": "Please send a cancelled cheque or bank letter for an account in your business's name.",
    "E2": "Please download your GST certificate again from the GST portal and send it to us, with a clear copy of your PAN card.",
    "E3": "Please send something that shows you supply {supplies}, such as your updated registration.",
    "E4": "Please send a new cancelled cheque or a bank letter for this account.",
    "E5": "Please tell us the registered name of your business, and how it is connected to {name}.",
    "H8": "The GST registry shows your GSTIN as {state}. Please send us proof once it is active again.",
    "H9": "Please send a bank letter that shows the name on this account.",
    "H10": "Please send a bank letter that confirms this account is in your business's name.",
    "H10.id": "Has your business already applied to us? If so, please tell us who sent that application.",
    "H11": "Please send a document that shows your business is registered.",
    "H12": "Please check your tax number and send a document that shows it.",
    "B1": "Please send a recent document that shows your company's registration is active.",
    "B2": "Please send your current Udyam certificate.",
    "B3": "Please send a shop licence in your business's name.",
    "B4": "Please send one more document that shows your business is registered.",
}


def suggested_ask(case: dict, run: dict | None) -> str:
    f = lead_problem(case, run)
    if not f or f["status"] == ERROR:
        return ""
    if f["check"] == "D3":  # whatever was still missing before they tried it is still missing
        open_asks = [p["ask"] for p in problems_in(run) if p["status"] == VENDOR and p.get("ask")]
        return "\n".join(([] if in_words_only(f) else [ASK["D3"]]) + open_asks)
    if f.get("ask") and f["status"] != REJECT:  # that one says no, so it can't open a question
        return f["ask"]
    if f["check"] == "H10" and f.get("kind") == "rejected":
        return "Please tell us what has changed since your last application."
    check = "H10.id" if f["check"] == "H10" and "already uses" in f["text"] else f["check"]
    return ASK.get(check, "").format(supplies=lower_first(value(f, "form", "item") or case["form"].get("supplies") or "this"), state=f.get("kind") or "not active",
                                      name=case["form"].get("business_name") or "the name you gave")


def in_words_only(f: dict) -> bool:
    """The orders were in a message or the form, so there is nothing wrong with their documents."""
    return not any(w in f["text"] for w in ("a document", "the file"))


def about_papers(lead: dict | None, run: dict | None) -> dict | None:
    """The problem whose document is worth showing."""
    if lead and (lead["check"] == "D4" or lead["check"] == "D3" and in_words_only(lead)):
        return next((p for p in problems_in(run) if p["check"] not in ("D3", "D4")), {"check": "E1", "issue": "E1", "item": ""})
    return lead


# Why we said no, for the approver to change. Like ASK, it never mentions a suspicion.
REJECT_WHY = {
    "E1": "We can only pay an account in the name of your business.",
    "E3": "What you offer isn't covered by your business registration.",
    "E4": "We couldn't confirm your bank account.", "H9": "We couldn't confirm your bank account.",
    "E2": "The names on your documents and your registration don't match.",
    "E5": "Your business name doesn't match your registration.",
    "H8": "The GST registry shows your GSTIN as {state}.",
    "B1": "We couldn't confirm your company registration.", "B2": "We couldn't confirm your Udyam registration.",
    "B3": "We couldn't confirm that your business is registered.", "B4": "We couldn't confirm that your business is registered.",
    "D1": "We didn't get all the documents we asked for.", "D2": "We couldn't read all your documents.",
    "H1": "Your application isn't complete.",
}


def suggested_reject(case: dict, run: dict | None) -> str:
    f = lead_problem(case, run) or {}
    if f.get("check") in ("D3", "D4"):
        f = next((p for p in problems_in(run) if p["check"] in REJECT_WHY), {})
    why = REJECT_WHY.get(f.get("check"), "")
    if f.get("check") == "E1" and case["form"].get("business_type") == "proprietorship":
        why = "We can only pay an account in your name or your business's name."
    if not why:
        return "We can't approve your application. For more, please ask the person who invited you."
    return f"We can't approve your application. {why.format(state=f.get('kind') or 'not active')} You can apply again once this is sorted out."


def shared_details(related: list[dict]) -> dict | None:
    """Who else has these details today. Worked out when the page opens, because the other vendor may have applied later."""
    others = [r for r in related if not r["own"]]
    for r in others:  # a different business with something that should be this vendor's alone
        if r["same_id"] and r["status"] not in ("rejected", "closed"):
            return {"label": "Shares details", "state": "clash", "link": r["id"], "detail": f"{r['name']} applied with the same registration number"}
        if r["same_account"] and not r["same_pan"]:
            return {"label": "Shares details", "state": "clash", "link": r["id"], "detail": f"{r['name']} gave the same bank account"}
    for r in others:
        if r["same_pan"] and not r["same_id"]:
            where = f" in {r['state']}" if r["state"] else ""
            return {"label": "Same company", "state": "match", "link": r["id"],
                    "detail": f"Also registered{where}, with the same PAN{' and bank account' if r['same_account'] else ''}"}
    earlier = [r for r in related if r["status"] in ("rejected", "closed")]
    if earlier:
        return {"label": "Applied before", "state": "match", "link": earlier[-1]["id"],
                "detail": f"Their earlier application was {earlier[-1]['status']}"}
    return None


def answers(run: dict | None, lead: dict | None, names_shown: bool = False, listed: bool = False,
            related: list[dict] = ()) -> list[dict]:
    """The other questions, each with one plain answer. `listed`: the page already lists every problem."""
    out = []
    for key, label, checks in QUESTIONS:
        found = [f for f in (run or {}).get("findings", []) if f["check"] in checks and f["status"] != "not_applicable"]
        if not lead and names_shown and key in ("owner", "bank"):
            continue  # the two names at the top already say this
        if lead and lead["check"] in checks and lead["check"] != "D3" and not listed:
            # The page leads with one problem. Another behind the same question must not disappear.
            out += [{"label": SHORT[f["check"]], "state": "clash", "detail": f["text"]} for f in found
                    if f["check"] != lead["check"] and f["status"] in (REJECT, REVIEW) and f["check"] in SHORT]
        if not found or (lead and lead["check"] in checks):
            continue
        bad = [f for f in found if f["status"] in (REJECT, REVIEW, VENDOR, ERROR)]
        if bad and listed:
            continue
        waiting = [f for f in found if f["status"] == "not_run"]
        if key == "known" and not waiting and (shared := shared_details(related)):
            out.append(shared)
            continue
        unsure = next((f for f in found if f["check"] == "H13" and f["status"] == "info"), None)
        if unsure and not bad:  # it looks right, which isn't the same as confirmed
            out.append({"label": "Bank account", "state": "waiting", "detail": unsure["text"]})
            continue
        state = "clash" if bad else "waiting" if waiting else "match"
        out.append({"label": label, "state": state, "detail": bad[0]["text"] if bad else
                    "Not checked yet" if waiting else _good_detail(key, found)})
    return out


def _good_detail(key: str, found: list[dict]) -> str:
    if key == "business":
        if any(f["check"] == "H8" for f in found):
            return "GSTIN is active"
        return "Confirmed by a registry"
    if key == "owner":
        return value(found[0], "registry", "legal name")
    if key == "documents":
        return "PAN, GSTIN and account number" if any(f["issue"] == "H7.gstin" for f in found) else "PAN and account number"
    if key == "bank":
        return f"Held by {nice(value(next(f for f in found if f['check'] == 'H9'), 'bank', 'name'))}"
    if key == "activity":
        text = found[0]["text"]
        return "Registered for " + text.split('"')[1].lower() if '"' in text else text
    if key == "known":
        return "No other vendor shares their details"
    if key == "own":
        return ", ".join(f["text"].split(" meets")[0] for f in found)
    return "Nothing found in their files or messages"


def document_for(lead: dict | None, uploads: list[dict]) -> int | None:
    uploads = [u for u in uploads if u["slot"] != "supporting"]
    if lead and lead["check"] in ("D1", "D2", "C"):  # show the very file the problem is about
        for upload in reversed(uploads):
            if upload["slot"] in (lead["item"], f"custom:{lead['item']}"):
                return upload["id"]
    wanted = DOCUMENT.get(lead["issue"], DOCUMENT.get(lead["check"], "gst_certificate")) if lead else "bank_proof"
    kinds = ("cheque", "bank_letter") if wanted == "bank_proof" else (wanted,)
    for upload in reversed(uploads):
        if any(d["type"] in kinds for d in upload["docs"] or []):
            return upload["id"]
    return uploads[-1]["id"] if uploads else None
