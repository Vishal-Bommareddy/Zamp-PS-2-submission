"""The sample files must be accepted by our own upload checks and agree with the sample data."""
import json

import pytest
from pypdf import PdfReader

from app import ids
from app.files import check_file
from app.lookups import SimulatedLookups
from samples.make_documents import OUT, make_all
from samples.vendors import VENDORS

KEY = json.loads((OUT / "answer_key.json").read_text("utf-8"))


@pytest.mark.parametrize("entry", KEY, ids=[e["file"] for e in KEY])
def test_upload_checks_accept_it(entry):
    path = OUT / entry["file"]
    assert check_file(path.name, path.read_bytes(), 5) == path.suffix


def test_nothing_is_missing_from_the_answer_key():
    on_disk = {p.relative_to(OUT).as_posix() for p in OUT.rglob("*") if p.is_file()}
    assert on_disk - {"answer_key.json"} == {e["file"] for e in KEY}


def test_every_vendor_has_its_three_documents():
    for name, vendor in VENDORS.items():
        normal = [d for e in KEY if e["file"].startswith(f"{name}/") for d in e["docs"]]
        for docs in vendor["files"].values():
            assert docs[0] in normal, name


def test_numbers_are_valid_and_known_to_the_simulated_services():
    lookups = SimulatedLookups()
    for entry in KEY:
        for found in entry["docs"]:
            fields = found["fields"]
            if fields.get("gstin"):
                assert ids.valid_gstin(fields["gstin"]) and lookups.gst(fields["gstin"])
            if fields.get("pan"):
                assert ids.valid_pan(fields["pan"])
            if fields.get("account_number"):
                assert lookups.bank(fields["ifsc"], fields["account_number"])


def test_directors_are_only_on_the_last_page():
    pages = [p.extract_text() for p in PdfReader(OUT / "V10/gst_certificate.pdf").pages]
    assert "Arjun Mehta" in pages[-1] and not any("Arjun Mehta" in p for p in pages[:-1])


def test_every_text_page_says_sample():
    for entry in KEY:
        if entry["file"].endswith(".pdf") and entry["docs"][0]["type"] != "pan_card":
            text = PdfReader(OUT / entry["file"]).pages[0].extract_text()
            assert "SAMPLE" in text, entry["file"]


def test_the_answer_key_is_up_to_date(tmp_path):
    assert make_all(tmp_path) == KEY
