# Arka: Vendor Onboarding

Arka is a web application that takes a new vendor from application to decision. It reads the vendor's documents, checks the details against registration and bank records, and marks the case approved, pending or rejected. The reason is saved with every case.

**Live application:** https://getarka.vercel.app

This is a submission for Zamp's AI Solutions Analyst case study, problem statement 2 (vendor onboarding).

## Trying it

No account is needed. Each visitor works on a separate copy of the data.

**As a vendor:** select **Try as vendor**, choose a sample under **Use a sample vendor**, and select **Send application**.

**As an approver:** select **Try as approver**, then **Check a sample vendor** to watch a run from start to finish.

| Sample | Result |
| --- | --- |
| Everything in order | Approved |
| No GST certificate | The vendor is asked for the correct document |
| Brother's bank account | The vendor is asked for an account in the owner's or business's name |
| Caterer selling laptops | Sent to the approver |

## How it works

```mermaid
flowchart LR
    A[Onboarding form] --> B[Document reading]
    B --> C[Verification]
    C --> D{Decision policy}
    D --> E[Approved]
    D --> F[Pending: vendor]
    D --> G[Pending: approver]
    D --> H[Rejected]
    F -->|Reply| C
```

1. The vendor fills in one form and uploads a GST certificate, a PAN card, and a cancelled cheque or bank letter. Details are copied from each file into the form. The vendor types the account number.
2. The AI reads the documents without seeing what was typed in the form.
3. Python code compares names, numbers and bank details across the form, documents and records.
4. A fixed policy turns the check results into a status.
5. Vendors can correct their details or reply with a message, and the case is checked again.

### Who does what

| Component | Responsibility |
| --- | --- |
| AI model (Google Gemini) | Reads documents, interprets messages, and compares the goods offered with the registered activity |
| Verification rules | Compare the details and record the evidence for each check |
| Decision policy | Sets the status in a fixed order. The AI cannot approve a vendor |
| Approver | Handles escalated cases, and can change earlier decisions with a written reason |

## Exceptions covered

| Scenario | Treatment |
| --- | --- |
| Bank account held by a relative of the owner | Correct account requested, escalated after two replies |
| Bank account held by a director | Escalated |
| Goods outside the registered activity | Escalated, with the item identified |
| Incorrect document uploaded | Correct document requested |
| GSTIN cancelled or suspended | Cancelled: rejected. Suspended: escalated |
| Change of bank account requested by message | Account unchanged, approval withheld |
| Hidden instructions in a document | Escalated |

## What is simulated

GSTIN, company, Udyam and bank account lookups use a fictitious registry. The PAN is compared with the GSTIN and the PAN card. A real deployment would use a verification provider such as Cashfree, by replacing the four functions in [`lookups.py`](backend/app/lookups.py). Document reading, verification and decisions run live.

## Known limitations

- The comparison of goods with the registered activity relies on AI and may be incorrect.
- Forged documents consistent with registry and bank records would not be detected.
- Vendor details are not monitored after approval.
- Vendors outside India are always reviewed by a person, as only formats can be verified.

## Technology

| Part | Used |
| --- | --- |
| Backend | Python 3.12, FastAPI, SQLite |
| Frontend | HTML, CSS and JavaScript, with no build step |
| AI | Gemini 3.5 Flash Lite, with 3.1 Flash Lite as backup and Helium for a second reading |
| Hosting | Oracle Cloud server, reached through a Vercel address |

## Repository

| Path | Contents |
| --- | --- |
| `backend/app/checks.py` | Verification rules |
| `backend/app/decide.py` | Decision policy |
| `backend/app/names.py` | Matching of business and personal names |
| `backend/app/gemini.py` | Document reading and message interpretation |
| `backend/app/cases.py` | Case flow from submission to decision |
| `backend/app/lookups.py` | Simulated registry and bank lookups |
| `backend/data/` | Fictitious registry, and the sample vendors offered in the demo |
| `backend/samples/` | Sample cases with their documents, and scripts that run them |
| `backend/tests/` | Automated tests |
| `frontend/` | Vendor, approver and admin screens |
| `deploy/` | Server setup scripts |

## Running it locally

1. Install the packages. Python 3.12 is required.

   ```
   cd backend
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.lock.txt
   ```

   On macOS or Linux, use `source .venv/bin/activate` in place of the third line.

2. Copy `.env.example` to `.env`. Add a `GEMINI_API_KEY` from Google AI Studio and set `DEMO=true`. Without a key, every case goes to a person.

3. Optional: load the ten sample cases shown to approvers. This uses about 60 AI requests.

   ```
   python -m samples.seed_demo
   ```

4. Start the server and open http://localhost:8000.

   ```
   uvicorn app.main:app
   ```

### Tests

Run from the `backend` folder. No API key is needed.

```
python -m pytest
```
