# AI Legal Document Simplifier

Upload a legal document (rental agreement, terms & conditions, loan
agreement, ...) or paste the text — the app explains it in simple English,
flags the risky clauses, and pulls out the key numbers (rent, deposit,
lock-in period, notice period, late-payment penalty). Everything is saved
in a small SQLite database so you can open past documents again.

## What it does

1. **In Simple English** — the document explained section by section in
   plain, simple bullet points.
2. **Risky Clauses** — a table of clauses that could be bad for the reader
   (for example non-refundable deposit, auto-renewal, termination without
   notice, tenant pays for all repairs), each with the reason in simple
   words and a severity level (High / Medium / Low).
3. **Key Numbers** — monthly rent, security deposit, lock-in period,
   notice period and late-payment penalty, pulled out automatically.
   If a number is not in the document, the app says so honestly instead
   of guessing.

## How it works

- **Offline mode (no key needed):** a built-in plain-English glossary
  rewrites hard legal words — *lessor → landlord (owner), lessee →
  tenant, hereinafter → from now on, indemnify → pay for the loss,
  forfeit → lose, arbitration → settling a fight outside court* — and
  keyword rules find the risky clauses.
- **AI mode (optional):** set a free Groq API key and the Groq model
  `llama-3.1-8b-instant` writes the simple explanation and judges the
  risky clauses. If the AI call fails for any reason, the app falls back
  to the offline engine, so it always works.
- The home page shows which engine is active: "AI (Groq)" or
  "Offline simplifier".

## Files

| File | What it does |
| --- | --- |
| `app.py` | The Flask web app: pages, upload, API, PDF reading |
| `simplifier_engine.py` | The brain: glossary, risky-clause rules, number extraction, Groq AI |
| `database.py` | SQLite backend (`documents.db`, created automatically on first run) |
| `requirements.txt` | The 4 packages the app needs |
| `README.md` | This file |

## Run it on your computer

```bash
pip install -r requirements.txt
python app.py
```

Then open http://127.0.0.1:5000 in your browser.

To use the AI mode, set your free Groq key first (the app works fully
without it):

```bash
# Mac / Linux
export GROQ_API_KEY=your_key_here
python app.py

# Windows (PowerShell)
$env:GROQ_API_KEY="your_key_here"
python app.py
```

## Deploy it on Render (free)

1. Push this folder to a GitHub repository.
2. On Render: **New → Web Service** → pick the repository.
3. Build command: `pip install -r requirements.txt`
4. Start command: `gunicorn app:app`
5. Plan: **Free**.

The app reads the `PORT` from the environment, so it works on Render
without any change.

## Honest notes

- **This is a study aid, not legal advice.** The app explains documents
  in simple words to help you understand them. For important decisions
  (signing a real agreement, a court matter), please talk to a real lawyer.
- The app never invents facts: if a number or a clause is not in the
  document, it says "not found in this document".
- No accuracy or benchmark numbers are claimed anywhere — the risky-clause
  check is a keyword-rule system, and the numbers are read straight out
  of the document with regular expressions.
- PDF uploads are limited to 5 MB. Scanned-image PDFs (no text layer)
  cannot be read — paste the text instead in that case.
