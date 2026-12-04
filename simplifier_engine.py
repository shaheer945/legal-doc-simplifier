"""Simplification engine for the AI Legal Document Simplifier.

What this file does (in plain words):
    1. Reads a legal document (rental agreement, terms & conditions, ...).
    2. Explains it in simple English, section by section.
    3. Finds risky clauses — parts that could be bad for the reader.
    4. Pulls out the important numbers (rent, deposit, notice period, ...).

Two modes:
    * AI mode — if a GROQ_API_KEY is set, the Groq free-tier API
      (llama-3.1-8b-instant) writes the simple explanation and judges the
      risky clauses.
    * Offline mode — no key, no internet needed. A built-in plain-English
      glossary rewrites the hard legal words, and keyword rules find the
      risky clauses. The app always works in this mode.

The engine never invents facts: if a number or a clause is not in the
document, the answer is "not found in this document".
"""

import json
import os
import re

import requests

GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"
GROQ_MODEL = "llama-3.1-8b-instant"

NOT_FOUND = "not found in this document"

# ------------------------------------------------------------------ glossary
# Hard legal word  ->  simple words. Long phrases are matched first.
GLOSSARY = {
    "hereinafter": "from now on",
    "pursuant to": "as per",
    "notwithstanding": "even if",
    "aforementioned": "mentioned before",
    "hereby": "by this document",
    "herein": "in this document",
    "hereof": "of this document",
    "hereunder": "under this agreement",
    "hereafter": "after this",
    "whereas": "because",
    "indemnify": "pay for the loss",
    "arbitration": "settling a fight outside court",
    "commencement": "start",
    "per annum": "per year",
    "lessor": "landlord (owner)",
    "lessee": "tenant",
    "premises": "the house / flat",
    "tenancy": "rent agreement",
    "terminate": "end",
    "termination": "ending",
    "evict": "ask to leave the house",
    "eviction": "asking to leave the house",
    "liable": "responsible",
    "breach": "breaking the rule",
    "forfeit": "lose",
    "forfeited": "lost",
    "shall": "must",
    "hereby": "by this document",
    "hereinbefore": "mentioned before",
    "ab initio": "from the start",
    "force majeure": "an event nobody can control (like a flood)",
    "jurisdiction": "which court can decide",
    "hereunder": "under this agreement",
}

# Compile the glossary into one regex, longest terms first, whole words only.
_GLOSSARY_RE = re.compile(
    r"\b(" + "|".join(re.escape(k) for k in sorted(GLOSSARY, key=len, reverse=True)) + r")\b",
    re.IGNORECASE,
)


def _apply_glossary(sentence):
    """Replace hard legal words with simple words."""
    return _GLOSSARY_RE.sub(lambda m: GLOSSARY[m.group(0).lower()], sentence)


# Words with a full stop that are NOT the end of a sentence
# ("Mr. Rajesh" and "Rs. 15,000" must not be split in two).
_ABBR = {
    "Mr.": "Mr\x01", "Mrs.": "Mrs\x01", "Ms.": "Ms\x01", "Dr.": "Dr\x01",
    "Rs.": "Rs\x01", "No.": "No\x01", "e.g.": "eg\x01", "i.e.": "ie\x01",
    "St.": "St\x01",
}


def split_sentences(text):
    """Split a document into clean sentences."""
    text = re.sub(r"\s+", " ", text or "").strip()
    if not text:
        return []
    for k, v in _ABBR.items():
        text = text.replace(k, v)
    parts = re.split(r"(?<=[.!?])\s+", text)
    out = []
    for p in parts:
        p = p.strip()
        if len(p) >= 15:  # skip titles and tiny fragments
            for k, v in _ABBR.items():
                p = p.replace(v, k)
            out.append(p)
    return out


# ---------------------------------------------------------------- risky rules
# Each rule: keyword patterns -> why it is risky (simple words) + severity.
# Rules are checked in order; a sentence is used by the first rule only.
RISKY_RULES = [
    {
        "key": "non_refundable_deposit",
        "patterns": [r"non[- ]refundable"],
        "severity": "High",
        "why": "You will not get your deposit back, even if you leave early.",
    },
    {
        "key": "deposit_forfeited",
        "patterns": [r"deposit[^.]{0,60}?forfeit", r"forfeit[^.]{0,60}?deposit"],
        "severity": "High",
        "why": "You can lose your full security deposit.",
    },
    {
        "key": "terminate_without_notice",
        "patterns": [
            # "without notice" and variants: without prior notice,
            # without any notice, without any prior notice.
            r"terminat[^.]{0,60}?without (?:any )?(?:prior )?notice",
            r"without (?:any )?(?:prior )?notice[^.]{0,60}?terminat",
        ],
        "severity": "High",
        "why": "The landlord can ask you to leave without giving you time to prepare.",
    },
    {
        "key": "landlord_enter_anytime",
        "patterns": [
            r"enter the (premises|house|flat) at any time",
            r"(landlord|lessor) may enter[^.]{0,50}?any time",
        ],
        "severity": "High",
        "why": "The landlord can enter your home without asking you first.",
    },
    {
        "key": "eviction_without_court",
        "patterns": [
            r"evict[^.]{0,60}?without[^.]{0,30}?court",
            r"vacate[^.]{0,50}?without notice",
        ],
        "severity": "High",
        "why": "You can be asked to leave without a court order.",
    },
    {
        "key": "auto_renewal",
        "patterns": [r"automatically renew", r"auto[- ]renew"],
        "severity": "Medium",
        "why": "The agreement continues by itself unless you say no in time.",
    },
    {
        "key": "lock_in",
        "patterns": [
            r"cannot terminate[^.]{0,60}?lock[-\s]?in",
            r"cannot leave[^.]{0,60}?lock[-\s]?in",
            r"lock[-\s]?in period[^.]{0,60}?cannot",
        ],
        "severity": "Medium",
        "why": "You cannot leave before this time ends, or you pay a penalty.",
    },
    {
        "key": "tenant_cannot_terminate",
        "patterns": [r"lessee cannot terminate", r"tenant cannot terminate",
                     r"lessee shall not terminate"],
        "severity": "Medium",
        "why": "You cannot end the agreement early, even if you need to leave.",
    },
    {
        "key": "tenant_all_repairs",
        "patterns": [
            r"(lessee|tenant) shall bear[^.]{0,60}?repair",
            r"cost of all repairs",
            r"(lessee|tenant)[^.]{0,40}?all repairs",
        ],
        "severity": "Medium",
        "why": "You must pay for all repairs, even big and costly ones.",
    },
    {
        "key": "late_penalty",
        "patterns": [r"late (payment )?penalty", r"penalty[^.]{0,40}?late",
                     r"late fee"],
        "severity": "Medium",
        "why": "You must pay extra money if your rent is even a little late.",
    },
    {
        "key": "rent_increase_anytime",
        "patterns": [
            r"rent may be increased",
            r"increase the rent at any time",
            r"rent shall be increased",
        ],
        "severity": "Medium",
        "why": "Your rent can go up without a fixed limit.",
    },
    {
        "key": "arbitration_only",
        "patterns": [r"arbitration"],
        "severity": "Medium",
        "why": "If there is a fight, you cannot go to a normal court; a private person decides.",
    },
    {
        "key": "no_maintenance",
        "patterns": [
            r"(lessor|landlord) shall not be responsible[^.]{0,50}?maintenance",
            r"no maintenance",
        ],
        "severity": "Low",
        "why": "The landlord will not fix things in the house.",
    },
]

_SEVERITY_ORDER = {"High": 0, "Medium": 1, "Low": 2}


def find_risky_clauses(text):
    """Keyword-based risky-clause detection. Returns a list of dicts:
    {quote, why, severity}. One row per rule, worst severity first."""
    sentences = split_sentences(text)
    found = []
    used = set()  # sentence index already used by an earlier rule
    for rule in RISKY_RULES:
        for i, s in enumerate(sentences):
            if i in used:
                continue
            low = s.lower()
            if any(re.search(p, low) for p in rule["patterns"]):
                quote = s if len(s) <= 180 else s[:177] + "..."
                found.append({
                    "quote": quote,
                    "why": rule["why"],
                    "severity": rule["severity"],
                })
                used.add(i)
                break
    found.sort(key=lambda r: _SEVERITY_ORDER.get(r["severity"], 9))
    return found


# ---------------------------------------------------------------- key numbers
NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11,
    "twelve": 12, "fifteen": 15, "thirty": 30, "sixty": 60, "ninety": 90,
}
_NUM = r"(\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|thirty|sixty|ninety)"
_UNIT = r"(months|month|years|year|days|day)"
MONEY_RE = re.compile(r"(?:₹|Rs\.?|INR)\s*([\d,]+(?:\.\d{1,2})?)", re.IGNORECASE)


def _num_value(token):
    token = token.lower()
    if token.isdigit():
        return int(token)
    return NUMBER_WORDS.get(token)


# Keyword groups for classifying a money amount: the NEAREST keyword
# BEFORE the amount in its own sentence decides what the amount is.
# ("The monthly rent is Rs. 12000, and the security deposit is Rs. 24000"
# must give rent 12000 and deposit 24000 — a whole-sentence check would
# see "deposit" in that sentence and wrongly give both amounts to it.)
_AMOUNT_KEYWORDS = [
    ("penalty", ["penalt", "late fee", "late payment"]),
    ("deposit", ["deposit", "security"]),
    ("rent", ["rent", "per month"]),
]


def _classify_amount(sentence, amount_start, amount_end):
    """Classify one money amount by the nearest relevant keyword before it
    in the same sentence; if no keyword sits before it, use the nearest
    keyword after it. Returns 'penalty', 'deposit', 'rent', or None."""
    low = sentence.lower()
    before = low[:amount_start]
    best = None  # (end position of the keyword, category)
    for category, kws in _AMOUNT_KEYWORDS:
        for kw in kws:
            pos = before.rfind(kw)
            if pos != -1:
                end = pos + len(kw)
                if best is None or end > best[0]:
                    best = (end, category)
    if best is not None:
        return best[1]
    after = low[amount_end:]
    best = None  # (start position of the keyword, category)
    for category, kws in _AMOUNT_KEYWORDS:
        for kw in kws:
            pos = after.find(kw)
            if pos != -1 and (best is None or pos < best[0]):
                best = (pos, category)
    if best is not None:
        return best[1]
    return None


def _fmt_money(value, unit=""):
    text = "Rs. {:,}".format(int(round(value)))
    return (text + " " + unit).strip() if unit else text


def _find_period(text, keyword):
    """First 'number + unit' right next to a keyword (e.g. 'one month
    notice', 'lock-in period of 11 months'). The number must sit next to
    the keyword, so a stray number elsewhere in the sentence is ignored.
    Returns a string like '1 month'."""
    sentences = split_sentences(text)
    if keyword == "lock-in":
        patterns = [r"lock[-\s]?in[^.]{0,80}?" + _NUM + r"\s*" + _UNIT]
    else:  # "notice"
        patterns = [
            _NUM + r"\s*" + _UNIT + r"\s+notice",
            r"notice\s+(?:of\s+)?" + _NUM + r"\s*" + _UNIT,
        ]
    for s in sentences:
        for p in patterns:
            m = re.search(p, s, re.IGNORECASE)
            if not m:
                continue
            value = _num_value(m.group(1))
            unit = m.group(2).lower()
            if value is None:
                continue
            if unit.endswith("s") and value == 1:
                unit = unit[:-1]
            return "%d %s" % (value, unit)
    return None


def extract_key_numbers(text):
    """Pull out the important figures. Missing ones are reported honestly."""
    flat = re.sub(r"\s+", " ", text or "")
    rent = deposit = penalty = None

    # Work out which sentence each amount sits in, so a number is judged
    # only by the words in its own sentence (not the next sentence).
    sentences = split_sentences(flat)
    spans = []
    pos = 0
    for s in sentences:
        idx = flat.find(s, pos)
        if idx == -1:
            continue
        spans.append((idx, idx + len(s), s))
        pos = idx + len(s)

    for m in MONEY_RE.finditer(flat):
        try:
            value = float(m.group(1).replace(",", ""))
        except ValueError:
            continue
        start, end = m.span()
        sent = ""
        sent_start = None
        for a, b, s in spans:
            if a <= start < b:
                sent = s
                sent_start = a
                break
        if not sent:
            sent = flat[max(0, start - 60):end + 60]
        window = sent.lower()
        after = flat[end:end + 40].lower()
        unit = ""
        if "per day" in after:
            unit = "per day"
        elif "per month" in after:
            unit = "per month"
        if sent_start is not None:
            category = _classify_amount(sent, start - sent_start,
                                        end - sent_start)
        else:
            category = None
        if category is None:
            # Fall back to the whole-sentence keyword check (old behaviour).
            if ("penalt" in window or "late fee" in window
                    or "late payment" in window):
                category = "penalty"
            elif "deposit" in window or "security" in window:
                category = "deposit"
            elif "rent" in window or "per month" in window:
                category = "rent"
        if category == "penalty" and penalty is None:
            penalty = _fmt_money(value, unit)
        elif category == "deposit" and deposit is None:
            deposit = _fmt_money(value, unit)
        elif category == "rent" and rent is None:
            rent = _fmt_money(value, unit)

    lock_in = _find_period(flat, "lock-in")
    notice = _find_period(flat, "notice")

    return {
        "monthly_rent": rent or NOT_FOUND,
        "security_deposit": deposit or NOT_FOUND,
        "lock_in_period": lock_in or NOT_FOUND,
        "notice_period": notice or NOT_FOUND,
        "late_payment_penalty": penalty or NOT_FOUND,
    }


# ------------------------------------------------------- simple English (offline)
def _doc_type_intro(text):
    low = (text or "").lower()
    if "rental agreement" in low or "lease" in low or "tenancy" in low:
        return "This is a rental agreement between a landlord (owner) and a tenant."
    if "terms and conditions" in low:
        return "These are the terms and conditions of a service."
    if "employment" in low:
        return "This is an employment agreement between a company and an employee."
    if "loan" in low:
        return "This is a loan agreement between a lender and a borrower."
    return "This is a legal document."


def simplify_offline(text):
    """Simple-English explanation without any AI: glossary + one bullet
    per sentence."""
    sentences = split_sentences(text)
    points = [_doc_type_intro(text)]
    for s in sentences:
        simple = _apply_glossary(s).strip()
        simple = re.sub(r"\s+", " ", simple)
        if simple:
            simple = simple[0].upper() + simple[1:]
        if len(simple) > 200:
            simple = simple[:197] + "..."
        points.append(simple)
        if len(points) >= 26:  # keep the page readable
            break
    return points


# ---------------------------------------------------------------- Groq (AI)
def groq_available():
    return bool(os.environ.get("GROQ_API_KEY"))


def groq_simplify(text):
    """Ask Groq to explain the document. Returns a dict or None on any
    failure (the caller then falls back to the offline engine)."""
    key = os.environ.get("GROQ_API_KEY")
    if not key:
        return None
    prompt = (
        "You explain legal documents in very simple English for a student. "
        "Read the document below and reply with JSON only, no other text. "
        "The JSON must have exactly two keys: "
        "\"simple_points\" (a list of short, simple bullet points, one per "
        "section of the document, plain words, no legal jargon) and "
        "\"risky\" (a list of objects with keys \"quote\" (a short quote of "
        "the clause from the document), \"why\" (why it is risky, in simple "
        "words) and \"severity\" (one of High, Medium or Low)). "
        "Only use facts from the document. If a clause is not in the "
        "document, do not invent it. Document:\n\n" + text[:6000]
    )
    try:
        r = requests.post(
            GROQ_API_URL,
            headers={"Authorization": "Bearer " + key,
                     "Content-Type": "application/json"},
            json={
                "model": GROQ_MODEL,
                "temperature": 0.2,
                "messages": [
                    {"role": "system",
                     "content": "You explain legal documents in very simple "
                                "English. You always reply with JSON only."},
                    {"role": "user", "content": prompt},
                ],
            },
            timeout=30,
        )
        r.raise_for_status()
        content = r.json()["choices"][0]["message"]["content"].strip()
        if content.startswith("```"):
            content = re.sub(r"^```(?:json)?\s*", "", content)
            content = re.sub(r"\s*```$", "", content)
        data = json.loads(content)
        points = [str(p).strip() for p in data.get("simple_points", []) if str(p).strip()]
        risky = []
        for row in data.get("risky", []) or []:
            sev = str(row.get("severity", "Medium")).strip().capitalize()
            if sev not in ("High", "Medium", "Low"):
                sev = "Medium"
            risky.append({
                "quote": str(row.get("quote", "")).strip(),
                "why": str(row.get("why", "")).strip(),
                "severity": sev,
            })
        if not points:
            return None
        return {"simple_points": points, "risky": risky}
    except Exception:
        return None


def get_engine_info():
    if groq_available():
        return {"mode": "AI (Groq)", "model": GROQ_MODEL}
    return {"mode": "Offline simplifier", "model": "built-in glossary + rules"}


# ------------------------------------------------------------------ pipeline
def process_document(text):
    """Full pipeline: simple English -> risky clauses -> key numbers."""
    numbers = extract_key_numbers(text)
    simple_points = simplify_offline(text)
    risky = find_risky_clauses(text)
    engine = "Offline simplifier"
    if groq_available():
        ai = groq_simplify(text)
        if ai is not None:
            simple_points = ai["simple_points"]
            # Use the AI's risky list if it found any, else keep offline ones.
            if ai["risky"]:
                ai["risky"].sort(key=lambda r: _SEVERITY_ORDER.get(r["severity"], 9))
                risky = ai["risky"]
            engine = "AI (Groq)"
    return {
        "simple_points": simple_points,
        "risky": risky,
        "risky_count": len(risky),
        "numbers": numbers,
        "engine": engine,
    }


if __name__ == "__main__":
    demo = (
        "This Rental Agreement is made between Mr. Rajesh Kumar (hereinafter "
        "called the Lessor) and Mr. Amit Verma (hereinafter called the Lessee). "
        "The monthly rent shall be Rs. 15,000 per month. "
        "The security deposit of Rs. 30,000 is non-refundable. "
        "The lock-in period is 11 months. "
        "Either party may terminate this agreement by giving one month notice. "
        "The Lessor may terminate this agreement without notice if rent is delayed. "
        "A late payment penalty of Rs. 500 per day shall apply."
    )
    import pprint
    pprint.pprint(process_document(demo))
