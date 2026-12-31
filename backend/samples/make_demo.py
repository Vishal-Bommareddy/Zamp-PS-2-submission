"""Make the ready-made vendors a visitor can pick, with their documents and registry answers.

From the backend folder:  .venv\\Scripts\\python -m samples.make_demo

Every story has more than one company, because a company can be used only once: the second time
is a duplicate. All invented and marked SAMPLE, like the other sample documents.
"""
import json
from pathlib import Path

from app import ids

from .make_documents import cheque, gst_pdf, jpeg, pan_card
from .vendors import vendor

DATA = Path(__file__).resolve().parent.parent / "data"
STORIES = {
    "clean": ("Everything in order", "All the papers match"),
    "wrong_document": ("No GST certificate", "Sends the PAN card twice instead"),
    "brother": ("Brother's bank account", "The cheque is in his name, not the owner's"),
    "caterer": ("Caterer selling laptops", "Registered for catering only"),
}
P, C, L = "proprietorship", "private_company", "llp"
# story, name, type, legal name, state, state code, PAN, what they supply, registered activities, what the bank returns, people
COMPANIES = [
    ("clean", "Juniper Stationers", C, "Juniper Stationers Private Limited", "Karnataka", "29", "AAACJ0000B", "Printer paper",
     ["Wholesale Business", "Paper and printing supplies"], "JUNIPER STATIONERS PVT LTD", ["Asha Pinto", "Rohit Nambiar"]),
    ("clean", "Marigold Uniforms", P, "Kavita Deshpande", "Maharashtra", "27", "BRTPD0000C", "Staff uniforms",
     ["Retail Business", "Tailoring and garments"], "MRS KAVITA DESHPANDE", ["Kavita Deshpande"]),
    ("clean", "Tidewater Cleaning", L, "Tidewater Cleaning LLP", "Tamil Nadu", "33", "AAGFT0000D", "Office cleaning",
     ["Cleaning and housekeeping services"], "TIDEWATER CLEANING LLP", ["Leena Joseph", "Arvind Rajan"]),
    ("clean", "Lantern Studio", C, "Lantern Studio Private Limited", "Kerala", "32", "AAHCL0000E", "Office lighting",
     ["Retail Business", "Lamps and light fittings"], "LANTERN STUDIO PRIVATE LIMITED", ["Diya Thomas", "Manu Varghese"]),
    ("wrong_document", "Copperleaf Furniture", C, "Copperleaf Furniture Private Limited", "Gujarat", "24", "AAFCC0000F",
     "Office desks", ["Factory / Manufacturing", "Wooden furniture"], "COPPERLEAF FURNITURE PVT LTD", ["Nisha Trivedi", "Parth Vyas"]),
    ("wrong_document", "Banyan Signals", C, "Banyan Signals Private Limited", "Delhi", "07", "AAJCB0000G", "Door entry systems",
     ["Wholesale Business", "Security and access systems"], "BANYAN SIGNALS PRIVATE LIMITED", ["Karan Suri", "Pooja Anand"]),
    ("brother", "Gokul Print Works", P, "Anjali Kulkarni", "Maharashtra", "27", "CDEPK0000H", "Printed brochures",
     ["Works Contract", "Printing services"], "MR SANJAY KULKARNI", ["Anjali Kulkarni"]),
    ("brother", "Roopa Flowers", P, "Roopa Menon", "Kerala", "32", "DEFPM0000J", "Flowers for the reception",
     ["Retail Business", "Fresh flowers and plants"], "MR ARUN MENON", ["Roopa Menon"]),
    ("caterer", "Spice Route Kitchens", C, "Spice Route Kitchens Private Limited", "Telangana", "36", "AAKCS0000K", "Laptops",
     ["Restaurant services", "Outdoor catering services"], "SPICE ROUTE KITCHENS PVT LTD", ["Farhan Ali", "Sneha Reddy"]),
    ("caterer", "Banquet Lane Foods", C, "Banquet Lane Foods Private Limited", "Karnataka", "29", "AALCB0000M", "Laptops",
     ["Outdoor catering services"], "BANQUET LANE FOODS PRIVATE LIMITED", ["Neha Shetty", "Vikram Rao"]),
]


def main():
    simulated = json.loads((DATA / "simulated.json").read_text("utf-8"))
    out, made = DATA / "demo", []
    for n, (story, name, kind, legal, state, code, pan, supplies, activities, holder, people) in enumerate(COMPANIES, 1):
        gstin = f"{code}{pan}1Z"
        gstin += ids.gstin_check_character(gstin)
        number, ifsc = f"7031{n:02}58{n:02}46", f"SIMB00003{n:02}"
        v = vendor(name, kind, legal, state, pan, gstin, supplies, number, ifsc, holder.removeprefix("MR ").removeprefix("MRS "), people=people)
        form, papers = v["form"], {slot: found[0]["fields"] for slot, found in v["files"].items()}
        folder = name.lower().replace(" ", "-")
        (out / folder).mkdir(parents=True, exist_ok=True)

        def save(filename, content):
            (out / folder / filename).write_bytes(content)
            return filename

        card = jpeg(pan_card(form, papers["pan_card"], seed=40 + n))
        certificate = save("gst_certificate.pdf", gst_pdf(form, papers["gst_certificate"]))
        files = {"gst_certificate": certificate, "pan_card": save("pan_card.jpg", card),
                 "bank_proof": save("cheque.jpg", jpeg(cheque(form, papers["bank_proof"], seed=40 + n)))}
        fix = None
        if story == "wrong_document":
            files["gst_certificate"] = save("scan_001.jpg", jpeg(pan_card(form, papers["pan_card"], seed=60 + n)))
            fix = {"when": "GST certificate", "label": "Add the GST certificate", "form": {}, "files": {"gst_certificate": certificate}}
        if story == "brother":
            own = {"account_number": f"7032{n:02}58{n:02}46", "ifsc": ifsc}
            paper = save("cheque_owner.jpg", jpeg(cheque(form, own | {"name": legal.upper()}, seed=80 + n)))
            fix = {"when": "account held by", "label": "Use the owner's account", "form": own, "files": {"bank_proof": paper}}
            simulated["bank"][f"{ifsc}:{own['account_number']}"] = {"valid": True, "name": f"MRS {legal.upper()}"}
        simulated["gst"][gstin] = {"status": "active", "legal_name": legal, "trade_name": name, "activities": activities}
        simulated["bank"][f"{ifsc}:{number}"] = {"valid": True, "name": holder}
        made.append({"id": folder, "story": story, "form": form, "files": files, "fix": fix})
    (out / "index.json").write_text(json.dumps({
        "stories": [{"id": k, "title": t, "about": a} for k, (t, a) in STORIES.items()], "vendors": made},
        indent=1, ensure_ascii=False), "utf-8")
    (DATA / "simulated.json").write_text(json.dumps(simulated, indent=2, ensure_ascii=False) + "\n", "utf-8")
    print(f"{len(made)} vendors in {out}")


if __name__ == "__main__":
    main()
