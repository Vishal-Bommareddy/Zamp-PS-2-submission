"""Ten pairs written by an outside reviewer who had not seen the matching code."""
import pytest

from app.names import judge_holder

# type, registry legal name, registry trade name, bank returns, expected
PAIRS = [
    ("sole", "Suresh Nair", "Meenakshi Electricals", "M/S MEENAKSHI ELECTRICALS", "approved"),
    ("sole", "Anil Kumar Deshmukh", "Deshmukh Agro", "MR ANIL DESHMUKH", "approved"),
    ("company", "K.R. & Sons Logistics Private Limited", None, "KR AND SONS LOGISTICS PVT LTD", "approved"),
    ("company", "Sri Venkateswara Precision Engineering Private Limited", None,
     "SRI VENKATESWARA PRECISION ENGIN", "approved"),
    ("sole", "Rameshwar Gupta", "Gupta Packaging", "GUPTA PACKAGING PROP RAMESHWAR GUPTA", "approved"),
    ("sole", "Priya Kulkarni", "Kulkarni Fabrics", "P KULKARNI", "review"),
    ("sole", "Deepak Joshi", "Joshi Hardware", "DEEPAK JOSHI AND NEHA JOSHI", "review"),
    ("sole", "Venkata Subramanyam K", "Sai Tech Services", "KOPPARAPU VENKATA SUBRAMANYAM", "review"),
    ("company", "Apex Medicals Private Limited", None, "APEX MED", "waiting"),
    ("company", "Deccan Hardware Solutions Private Limited", None, "DECCAN HARDWARE ENTERPRISES", "waiting"),
]
MEANS = {"accepted": "approved", "unsure": "review", "joint": "review", "related": "review", "stranger": "waiting"}


@pytest.mark.parametrize("kind, legal, trade, bank, expected", PAIRS, ids=[p[3] for p in PAIRS])
def test_pair(kind, legal, trade, bank, expected):
    sole = kind == "sole"
    result, _, _ = judge_holder(bank, business_names=[trade] if sole else [legal],
                                owner=legal if sole else None, related_people=[])
    assert MEANS[result] == expected
