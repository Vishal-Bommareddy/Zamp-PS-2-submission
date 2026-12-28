"""Compare names by fixed rules. No AI here.

MATCH  = safe to accept
UNSURE = could be the same, a person should look ("S VERMA" for Sunita Verma)
NONE   = a different name
"""
import re

MATCH, UNSURE, NONE = "match", "unsure", "none"

TITLES = {"MR", "MRS", "MS", "MISS", "MESSRS", "SHRI", "SRI", "SMT", "DR", "PROP", "PROPRIETOR"}
SHORT_FORMS = {
    "PVT": "PRIVATE", "LTD": "LIMITED", "CO": "COMPANY", "CORP": "CORPORATION",
}
# KR is deliberately not listed: it can be Kumar, Krishna or the initials K.R.
LEGAL_ENDINGS = {"PRIVATE", "LIMITED", "LLP"}
MIN_CUT_LENGTH = 20
JOINT_MARKS = re.compile(r"&|/|\bAND\b|\bOR\b|\bJT\b|\bJOINT\b")


def tidy(name: str | None) -> list[str]:
    """'M/s. Sharma Displays Pvt. Ltd.' -> ['SHARMA', 'DISPLAYS', 'PRIVATE', 'LIMITED']"""
    text = (name or "").upper()
    text = re.sub(r"\bM\s*/\s*S\b", " ", text)
    text = text.replace("&", " AND ").replace("'", "").replace("’", "")
    words = re.sub(r"[^A-Z0-9]+", " ", text).split()
    while len(words) > 1 and words[0] in TITLES:
        words = words[1:]
    return [SHORT_FORMS.get(w, w) for w in words]


def _shortens(a: str, b: str) -> bool:
    """One word could be short for the other: KR for KUMAR or KRISHNA, MOHD for MOHAMMED.

    Could be, not is. This never counts as a full match.
    """
    short, long = sorted((a, b), key=len)
    if not 2 <= len(short) <= 4 or len(long) <= len(short) or short[0] != long[0]:
        return False
    if any(c in "AEIU" for c in short) or (len(short) < 4 and "O" in short):
        return False  # a real word such as RAM, not a short form
    letters = iter(long)
    return all(c in letters for c in short)


def _fits(a: str, b: str) -> bool:
    """One word is the initial of the other, or could be short for it."""
    return ((len(a) == 1 or len(b) == 1) and a[0] == b[0]) or _shortens(a, b)


def match_person(returned: str | None, registered: str | None) -> str:
    """Word order is ignored. First name and surname must both match in full."""
    got, want = tidy(returned), tidy(registered)
    if not got or not want:
        return NONE
    if sorted(got) == sorted(want) or "".join(got) == "".join(want):
        return MATCH  # the second part covers spacing: "KR SHARMA" and "K.R. Sharma"

    # Pair up identical words first, then initials.
    left, open_words = list(got), list(range(len(want)))
    full, initial = set(), set()
    for i in list(open_words):
        if want[i] in left:
            left.remove(want[i])
            open_words.remove(i)
            full.add(i)
    for i in list(open_words):
        hit = next((w for w in left if _fits(w, want[i])), None)
        if hit:
            left.remove(hit)
            open_words.remove(i)
            initial.add(i)

    first, last = 0, len(want) - 1
    ends_full = first in full and last in full
    if ends_full and not left and len(want) > 1:
        return MATCH  # only a middle name is missing or shortened
    if ends_full:
        return UNSURE  # there is an extra or different middle name

    # The personal name must appear, at least as an initial beside another full word.
    # A shared surname alone is never enough. In "K VENKATA RAO" the personal name
    # is VENKATA, so leading initials are skipped.
    personal = next((i for i, w in enumerate(want) if len(w) > 1), 0)
    another_word = any(len(want[i]) > 1 for i in full)
    if personal in full or (personal in initial and another_word):
        return UNSURE
    return NONE


def match_business(returned: str | None, registered: str | None) -> str:
    got, want = tidy(returned), tidy(registered)
    if not got or not want:
        return NONE
    if "".join(got) == "".join(want):
        return MATCH
    if len(got) == len(want) and all(g == w or _shortens(g, w) for g, w in zip(got, want)):
        return UNSURE  # "KR AND SONS" could be Kumar and Sons, or not

    got_text, want_text = " ".join(got), " ".join(want)
    if want_text.startswith(got_text):
        cut_inside_word = want_text[len(got_text)] != " "
        rest = want_text[len(got_text):].split()
        cut_inside_ending = got[-1] in LEGAL_ENDINGS and all(w in LEGAL_ENDINGS for w in rest)
        long_enough = len(got_text) >= MIN_CUT_LENGTH
        if long_enough and (cut_inside_word or cut_inside_ending):
            return MATCH
        # Whole words are missing: "Shree Balaji Packaging" and
        # "Shree Balaji Packaging Industries" can be two businesses.
        only_ending_missing = not cut_inside_word and all(w in LEGAL_ENDINGS for w in rest)
        if long_enough or only_ending_missing:
            return UNSURE
        return NONE  # "APEX MED" is too short to point to one business
    if len(want) > 1 and got_text.startswith(want_text + " "):
        return UNSURE
    return NONE


def match_any(returned: str | None, registered: str | None, person: bool) -> str:
    return (match_person if person else match_business)(returned, registered)


def _ending(words: list[str]) -> list[str]:
    n = len(words)
    while n > 1 and words[n - 1] in LEGAL_ENDINGS:
        n -= 1
    return words[n:]


def company_type(legal_name: str | None) -> str:
    """What a registered name says about the business: '... Private Limited' is a private company."""
    ending = _ending(tidy(legal_name))
    if ending[-1:] == ["LLP"]:
        return "llp"
    if ending[-1:] == ["LIMITED"]:
        return "private_company" if "PRIVATE" in ending else "public_company"
    return ""


def same_name(typed: str | None, registered: str | None) -> bool:
    """The name a business goes by, against one in its registration. "Private Limited" may be left out, not changed."""
    a, b = tidy(typed), tidy(registered)
    if not a or not b:
        return False
    end_a, end_b = _ending(a), _ending(b)
    core = lambda words, end: "".join(words[:len(words) - len(end)])
    return core(a, end_a) == core(b, end_b) and end_a in ([], end_b)


def small_difference(a: str | None, b: str | None, person: bool = True) -> bool:
    """Used only for the cheque, never to decide who gets paid.

    Allowed: a cut-off end, a missing or shortened middle name, an initial, or one misread letter.
    """
    if MATCH in (match_business(a, b), match_business(b, a)):
        return True
    if bool(JOINT_MARKS.search((a or "").upper())) != bool(JOINT_MARKS.search((b or "").upper())):
        return False  # one of them names two people
    if person and (MATCH in (match_person(a, b), match_person(b, a)) or _initials_fit(tidy(a), tidy(b))):
        return True
    x, y = tidy(a), tidy(b)
    if len(x) != len(y):
        return False
    different = [(p, q) for p, q in zip(x, y) if p != q]
    return len(different) == 1 and _one_letter_apart(*different[0])


def _initials_fit(x: list[str], y: list[str]) -> bool:
    """'S VERMA' and 'SUNITA VERMA': every word has a partner, and at least one is the same in full."""
    short, long = sorted((x, y), key=len)
    if len(short) < 2 or len(long) - len(short) > 1:
        return False
    left, same = list(long), 0
    for word in sorted(short, key=lambda w: w not in long):
        partner = word if word in left else next((w for w in left if _fits(word, w)), None)
        if not partner:
            return False
        left.remove(partner)
        same += word == partner and len(word) > 1
    return same > 0


def _one_letter_apart(p: str, q: str) -> bool:
    return len(p) == len(q) >= 5 and sum(m != n for m, n in zip(p, q)) == 1


def judge_holder(returned: str, *, business_names: list[str], owner: str | None,
                 related_people: list[str]) -> tuple[str, str, str]:
    """Is this bank account name acceptable?

    Returns (result, reason, matched name). Result is one of:
    accepted, unsure, joint, related, stranger.
    `owner` is given only for a sole owner's business.
    """
    for name in business_names:
        if match_business(returned, name) == MATCH:
            return "accepted", "business", name

    if owner:
        if match_person(returned, owner) == MATCH:
            return "accepted", "owner", owner
        for name in business_names:
            if _is_both(returned, name, owner):
                return "accepted", "business and owner", f"{name} / {owner}"

    raw = re.sub(r"\bM\s*/\s*S\b", " ", returned.upper())
    if JOINT_MARKS.search(raw):
        return "joint", "", ""

    for name in business_names:
        if match_business(returned, name) == UNSURE:
            return "unsure", "business", name
    if owner and match_person(returned, owner) == UNSURE:
        return "unsure", "owner", owner
    for person in related_people:
        if match_person(returned, person) != NONE:
            return "related", "partner or director", person
    return "stranger", "", ""


def _is_both(returned: str, business: str, owner: str) -> bool:
    """'SHARMA DISPLAYS PROP RAKESH SHARMA', in either order."""
    got, trade = tidy(returned), tidy(business)
    n = len(trade)
    if len(got) <= n:
        return False
    if got[:n] == trade:
        rest = got[n:]
    elif got[-n:] == trade:
        rest = got[:-n]
    else:
        return False
    rest = [w for w in rest if w not in TITLES]
    return bool(rest) and match_person(" ".join(rest), owner) == MATCH
