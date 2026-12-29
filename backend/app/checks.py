"""Every check from decision-rules.md. Checks report findings; decide.py picks the result.

A check runs only when what it needs is present, readable and consistent.
Otherwise it reports NOT_RUN, which is neither a pass nor a review flag.
"""
import re
from dataclasses import asdict, dataclass, field
from typing import Callable

from . import ids, names, tax_ids
from .ai import AIUnavailable, Doc
from .form_setup import PROOF_LABELS, FormSetup
from .lookups import LookupUnavailable

PASS, CLEARED, NOT_APPLICABLE, INFO = "pass", "cleared", "not_applicable", "info"
VENDOR, REVIEW, REJECT = "vendor", "review", "reject"
NOT_RUN, ERROR = "not_run", "error"
FINE = (PASS, CLEARED, NOT_APPLICABLE, INFO)  # nothing left to do

# Here our reading or a lookup could be wrong, so the vendor may say "this is correct" and a person looks.
CAN_INSIST = ("D1", "D2", "H12", "H7", "H8", "H9", "B1", "B2", "C", "E5")

BUSINESS_TYPES = ("proprietorship", "partnership", "llp", "private_company", "public_company", "other")

DOC_LABELS = {
    "gst_certificate": "GST certificate",
    "pan_card": "PAN card",
    "bank_proof": "cancelled cheque or bank letter",
    "shop_licence": "shop licence",
}
KEY_FIELDS = {
    "gst_certificate": ("gstin", "legal_name"),
    "pan_card": ("pan", "name"),
    "bank_proof": ("account_number", "ifsc"),
    "shop_licence": ("licence_number", "name"),
}
FIELD_LABELS = {
    "gstin": "GSTIN", "legal_name": "legal name", "pan": "PAN", "name": "name",
    "account_number": "account number", "ifsc": "IFSC", "licence_number": "licence number",
}
FORM_LABELS = {
    "business_name": "your business name", "business_type": "business type",
    "supplies": "what you supply", "email": "contact email", "country": "country",
    "state": "state", "pan": "PAN",
    "account_number": "bank account number", "ifsc": "IFSC",
}


@dataclass
class Finding:
    check: str  # "H4", "E1" ...
    status: str
    text: str  # for the approver
    item: str = ""  # which document or field, when a check covers several
    ask: str = ""  # what we tell the vendor; never mentions a suspicion
    evidence: list = field(default_factory=list)  # [{"source", "field", "value"}]
    kind: str = ""  # which variety of this problem, for wording the page

    @property
    def issue(self) -> str:
        """Attempts are counted per issue."""
        return f"{self.check}.{self.item}" if self.item else self.check

    def to_dict(self) -> dict:
        return asdict(self) | {"issue": self.issue}


def evidence(source: str, field_name: str, value) -> dict:
    return {"source": source, "field": field_name, "value": value}


def a(label: str) -> str:
    return f"{'an' if label[:1].upper() in 'AEIO' else 'a'} {label}"


def sentence(parts: list[str], between: str = "; ") -> str:
    text = between.join(dict.fromkeys(parts))
    return text[:1].upper() + text[1:]


@dataclass
class Keys:
    """Confirmed identifiers, used to spot duplicates across cases."""
    pan: str = ""
    account: str = ""
    ids: list[str] = field(default_factory=list)


# How a business works, as GST registrations list it, not what it deals in. "Wholesale" would excuse anything.
BROAD = {"bonded warehouse", "export", "factory / manufacturing", "import", "supplier of services", "leasing business",
         "office / sale office", "recipient of goods or services", "retail business", "warehouse / depot",
         "wholesale business", "works contract", "others"}


def telling(activities: list[str]) -> list[str]:
    """The activities that say what they deal in, or all of them if none does."""
    return [a for a in activities if a.strip().lower() not in BROAD] or list(activities)


# While one of these is open, the vendor has already been asked for bank details.
ABOUT_ACCOUNT = ("H1.account_number", "H1.ifsc", "H1.bank_proof", "D1.bank_proof", "D2.bank_proof", "H7.account")


class CaseChecks:
    def __init__(self, *, setup: FormSetup, form: dict, slots: set[str], docs: list[Doc],
                 lookups, ai, unread: bool = False, instructions_in: list[str] | None = None,
                 insisted: list[str] | None = None, filled: dict | None = None, other_account: str = "",
                 on_finding: Callable[[Finding], None] | None = None):
        self.setup, self.form, self.slots = setup, form, slots
        self.filled = filled or {}  # a value we copied from a document proves nothing when compared with it
        self.docs, self.lookups, self.ai = docs, lookups, ai
        self.unread = unread  # some upload couldn't be read because the AI was down
        self.instructions_in = instructions_in or []
        self.other_account = other_account  # what they wrote, when it asks for an account that isn't on the form
        self.insisted = {i for i in insisted or [] if i.split(".")[0] in CAN_INSIST}
        self.on_finding = on_finding or (lambda f: None)
        self.findings: list[Finding] = []
        self.keys = Keys()

        # Filled in only from registry answers, never from uploaded documents.
        self.business_names: list[str] = []
        self.owner: str | None = None
        self.registry_names: list[tuple[str, str]] = []  # (source, legal or owner name)
        self.activities: list[str] = []
        self.related: list[str] = []
        self.confirmed: set[str] = set()  # proofs the registry says are active
        self.failed_lookup = False

        self.sole_owner = form.get("business_type") == "proprietorship"
        self.foreign = bool(form.get("country")) and form["country"].strip().lower() != "india"
        must = setup.business_proof.must
        # The vendor says they can't give what we require. A person decides; we don't keep asking.
        self.excuse = form.get("no_proof_reason") or ""

        self.uses_gst = (bool(form.get("gstin")) or "gst_certificate" in slots
                         or ("gstin" in must and not self.excuse))
        self.uses_licence = ("shop_licence" in slots or bool(self._docs("shop_licence"))
                             or ("shop_licence" in must and not self.excuse))

    # ---------- helpers ----------

    def add(self, check, status, text, **more):
        finding = Finding(check, status, text, **more)
        if status == VENDOR and finding.issue in self.insisted:
            finding.status, finding.kind, finding.ask = REVIEW, "insisted", ""
            finding.text = f"{text.rstrip('.')}. The vendor says it's correct"
        self.findings.append(finding)
        self.on_finding(finding)

    def passed(self, *issues: str) -> bool:
        """True only if each check ran and passed."""
        for issue in issues:
            hits = [f for f in self.findings if issue in (f.issue, f.check)]
            if not hits or any(f.status not in (PASS, CLEARED) for f in hits):
                return False
        return True

    def _docs(self, kind: str) -> list[Doc]:
        kinds = ("cheque", "bank_letter") if kind == "bank_proof" else (kind,)
        return [d for d in self.docs if d.type in kinds]

    def readable(self, kind: str) -> list[Doc]:
        """The documents of this kind, or nothing if any is missing a key field."""
        found = self._docs(kind)
        if found and all(all(d.fields.get(k) for k in KEY_FIELDS[kind]) for d in found):
            return found
        return []

    # ---------- the run ----------

    def run(self) -> list[Finding]:
        self.instructions()  # D3
        self.supported_vendor()  # H11
        if self.foreign:
            self.foreign_tax_number()  # H12
            self.foreign_bank()  # H13
            self.asked_for_another_account()  # D4
            self.add("CHECKS", NOT_RUN, "Indian ID and bank checks don't apply to a foreign vendor")
            return self.findings
        self.present()  # H1, D1, D2
        self.id_formats()  # H2 to H6
        self.form_matches_documents()  # H7
        self.registries()  # H8, B1, B2
        self.shop_licence()  # B3
        self.official_names()  # E2
        self.declared_name()  # E5
        self.enough_proof()  # B4
        self.bank_account()  # H9, E1, E4
        self.activity()  # E3
        self.client_requirements()  # C
        self.asked_for_another_account()  # D4
        return self.findings

    def asked_for_another_account(self):
        """D4: changing the bank account by message is a common fraud, so it never slips past an approval."""
        if not self.other_account:
            return
        ours, theirs = self.form.get("account_number") or self.form.get("account_abroad") or "", \
            ids.other_account_in(self.other_account, self.form.get("account_number") or "")
        found = [evidence("form", "account number", ours), evidence("message", "account number", theirs)]
        if any(f.status == VENDOR and (f.check in ("H6", "H9", "H13", "E1") or f.issue in ABOUT_ACCOUNT) for f in self.findings):
            self.add("D4", INFO, "A message mentions another bank account. We have asked for its details", evidence=found)
        else:
            self.add("D4", REVIEW, "A message asks to be paid into a different bank account", evidence=found)

    def instructions(self):
        places = list(self.instructions_in)
        places += [f"a document ({DOC_LABELS.get(d.type, 'supporting')})" for d in self.docs if d.instructions]
        if places:
            self.add("D3", REVIEW, "Text that tries to give the system orders was found in: "
                     + ", ".join(dict.fromkeys(places)))
        elif self.unread:
            self.add("D3", NOT_RUN, "Some text hasn't been read yet")
        else:
            self.add("D3", PASS, "No hidden instructions found")

    def supported_vendor(self):
        reasons = []
        if self.foreign:
            reasons.append(f"the vendor is in {tax_ids.the(tax_ids.known(self.form['country']) or self.form['country'])}")
        if self.form.get("business_type") == "other":
            kind = self.form.get("business_type_other")
            reasons.append(f"the business type is \"{kind}\"" if kind else "the business type isn't a standard one")
        if self.excuse and self._proof_missing():
            missing = [PROOF_LABELS[p] for p in self.setup.business_proof.must if p not in self._offered()]
            reasons.append(f"the vendor can't give {' or '.join(missing) or 'any accepted proof of business'} ({self.excuse})")
        if reasons:
            self.add("H11", REVIEW, sentence(reasons), kind="foreign" if self.foreign else
                     "type" if self.form.get("business_type") == "other" else "proof")
        else:
            self.add("H11", PASS, "An Indian business of a type we can check")

    def foreign_tax_number(self):
        """H12: does the tax number belong to the country they claim? We can't look it up."""
        country, value = self.form["country"].strip(), ids.clean(self.form.get("tax_id"))
        name = tax_ids.known(country)
        place = tax_ids.the(name or country)
        if not value:
            self.add("H12", VENDOR, "No tax number was given", kind="missing",
                     ask=f"Please add your tax number from {place}.")
            return
        found = [evidence("form", "country", country), evidence("form", "tax number", value)]
        verdict, whose = tax_ids.judge(country, value), tax_ids.looks_like(value)
        if verdict == tax_ids.WRONG:
            if whose:
                ask = f"The tax number you gave looks like {whose}, but you said your business is in {place}. Please check both."
            else:
                label, shape, _ = tax_ids.COUNTRIES[name]
                ask = f"The tax number you gave doesn't fit {place}. There, it's a {label}: {shape}. Please check it."
            self.add("H12", VENDOR, f"{value} {f'looks like {whose}' if whose else 'is the wrong format'}, "
                     f"but the vendor says they're in {place}", ask=ask, evidence=found, kind="wrong")
        elif verdict == tax_ids.FITS:
            self.keys.ids.append(f"{name} {value}")
            self.add("H12", PASS, f"The tax number has the right format for {place}. It can't be looked up here.", evidence=found)
        else:
            self.keys.ids.append(f"{country.title()} {value}")
            self.add("H12", INFO, f"We don't know the tax number format for {place}", evidence=found)

    def foreign_bank(self):
        """H13: we can only check how it looks. The approver has to confirm it with the vendor's bank."""
        account, swift = ids.clean(self.form.get("account_abroad")), ids.clean(self.form.get("swift"))
        missing = [n for n, v in (("bank account number or IBAN", account), ("SWIFT code", swift)) if not v]
        if missing:
            self.add("H13", VENDOR, f"Missing: {' and '.join(missing)}", ask=f"Please add your {' and '.join(missing)}.")
            return
        found = [evidence("form", "account", account), evidence("form", "SWIFT", swift)]
        self.keys.account = f"{swift[:4]}:{ids.clean_account(account)}"
        if not re.fullmatch(r"[A-Z]{6}[A-Z0-9]{2}([A-Z0-9]{3})?", swift):
            self.add("H13", VENDOR, "The SWIFT code has the wrong format", evidence=found,
                     ask="The SWIFT code isn't in the right format. It has 8 or 11 characters. Please check it.")
        elif re.match(r"[A-Z]{2}\d{2}", account) and not ids.valid_iban(account):
            self.add("H13", VENDOR, "The IBAN has a typing mistake", evidence=found,
                     ask="The IBAN isn't valid. Please check it for a typing mistake.")
        else:
            self.add("H13", INFO, "The bank details look right, but can't be looked up here", evidence=found)

    # ---------- what was sent ----------

    def present(self):
        missing = [k for k in FORM_LABELS if not str(self.form.get(k) or "").strip()]
        if self.uses_gst and not self.form.get("gstin"):
            missing.append("gstin")
        for name in missing:
            label = FORM_LABELS.get(name, name.upper())
            self.add("H1", VENDOR, f"The form is missing: {label}", item=name, ask=f"Please fill in {label}.")
        if self.form.get("business_type") and self.form["business_type"] not in BUSINESS_TYPES:
            self.add("H1", VENDOR, "Unknown business type", item="business_type",
                     ask="Please choose your business type from the list.")

        needed = ["pan_card", "bank_proof"]
        if self.uses_gst:
            needed.append("gst_certificate")
        if self.uses_licence:
            needed.append("shop_licence")
        for kind in needed:
            self._document(kind, DOC_LABELS[kind])
        for item in self.setup.custom:
            kind = f"custom:{item.id}"
            if item.required or kind in self.slots:
                self._document(kind, item.label)
        self._enough_proof_offered()

        if not any(f.check == "H1" for f in self.findings):
            self.add("H1", PASS, "The form is complete")

    def _document(self, kind: str, label: str):
        found = self._docs(kind)
        if found:
            self.add("D1", PASS, f"Got the {label}", item=kind)
            unclear = sorted({k for d in found for k in KEY_FIELDS.get(kind, ()) if not d.fields.get(k)})
            if unclear:
                what = " and ".join(FIELD_LABELS[k] for k in unclear)
                self.add("D2", VENDOR, f"Couldn't read the {what} on the {label}", item=kind,
                         ask=f"We couldn't read the {what} on your {label}. Please send a clearer copy.")
            else:
                self.add("D2", PASS, f"The {label} is readable", item=kind)
        elif kind not in self.slots and "combined" not in self.slots:
            self.add("H1", VENDOR, f"Not uploaded: {label}", item=kind, ask=f"Please upload your {label}.")
        elif self.unread:
            self.add("D1", NOT_RUN, f"The upload for {label} hasn't been read yet", item=kind)
        else:
            self.add("D1", VENDOR, f"The upload doesn't contain {a(label)}", item=kind,
                     ask=f"The file you sent doesn't look like {a(label)}. Please upload your {label}.")

    def _offered(self) -> set[str]:
        offered = set()
        if self.uses_gst:
            offered.add("gstin")
        if self.form.get("company_number"):
            offered.add("company")
        if self.form.get("udyam"):
            offered.add("udyam")
        if self.uses_licence:
            offered.add("shop_licence")
        return offered

    def _proof_missing(self) -> bool:
        proof, offered = self.setup.business_proof, self._offered()
        return not set(proof.must) <= offered or len(offered & set(proof.accept)) < proof.at_least

    def _enough_proof_offered(self):
        if self.excuse:
            return  # H11 already sends this to a person
        proof, offered = self.setup.business_proof, self._offered()
        for name in proof.must:
            if name not in offered:
                self.add("H1", VENDOR, f"Required business proof missing: {PROOF_LABELS[name]}", item=name,
                         ask=f"Please add your {PROOF_LABELS[name]}.")
        accepted = offered & set(proof.accept)
        short = proof.at_least - len(accepted | set(proof.must))
        if short > 0:
            choices = ", ".join(PROOF_LABELS[p] for p in proof.accept if p not in offered)
            self.add("H1", VENDOR, f"{short} more business proof needed", item="business_proof",
                     ask=f"Please add {short} more proof that your business is registered: {choices}.")

    # ---------- IDs ----------

    def id_formats(self):
        form, kind = self.form, self.form.get("business_type")
        pan, gstin, ifsc = form.get("pan"), form.get("gstin"), form.get("ifsc")

        if not pan:
            self.add("H2", NOT_RUN, "No PAN to check")
        elif not ids.valid_pan(pan):
            self.add("H2", VENDOR, f"{pan} isn't a valid PAN",
                     ask="The PAN isn't in the right format. Please check it.")
        elif kind in ids.PAN_LETTERS and not ids.pan_fits_type(pan, kind):
            self.add("H2", VENDOR, f"The 4th letter of {pan} doesn't fit the business type ({kind.replace('_', ' ')})",
                     ask="The PAN doesn't fit the business type you chose. Please check both.")
        else:
            self.add("H2", PASS, "PAN format fits the business type")

        if not self.uses_gst:
            for check in ("H3", "H4", "H5"):
                self.add(check, NOT_APPLICABLE, "No GSTIN given")
        elif not gstin:
            for check in ("H3", "H4", "H5"):
                self.add(check, NOT_RUN, "No GSTIN to check")
        elif not ids.valid_gstin(gstin):
            self.add("H3", VENDOR, f"{gstin} isn't a valid GSTIN",
                     ask="The GSTIN isn't valid. Please check it for a typing mistake.")
            self.add("H4", NOT_RUN, "The GSTIN isn't valid")
            self.add("H5", NOT_RUN, "The GSTIN isn't valid")
        else:
            self.add("H3", PASS, "GSTIN format and check character are valid")
            pair = [evidence("form", "PAN", pan), evidence("form", "GSTIN", gstin)]
            if not pan:
                self.add("H4", NOT_RUN, "No PAN to compare")
            elif gstin[2:12] == pan:
                self.add("H4", PASS, "The PAN was filled in from the GSTIN" if self.filled.get("pan") == "gst_certificate"
                         else "The PAN inside the GSTIN matches", evidence=pair)
            else:
                self.add("H4", VENDOR, f"The GSTIN contains PAN {gstin[2:12]}, but the form says {pan}",
                         ask="The PAN and GSTIN you entered don't belong together. Please check both.",
                         evidence=pair)
            gst_state = ids.GST_STATES.get(gstin[:2])
            if not form.get("state"):
                self.add("H5", NOT_RUN, "No state to compare")
            elif gst_state and gst_state.lower() == form["state"].strip().lower():
                self.add("H5", PASS, "The state was filled in from the GSTIN" if self.filled.get("state")
                         else "The GSTIN's state matches")
            else:
                self.add("H5", VENDOR, f"The GSTIN is for {gst_state or 'an unknown state'}, "
                         f"but the form says {form['state']}",
                         ask="The GSTIN is registered in a different state from the one you chose. "
                             "Please check both.")

        if not ifsc:
            self.add("H6", NOT_RUN, "No IFSC to check")
        elif ids.valid_ifsc(ifsc):
            self.add("H6", PASS, "IFSC format is valid")
        else:
            self.add("H6", VENDOR, f"{ifsc} isn't a valid IFSC",
                     ask="The IFSC isn't in the right format. Please check it.")

    def form_matches_documents(self):
        self._same("pan", "pan_card", {"pan": ids.clean}, "PAN")
        if self.uses_gst:
            self._same("gstin", "gst_certificate", {"gstin": ids.clean}, "GSTIN")
        else:
            self.add("H7", NOT_APPLICABLE, "No GSTIN given", item="gstin")
        self._same("account", "bank_proof", {"account_number": ids.clean_account, "ifsc": ids.clean},
                   "bank account number or IFSC")
        if self.passed("H2", "H7.pan"):
            self.keys.pan = self.form["pan"]
        if self.passed("H3", "H4", "H7.gstin"):
            self.keys.ids.append(self.form["gstin"])
        if self.passed("H6", "H7.account"):
            self.keys.account = ids.account_key(self.form["ifsc"], self.form["account_number"])

    def _same(self, item: str, kind: str, fields: dict, label: str):
        documents = self.readable(kind)
        if not documents or not all(self.form.get(f) for f in fields):
            self.add("H7", NOT_RUN, f"Nothing to compare the {label} with yet", item=item)
            return
        found, wrong = [], []
        for name, tidy in fields.items():
            found.append(evidence("form", FIELD_LABELS[name], self.form[name]))
            for doc in documents:  # every copy must agree, not just one
                found.append(evidence(doc.type, FIELD_LABELS[name], doc.fields[name]))
                if tidy(self.form[name]) != tidy(doc.fields[name]):
                    wrong.append((FIELD_LABELS[name], self.form[name], doc.fields[name]))
        if not wrong:
            copied = [f for f in fields if self.filled.get(f) == kind]
            text = f"The {label} matches the document" if not copied else \
                f"The {label} was filled in from the {DOC_LABELS[kind]}" if len(copied) == len(fields) else \
                "The account number matches the document. The IFSC was filled in from it"
            self.add("H7", PASS, text, item=item, evidence=found)
        else:
            names = list(dict.fromkeys(w[0] for w in wrong))
            self.add("H7", VENDOR, "; ".join(dict.fromkeys(f"The {n} is {ours} on the form but {theirs} on the document" for n, ours, theirs in wrong)), item=item,
                     ask=f"The {' and '.join(names)} you typed {'don' if len(names) > 1 else 'doesn'}'t match your {DOC_LABELS[kind]}. Please correct {'them' if len(names) > 1 else 'it'}.",
                     evidence=found)

    # ---------- registries (simulated) ----------

    def _lookup(self, check: str, call, *args):
        """Returns (worked, answer)."""
        try:
            return True, call(*args)
        except LookupUnavailable:
            self.failed_lookup = True
            self.add(check, ERROR, "The lookup service didn't answer")
            return False, None

    def _learn(self, source: str, *, business: list, owner, people=(), activities=()):
        self.business_names += [n for n in business if n]
        if owner:
            self.owner = self.owner or owner
        legal = owner if self.sole_owner else (business[0] if business else None)
        if legal:
            self.registry_names.append((source, legal))
        self.related += [p for p in people if p]
        self.activities += [a for a in activities if a not in self.activities]

    def registries(self):
        self._gst_registry()
        self._company_registry()
        self._udyam_registry()

    def _gst_registry(self):
        self.gst_row = None
        if not self.uses_gst:
            self.add("H8", NOT_APPLICABLE, "No GSTIN given")
            return
        if not self.passed("H3", "H4", "H7.gstin"):
            self.add("H8", NOT_RUN, "Waiting for a GSTIN that matches the certificate and the PAN")
            return
        gstin = self.form["gstin"]
        worked, row = self._lookup("H8", self.lookups.gst, gstin)
        if not worked:
            return
        if not row:
            self.add("H8", VENDOR, "The GST registry has no such GSTIN",
                     ask="We couldn't find this GSTIN in the GST registry. Please check it.")
            return
        self.gst_row = row
        found = [evidence("GST registry", "status", row["status"])]
        if row["status"] == "active":
            self.confirmed.add("gstin")
            self.add("H8", PASS, "The GSTIN is active", evidence=found)
        elif row["status"] == "cancelled" and "gstin" in self.setup.business_proof.must:
            self.add("H8", REJECT, "The GSTIN is cancelled", evidence=found,
                     kind="cancelled",
                     ask="Your GSTIN is cancelled. You can apply again with an active GSTIN.")
        else:
            self.add("H8", REVIEW, f"The GSTIN is {row['status']}", evidence=found, kind=row["status"])
        for doc in self.readable("gst_certificate"):
            self.related += [p for p in doc.fields.get("people") or [] if p]
        if self.sole_owner:
            self._learn("GST registry", business=[row.get("trade_name")], owner=row["legal_name"],
                        activities=row.get("activities", []))
        else:
            self._learn("GST registry", business=[row["legal_name"]], owner=None,
                        activities=row.get("activities", []))

    def _company_registry(self):
        number = self.form.get("company_number")
        if not number:
            return
        if not ids.valid_company_number(number):
            self.add("B1", VENDOR, f"{number} isn't a valid company or LLP number",
                     ask="The company or LLP number isn't in the right format. Please check it.")
            return
        worked, row = self._lookup("B1", self.lookups.company, number)
        if not worked:
            return
        if not row:
            self.add("B1", VENDOR, "The company registry has no such number",
                     ask="We couldn't find this company or LLP number. Please check it.")
            return
        self.keys.ids.append(number)
        found = [evidence("company registry", "status", row["status"])]
        if row["status"] == "active":
            self.confirmed.add("company")
            self.add("B1", PASS, "The company registration is active", evidence=found)
        else:
            self.add("B1", REVIEW, f"The company registration is {row['status']}", evidence=found)
        self._learn("company registry", business=[row["legal_name"]], owner=None,
                    people=row.get("directors", []), activities=row.get("activities", []))
        if self.sole_owner:  # a sole owner's business has no company registration
            self.add("B1", REVIEW, "A sole owner's business gave a company number", item="type")

    def _udyam_registry(self):
        number = self.form.get("udyam")
        if not number:
            return
        if not ids.valid_udyam(number):
            self.add("B2", VENDOR, f"{number} isn't a valid Udyam number",
                     ask="The Udyam number isn't in the right format. Please check it.")
            return
        worked, row = self._lookup("B2", self.lookups.udyam, number)
        if not worked:
            return
        if not row:
            self.add("B2", VENDOR, "The Udyam registry has no such number",
                     ask="We couldn't find this Udyam number. Please check it.")
            return
        self.keys.ids.append(number)
        found = [evidence("Udyam registry", "status", row["status"])]
        if row["status"] == "active":
            self.confirmed.add("udyam")
            self.add("B2", PASS, "The Udyam registration is active", evidence=found)
        else:
            self.add("B2", REVIEW, f"The Udyam registration is {row['status']}", evidence=found)
        self._learn("Udyam registry", business=[row["enterprise_name"]],
                    owner=row.get("owner_name") if self.sole_owner else None,
                    activities=row.get("activities", []))

    def shop_licence(self):
        self.licence_ok = False
        if not self.uses_licence:
            return
        documents = self.readable("shop_licence")
        if not documents:
            self.add("B3", NOT_RUN, "No readable shop licence yet")
            return
        if not self.registry_names:
            self.add("B3", INFO, "The shop licence can't be compared with a registry record")
            return
        known = self.business_names + ([self.owner] if self.owner else [])
        self.licence_ok = all(
            any(names.match_business(d.fields["name"], n) == names.MATCH
                or (n == self.owner and names.match_person(d.fields["name"], n) == names.MATCH)
                for n in known)
            for d in documents)
        found = [evidence("shop_licence", "name", d.fields["name"]) for d in documents]
        if self.licence_ok:
            self.add("B3", PASS, "The shop licence names the same business", evidence=found)
        else:
            self.add("B3", REVIEW, "The shop licence names a different business", evidence=found)

    def official_names(self):
        """E2: the PAN card, the certificate and every registry must name the same party."""
        cards = self.readable("pan_card")
        if not self.registry_names or not cards:
            self.add("E2", NOT_RUN, "Waiting for a registry answer and a readable PAN card")
            return
        found, problems = [], []
        for source, legal in self.registry_names:
            found.append(evidence(source, "legal name", legal))
        for card in cards:
            found.append(evidence("pan_card", "name", card.fields["name"]))
            for source, legal in self.registry_names:
                if names.match_any(card.fields["name"], legal, self.sole_owner) != names.MATCH:
                    problems.append(f"the PAN card and the {source} name different parties")
        if self.gst_row:
            for doc in self.readable("gst_certificate"):
                found.append(evidence("gst_certificate", "legal name", doc.fields["legal_name"]))
                if names.match_any(doc.fields["legal_name"], self.gst_row["legal_name"],
                                   self.sole_owner) != names.MATCH:
                    problems.append("the certificate and the GST registry show different legal names")
                trade = doc.fields.get("trade_name")
                if trade:
                    official = self.gst_row.get("trade_name") or ""
                    found.append(evidence("gst_certificate", "trade name", trade))
                    found.append(evidence("GST registry", "trade name", official or "none"))
                    if names.match_business(trade, official) != names.MATCH:
                        problems.append("the certificate and the GST registry show different trade names")
        if problems:
            self.add("E2", REVIEW, sentence(problems), evidence=found)
        else:
            self.add("E2", PASS, "The PAN card, documents and registry name the same party", evidence=found)

    def declared_name(self):
        """E5: a brand name is fine. Another company's name isn't, and nor is a type that contradicts the registry."""
        typed = self.form.get("business_name")
        if not typed or not self.registry_names:
            self.add("E5", NOT_RUN, "No registry name to compare the business name with yet")
            return
        legal = self.registry_names[0][1]
        shown = self.business_names[0] if self.business_names else legal
        found = [evidence("form", "business name", typed), evidence("registry", "registered name", shown)]
        kind, chosen = names.company_type(legal), self.form.get("business_type")
        if not self.sole_owner and kind and chosen in ids.PAN_LETTERS and chosen not in (kind, "other"):
            self.add("E5", VENDOR, f"They chose {chosen.replace('_', ' ')}, but the registry says {legal}", item="type",
                     ask="The business type you chose doesn't fit your registration. Please check it.", kind="type",
                     evidence=[evidence("form", "business type", chosen), evidence("registry", "registered name", legal)])
        registered = [*self.business_names, self.owner, (self.gst_row or {}).get("trade_name")]
        if any(names.same_name(typed, n) or (n == self.owner and names.match_person(typed, n) == names.MATCH)
               for n in registered if n):
            self.add("E5", PASS, "The name they go by is in the registry", evidence=found)
            return
        if names.company_type(typed):  # "... Limited" isn't a brand. It says which company they are
            self.add("E5", VENDOR, f'"{typed}" isn\'t the company in the registry: {shown}', evidence=found, kind="claims",
                     ask="Your business name isn't on your registration. "
                         "Please type your registered name, or the brand name you use.")
            return
        try:
            known = self.ai.is_known_company(typed)
        except AIUnavailable:
            self.add("E5", ERROR, "The AI didn't answer")
            return
        if known:
            self.add("E5", REVIEW, f'"{typed}" is a well-known company, but the papers belong to {shown}', evidence=found,
                     kind="famous")
        else:
            self.add("E5", CLEARED, f'Goes by "{typed}", registered as {shown}', evidence=found, kind="brand")

    def enough_proof(self):
        """B4: what the agent may rely on without a person."""
        if self.failed_lookup or self.unread:
            self.add("B4", NOT_RUN, "Waiting for the registry and the documents")
        elif self.confirmed & {"gstin", "company"}:
            self.add("B4", PASS, "The business is confirmed by a registry")
        elif "udyam" in self.confirmed and self.licence_ok:
            self.add("B4", PASS, "Confirmed by Udyam and a matching shop licence")
        elif any(f.status == VENDOR or f.kind == "insisted" for f in self.findings):
            self.add("B4", NOT_RUN, "Waiting for the vendor's corrections")
        elif "udyam" in self.confirmed:
            self.add("B4", REVIEW, "Only Udyam confirms this business, and Udyam is self-declared")
        else:
            self.add("B4", REVIEW, "No registry confirms this business; there are only documents")

    # ---------- bank account ----------

    def bank_account(self):
        if not self.passed("H6", "H7.account"):
            for check in ("H9", "E1", "E4"):
                self.add(check, NOT_RUN, "Waiting for bank details that match the cheque")
            return
        worked, row = self._lookup("H9", self.lookups.bank, self.form["ifsc"],
                                   ids.clean_account(self.form["account_number"]))
        if not worked:
            row = None
        elif not row or not row.get("valid"):
            self.add("H9", VENDOR, "The bank says this account isn't valid",
                     ask="The bank couldn't find this account. Please check the account number and IFSC.")
            row = None
        elif not (row.get("name") or "").strip():
            self.add("H9", REVIEW, "The account is valid, but the bank returned no name")
            row = None
        else:
            self.add("H9", PASS, "The account is valid", evidence=[evidence("bank", "name", row["name"])])
        if not row:
            self.add("E1", NOT_RUN, "No name from the bank to compare")
            self.add("E4", NOT_RUN, "No name from the bank to compare")
            return
        self._holder(row["name"])
        self._cheque_name(row["name"])

    def _holder(self, holder: str):
        """E1: whose account is it?"""
        if not self.registry_names:
            self.add("E1", NOT_RUN, "No registry name to compare the account with")
            return
        result, basis, matched = names.judge_holder(
            holder, business_names=self.business_names, owner=self.owner, related_people=self.related)
        found = [evidence("bank", "account holder", holder)]
        if matched:
            found.append(evidence("registry" if basis != "partner or director" else "registration documents",
                                  basis, matched))
        if result == "accepted":
            if basis == "business":
                self.add("E1", PASS, "The account is in the business's name", evidence=found)
            else:
                self.add("E1", CLEARED, f"The account belongs to the {basis}: {matched}. "
                         "A sole owner's business may use it.", evidence=found)
        elif result == "unsure":
            self.add("E1", REVIEW, f'"{holder}" could be {matched}, but the name isn\'t complete enough '
                     "to be sure", evidence=found, kind=result)
        elif result == "joint":
            self.add("E1", REVIEW, f'"{holder}" looks like a joint account', evidence=found, kind=result)
        elif result == "related":
            self.add("E1", REVIEW, f"Personal account of {matched}, a partner or director", evidence=found, kind=result)
        else:
            allowed = " or ".join(dict.fromkeys(self.business_names + ([self.owner] if self.owner else [])))
            self.add("E1", VENDOR, f'"{holder}" isn\'t the business or anyone named in its registration',
                     ask=f"We can only pay an account held by {allowed}. Please send the account details and a "
                         "cancelled cheque or bank letter for one.",
                     evidence=found, kind=result)

    def _acceptable(self, name: str) -> bool:
        return names.judge_holder(name, business_names=self.business_names, owner=self.owner,
                                  related_people=[])[0] == "accepted"

    def _cheque_name(self, holder: str):
        """E4: the bank's name decides; the cheque is only a cross-check."""
        printed = [d.fields["name"] for d in self.readable("bank_proof") if d.fields.get("name")]
        if not printed:
            self.add("E4", NOT_APPLICABLE, "No name is printed on the cheque")
            return
        found = [evidence("bank", "account holder", holder)]
        found += [evidence("cheque", "name", p) for p in printed]
        both_fine = self._acceptable(holder)
        if all(names.small_difference(p, holder, person=self.sole_owner) or (both_fine and self._acceptable(p)) for p in printed):
            self.add("E4", PASS, "The cheque and the bank agree", evidence=found)
        else:
            self.add("E4", REVIEW, "The cheque shows a different name from the bank's", evidence=found)

    # ---------- AI judgements, confirmed by code ----------

    def activity(self):
        """E3: do they do what we're buying?"""
        supplies = self.form.get("supplies")
        if not self.setup.check_activity:
            self.add("E3", NOT_APPLICABLE, "The client turned this question off")
            return
        if not supplies or not self.activities:
            self.add("E3", NOT_RUN, "No registered activity to compare with yet")
            return
        try:
            answer = self.ai.judge_activity(supplies, telling(self.activities))
        except AIUnavailable:
            self.add("E3", ERROR, "The AI didn't answer")
            return
        found = [evidence("form", "supplies", supplies), evidence("registry", "activities", self.activities)]
        if answer.item:
            found.append(evidence("form", "item", answer.item))
        if answer.verdict == "compatible" and answer.cited in self.activities:
            self.add("E3", PASS, f'Fits the registered activity "{answer.cited}". {answer.reason}'.strip(),
                     evidence=found)
        elif answer.verdict == "compatible":
            self.add("E3", REVIEW, "The AI cited an activity that isn't in the registry answer", evidence=found)
        elif answer.verdict == "unchecked":
            self.add("E3", REVIEW, f"Not everything they supply was compared with the registration: {answer.item}", evidence=found, kind="unchecked")
        elif answer.verdict == "unclear":
            self.add("E3", VENDOR, f"Unclear whether this fits the registration. {answer.reason}".strip(),
                     ask="Please describe more exactly what you will supply to us.", evidence=found, kind="unclear")
        else:
            self.add("E3", REVIEW, f"What they supply doesn't fit the registration. {answer.reason}".strip(),
                     evidence=found, kind="conflict")

    def client_requirements(self):
        for item in self.setup.custom:
            documents = self._docs(f"custom:{item.id}")
            if not documents:
                wanted = item.required or f"custom:{item.id}" in self.slots
                self.add("C", NOT_RUN if wanted else NOT_APPLICABLE, f"No {item.label} to check", item=item.id)
                continue
            try:
                answers = [self.ai.judge_requirement(item.label, item.rule, d) for d in documents]
            except AIUnavailable:
                self.add("C", ERROR, "The AI didn't answer", item=item.id)
                continue
            found = [evidence(item.label, "rule", item.rule)]
            reasons = " ".join(a.reason for a in answers)
            if all(a.verdict == "pass" for a in answers):
                self.add("C", PASS, f"{item.label} meets the rule. {reasons}".strip(), item=item.id,
                         evidence=found)
            elif any(a.verdict == "fail" for a in answers) and item.if_it_fails == "vendor":
                self.add("C", VENDOR, f"{item.label} doesn't meet the rule. {reasons}".strip(), item=item.id,
                         ask=f"Your {item.label} doesn't meet this requirement: {item.rule}. "
                             "Please send one that does.", evidence=found)
            else:
                self.add("C", REVIEW, f"{item.label}: needs a person. {reasons}".strip(), item=item.id,
                         evidence=found)


def check_duplicates(keys: Keys, others: list[dict]) -> tuple[Finding, list[int]]:
    """H10. `others` holds id, status, pan, account, ids, own, decided_by and why of every other case.

    Returns the finding and the cases to link.
    """
    linked, problems, branches, clashes, refused, forgiven = [], [], [], [], [], 0
    waiting_for_pan = False
    for other in others:
        shared_ids = set(keys.ids) & set(other["ids"])
        same_pan = bool(keys.pan) and keys.pan == other["pan"]
        same_account = bool(keys.account) and keys.account == other["account"]
        same = bool(shared_ids or same_pan or same_account or other.get("own"))
        if shared_ids or same_pan or same_account:
            linked.append(other["id"])
        if same and other.get("decided_by") not in (None, "", "agent"):  # a person decided that one
            if other["status"] == "rejected":
                refused.append(other)
            elif other["status"] == "approved":
                forgiven = max(forgiven, other["id"])
        if other.get("own"):
            continue  # the vendor's own earlier application isn't a stranger
        if same_pan and not shared_ids:
            branches.append(f"case {other['id']}")
        if same_account and not keys.pan:
            waiting_for_pan = True  # it could be the same business, so the PAN has to be settled first
        elif same_account and not same_pan:
            clashes.append(other)
            problems.append(f"case {other['id']} uses the same bank account with "
                            f"{'a different' if other['pan'] else 'an unconfirmed'} PAN")
        if shared_ids and other["status"] not in ("rejected", "closed"):
            clashes.append(other)
            problems.append(f"case {other['id']} already uses {', '.join(sorted(shared_ids))}")

    refused = [r for r in refused if r["id"] > forgiven]  # unless a person has approved them since
    if refused:
        last = refused[-1]
        why = last.get("why") or "no reason given"
        return Finding("H10", REVIEW, sentence([f"{last['decided_by']} rejected this vendor before: {why}", *problems]), kind="rejected",
                       evidence=[evidence("case", "id", last["id"]), evidence("case", "decided by", last["decided_by"]),
                                 evidence("case", "reason", why)]), sorted({*linked, last["id"]})
    if problems:
        first = clashes[0]
        return Finding("H10", REVIEW, sentence(problems), kind="" if first["pan"] else "unconfirmed",
                       evidence=[evidence("case", "id", first["id"])]), linked
    if waiting_for_pan:
        return Finding("H10", NOT_RUN, "Waiting for a confirmed PAN, to compare the bank account with other cases"), linked
    if not (keys.pan or keys.account or keys.ids):
        return Finding("H10", NOT_RUN, "Nothing confirmed to compare yet"), linked
    if branches:  # one PAN is one company, and it needs a GSTIN for each state
        return Finding("H10", PASS, f"Same company as {', '.join(branches)}: the PAN is the same"), linked
    return Finding("H10", PASS, "No conflict with another case"), linked
