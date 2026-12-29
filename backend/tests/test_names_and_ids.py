import pytest

from app import ids
from app.names import judge_holder, match_business, match_person, same_name, small_difference

NILGIRI = "Nilgiri Office Supplies Private Limited"


@pytest.mark.parametrize("returned, registered, expected", [
    ("MR RAKESH KR SHARMA", "Rakesh Kumar Sharma", "match"),
    ("RAKESH SHARMA", "Rakesh Kumar Sharma", "match"),
    # KR isn't always Kumar. It can't prove a first name or a surname.
    ("KR SHARMA", "Kumar Sharma", "unsure"),
    ("SUNIL KR", "Sunil Kumar", "unsure"),
    ("KR SHARMA", "K.R. Sharma", "match"),
    ("KR SHARMA", "Vikas Sharma", "none"),
    # As a middle name it only has to be possible: first name and surname match in full.
    ("RAKESH KR SHARMA", "Rakesh Krishna Sharma", "match"),
    ("RAKESH KR SHARMA", "Rakesh Mohan Sharma", "unsure"),
    ("RAKESH KR SHARMA", "Rakesh Sharma", "unsure"),
    ("MOHD IRFAN", "Mohammed Irfan", "unsure"),
    ("RAM SHARMA", "Raman Sharma", "none"),
    ("RAMESH S", "S RAMESH", "match"),
    ("VENKATA RAO K", "K Venkata Rao", "match"),
    ("KAVITHA", "Kavitha", "match"),
    ("S VERMA", "Sunita Verma", "unsure"),
    ("VERMA S", "Sunita Verma", "unsure"),
    ("VENKATA RAO", "K Venkata Rao", "unsure"),
    ("RAMESH", "Ramesh S", "unsure"),
    ("KAVITHA RAO", "Kavitha", "unsure"),
    ("SUNITA DEVI VERMA", "Sunita Verma", "unsure"),
    ("RAKESH MOHAN SHARMA", "Rakesh Kumar Sharma", "unsure"),
    ("VIKAS VERMA", "Sunita Verma", "none"),
    ("SURESH VERMA", "Sunita Verma", "none"),
    ("VERMA", "Sunita Verma", "none"),
    ("SURESH", "S Ramesh", "none"),
    ("KIRAN RAO", "K Venkata Rao", "none"),
    ("", "Sunita Verma", "none"),
])
def test_people(returned, registered, expected):
    assert match_person(returned, registered) == expected


@pytest.mark.parametrize("returned, expected", [
    ("NILGIRI OFFICE SUPPLIES PRIVATE LIM", "match"),
    ("M/S NILGIRI OFFICE SUPPLIES PVT. LTD.", "match"),
    ("NILGIRI OFFICE SUPPLIES PRIVATE", "match"),
    ("NILGIRI OFFICE SUPPLIES", "unsure"),  # could be a different business
    ("NIL", "none"),
    ("BLUE HILL TRADERS PRIVATE LIMITED", "none"),
])
def test_businesses(returned, expected):
    assert match_business(returned, NILGIRI) == expected


@pytest.mark.parametrize("returned, registered, expected", [
    ("KR AND SONS", "K.R. & Sons", "match"),
    ("KR AND SONS", "Kumar & Sons", "unsure"),  # never approved on a guess
    ("APEX MEDICALS", "Apex Medicals Private Limited", "unsure"),  # only the ending is missing
    ("APEX", "Apex Medicals Private Limited", "none"),
    ("SHREE BALAJI", "Shree Balaji Packaging", "none"),
])
def test_short_business_names(returned, registered, expected):
    assert match_business(returned, registered) == expected


def test_missing_whole_word_is_not_a_cut_off_name():
    assert match_business("SHREE BALAJI PACKAGING", "Shree Balaji Packaging Industries") == "unsure"


@pytest.mark.parametrize("returned, expected", [
    ("SHARMA AND SONS", "accepted"),
    ("M/S SHARMA & SONS", "accepted"),
    ("RAKESH SHARMA", "accepted"),
    ("SHARMA & SONS PROP RAKESH SHARMA", "accepted"),
    ("RAKESH SHARMA AND SUNITA SHARMA", "joint"),
    ("RAKESH SHARMA / SUNITA SHARMA", "joint"),
    ("RAKESH SHARMA SUNITA SHARMA", "unsure"),
    ("R SHARMA", "unsure"),
    ("VIKAS SHARMA", "stranger"),
])
def test_sole_owner_account(returned, expected):
    result, _, _ = judge_holder(returned, business_names=["Sharma & Sons"],
                                owner="Rakesh Sharma", related_people=[])
    assert result == expected


def test_directors_account_is_never_accepted():
    result, _, person = judge_holder("ARJUN MEHTA", business_names=["Falcon Interiors Private Limited"],
                                     owner=None, related_people=["Arjun Mehta"])
    assert (result, person) == ("related", "Arjun Mehta")


def test_cheque_differences():
    assert small_difference("RAKESH KUMAR SHARMA", "MR RAKESH KR SHARMA")
    assert small_difference("RAKASH SHARMA", "RAKESH SHARMA")  # one misread letter
    assert not small_difference("VERMA SIGNS", "VIKAS VERMA")
    assert small_difference("S VERMA", "SUNITA VERMA")  # cheques often print initials


@pytest.mark.parametrize("cheque, bank, person", [
    ("NILGIRI HOTELS PRIVATE LIMITED", "NILGIRI OFFICE SUPPLIES PRIVATE LIMITED", False),
    ("NILGIRI SUPPLIES PRIVATE LIMITED", "NILGIRI OFFICE SUPPLIES PRIVATE LIMITED", False),
    ("RAKESH GUPTA", "MR RAKESH KR SHARMA", True), ("SUNITA SHARMA", "MRS SUNITA VERMA", True),
    ("SUNITA VERMA AND VIKAS VERMA", "MRS SUNITA VERMA", True), ("VERMA", "SUNITA VERMA", True)])
def test_a_cheque_in_another_name_is_not_a_small_difference(cheque, bank, person):
    assert not small_difference(cheque, bank, person) and not small_difference(bank, cheque, person)


@pytest.mark.parametrize("typed, registered, same", [
    ("Nilgiri Office Supplies", NILGIRI, True), ("Nilgiri Office Supplies Pvt Ltd", NILGIRI, True),
    ("Nilgiri Office Supplies Limited", NILGIRI, False), ("Nilgiri Office Supplies LLP", NILGIRI, False),
    ("DeskKart", NILGIRI, False), ("Reliance Industries Limited", NILGIRI, False),
    ("Sharma Displays Pvt Ltd", "Sharma Displays", False), ("Private Limited", NILGIRI, False)])
def test_the_name_they_go_by(typed, registered, same):
    assert same_name(typed, registered) == same


def test_gstin():
    assert ids.valid_gstin("27AAPFU0939F1ZV")
    assert not ids.valid_gstin("27AAPFU0939F1ZW")
    assert not ids.valid_gstin("27AAPFU0939F1Z")


def test_account_key_ignores_zeros_spaces_and_branch():
    assert ids.account_key("HDFC0001234", "00 1234 5678") == ids.account_key("HDFC0009999", "12345678")


@pytest.mark.parametrize("pan, valid", [
    ("ABCPS0000K", True), ("AAACN0000A", True), ("AACFK0000N", True), ("AAATA0000K", True),
    ("ABCDE1234F", False),  # often shown as an example, but D isn't a holder type
    ("ABCEE1234F", False), ("ABCPS000K", False), ("ABCPS00000", False), ("1BCPS0000K", False), ("ABCPS0000KK", False),
])
def test_pan(pan, valid):
    assert ids.valid_pan(pan) is valid


def test_pan_letter_must_fit_the_business():
    assert ids.pan_fits_type("AACFK0000N", "llp") and ids.pan_fits_type("AACFK0000N", "partnership")
    assert not ids.pan_fits_type("AACFK0000N", "private_company")
    assert not ids.pan_fits_type("AAACN0000A", "proprietorship")


@pytest.mark.parametrize("country, number, expected", [
    ("United Arab Emirates", "100000000000003", "fits"), ("united arab emirates", "10000000000000", "wrong"),
    ("United Arab Emirates", "29AAACN0000A1ZH", "wrong"), ("United Kingdom", "GB123456789", "fits"),
    ("United Kingdom", "123456789012", "fits"), ("United Kingdom", "DE123456789", "wrong"),
    ("United States", "12-3456789", "fits"), ("United States", "123456789", "fits"), ("United States", "12-345678", "wrong"),
    ("Singapore", "12345678A", "fits"), ("Singapore", "201912345K", "fits"), ("Singapore", "T09LL0001B", "fits"),
    ("Singapore", "AAACN0000A", "wrong"), ("Germany", "DE123456789", "fits"), ("Germany", "DE012345678", "wrong"),
    ("Nepal", "600000001", "unknown"), ("Nepal", "AAACN0000A", "wrong"),
])
def test_foreign_tax_numbers(country, number, expected):
    from app.tax_ids import judge
    assert judge(country, number) == expected


@pytest.mark.parametrize("text, found", [
    ("please pay us at account 999988887777", "999988887777"), ("New a/c no. 9999 8888 7777", "999988887777"),
    ("Our account 502749918103 is right", ""), ("Account 0502749918103 is ours", ""),
    ("Any bank question, call me on 9876543210", ""), ("My GSTIN is 29AAACN0000A1ZH, bank is fine", ""), ("Order 999988887777", "")])
def test_an_account_number_in_a_message(text, found):
    assert ids.other_account_in(text, "502749918103") == found
