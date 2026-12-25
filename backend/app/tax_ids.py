"""Tax numbers of vendors outside India. Shape only: nothing here looks a number up.

Where sources disagree about a format, the looser rule is used, so a genuine vendor isn't blocked.
"""
import re

from . import ids

# country: (what they call it, how it looks, the pattern)
COUNTRIES = {
    "United Arab Emirates": ("Tax registration number (TRN)", "15 digits", r"\d{15}"),
    "United Kingdom": ("VAT number", "GB and 9 digits", r"(GB)?(\d{9}|\d{12})"),
    "United States": ("Employer ID number (EIN)", "9 digits, like 12-3456789", r"\d{2}-?\d{7}"),
    "Singapore": ("Unique entity number (UEN)", "9 or 10 characters, ending in a letter",
                  r"\d{8}[A-Z]|(19|20)\d{7}[A-Z]|[RST]\d{2}[A-Z][A-Z0-9]\d{4}[A-Z]"),
    "Germany": ("VAT number", "DE and 9 digits", r"(DE)?[1-9]\d{8}"),
}
FITS, WRONG, UNKNOWN = "fits", "wrong", "unknown"


def known(country: str) -> str:
    """The country's name as we list it, or an empty string."""
    return next((c for c in COUNTRIES if c.lower() == (country or "").strip().lower()), "")


def the(country: str) -> str:
    return f"the {country}" if country.startswith("United") else country


def looks_like(value: str) -> str:
    """Whose number it plainly is, when the shape gives it away."""
    if ids.GSTIN.fullmatch(value):
        return "an Indian GSTIN"
    if ids.PAN.fullmatch(value):
        return "an Indian PAN"
    if re.fullmatch(r"GB(\d{9}|\d{12})", value):
        return "a UK VAT number"
    if re.fullmatch(r"DE\d{9}", value):
        return "a German VAT number"
    return ""


def judge(country: str, value: str) -> str:
    name = known(country)
    if name:
        return FITS if re.fullmatch(COUNTRIES[name][2], value) else WRONG
    return WRONG if looks_like(value) else UNKNOWN
