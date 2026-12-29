"""Format rules for Indian business IDs. No lookups here."""
import re

# The 4th letter says who holds the PAN. The Income Tax Department uses only these ten.
PAN = re.compile(r"[A-Z]{3}[ABCFGHJLPT][A-Z]\d{4}[A-Z]")
GSTIN = re.compile(r"\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]")
IFSC = re.compile(r"[A-Z]{4}0[A-Z0-9]{6}")
CIN = re.compile(r"[LU]\d{5}[A-Z]{2}\d{4}[A-Z]{3}\d{6}")
LLPIN = re.compile(r"[A-Z]{3}-?\d{4}")
UDYAM = re.compile(r"UDYAM-[A-Z]{2}-\d{2}-\d{7}")

# 4th letter of the PAN shows what kind of holder it is.
PAN_LETTERS = {
    "proprietorship": "P",
    "partnership": "F",
    "llp": "F",
    "private_company": "C",
    "public_company": "C",
    "other": "TABGHJL",
}

GST_STATES = {
    "01": "Jammu and Kashmir", "02": "Himachal Pradesh", "03": "Punjab", "04": "Chandigarh",
    "05": "Uttarakhand", "06": "Haryana", "07": "Delhi", "08": "Rajasthan",
    "09": "Uttar Pradesh", "10": "Bihar", "11": "Sikkim", "12": "Arunachal Pradesh",
    "13": "Nagaland", "14": "Manipur", "15": "Mizoram", "16": "Tripura", "17": "Meghalaya",
    "18": "Assam", "19": "West Bengal", "20": "Jharkhand", "21": "Odisha",
    "22": "Chhattisgarh", "23": "Madhya Pradesh", "24": "Gujarat",
    "26": "Dadra and Nagar Haveli and Daman and Diu", "27": "Maharashtra", "29": "Karnataka",
    "30": "Goa", "31": "Lakshadweep", "32": "Kerala", "33": "Tamil Nadu", "34": "Puducherry",
    "35": "Andaman and Nicobar Islands", "36": "Telangana", "37": "Andhra Pradesh",
    "38": "Ladakh",
}

_ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def clean(value: str | None) -> str:
    return re.sub(r"\s+", "", value or "").upper()


def clean_account(value: str | None) -> str:
    """Banks print the same account with or without leading zeros."""
    return re.sub(r"[\s-]+", "", value or "").upper().lstrip("0")


def valid_iban(value: str) -> bool:
    """The two digits after the country are worked out from the rest."""
    if not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{11,30}", value):
        return False
    return int("".join(str(int(c, 36)) for c in value[4:] + value[:4])) % 97 == 1


# "please pay account 999988887777": a number near one of these words is taken for a bank account.
ABOUT_BANK = re.compile(r"\b(a/?c|accounts?|ifsc|bank)\b", re.IGNORECASE)
LONG_NUMBER = re.compile(r"(?<![\dA-Za-z])\d(?:[ -]?\d){8,17}(?![\dA-Za-z])")
PHONE = re.compile(r"(phone|mobile|call|whatsapp|contact|number is|\+91)\W*(me|us)?\W*(on|at)?\W*$", re.IGNORECASE)


def other_account_in(text: str, known: str) -> str:
    """An account number in a message that isn't the one on the form."""
    if not ABOUT_BANK.search(text):
        return ""
    for hit in LONG_NUMBER.finditer(text):
        number = re.sub(r"\D", "", hit[0])
        if clean_account(number) != clean_account(known) and not (len(number) == 10 and PHONE.search(text[:hit.start()])):
            return number
    return ""


def account_key(ifsc: str, number: str) -> str:
    """Bank code plus account number, so another branch code can't hide a shared account."""
    return f"{clean(ifsc)[:4]}:{clean_account(number)}"


def gstin_check_character(first_14: str) -> str:
    total = 0
    for i, char in enumerate(first_14):
        product = _ALPHABET.index(char) * (2 if i % 2 else 1)
        total += product // 36 + product % 36
    return _ALPHABET[(36 - total % 36) % 36]


def valid_pan(value: str) -> bool:
    return bool(PAN.fullmatch(value))


def pan_fits_type(pan: str, business_type: str) -> bool:
    return pan[3] in PAN_LETTERS.get(business_type, "")


def valid_gstin(value: str) -> bool:
    return bool(GSTIN.fullmatch(value)) and gstin_check_character(value[:14]) == value[14]


def valid_ifsc(value: str) -> bool:
    return bool(IFSC.fullmatch(value))


def valid_company_number(value: str) -> bool:
    return bool(CIN.fullmatch(value) or LLPIN.fullmatch(value))


def valid_udyam(value: str) -> bool:
    return bool(UDYAM.fullmatch(value))
