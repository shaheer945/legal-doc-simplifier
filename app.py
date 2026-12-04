"""Flask web app for the AI Legal Document Simplifier.

Run:  python3 app.py        then open  http://127.0.0.1:5000
Deploy (Render):  gunicorn app:app   (reads PORT from the environment)

What it does: upload a legal PDF (rental agreement, terms & conditions,
...) or paste legal text, and it explains the document in simple English,
flags the risky clauses, and pulls out the key numbers (rent, deposit,
notice period, ...). Everything is saved in a small SQLite database.
"""

import io
import os
from flask import Flask, request, jsonify

import database
from simplifier_engine import process_document, get_engine_info

app = Flask(__name__)
database.init_db()  # create documents.db on first start

MAX_PDF_BYTES = 5 * 1024 * 1024  # 5 MB upload limit

# A sample rental agreement (also used by the "Try a sample" button).
SAMPLE_TEXT = """RENTAL AGREEMENT

This Rental Agreement is made on 1 December 2026 between Mr. Rajesh Kumar (hereinafter called the Lessor) and Mr. Amit Verma (hereinafter called the Lessee).

The Lessor agrees to rent the flat at 12, Green Park, New Delhi (hereinafter called the premises) to the Lessee.

The monthly rent shall be Rs. 15,000 per month, payable on or before the 5th day of every month.

The Lessee shall pay a security deposit of Rs. 30,000 at the time of signing this agreement.

The security deposit is non-refundable and shall be forfeited if the Lessee leaves before the lock-in period ends.

The lock-in period of this agreement is 11 months.

The Lessee cannot terminate this agreement during the lock-in period.

Either party may terminate this agreement by giving one month notice in writing.

This agreement shall automatically renew for a further period of 11 months unless the Lessee gives notice 60 days before the expiry date.

The Lessor may terminate this agreement without notice if the rent is delayed by more than 7 days.

A late payment penalty of Rs. 500 per day shall be charged if the rent is not paid on time.

The Lessee shall bear the cost of all repairs to the premises, including major structural repairs.

The Lessee shall indemnify the Lessor against all losses and claims arising from the use of the premises.

Any dispute under this agreement shall be settled by arbitration in New Delhi.

This agreement shall be governed by the laws of India."""

NUMBER_LABELS = [
    ("monthly_rent", "Monthly rent"),
    ("security_deposit", "Security deposit"),
    ("lock_in_period", "Lock-in period"),
    ("notice_period", "Notice period"),
    ("late_payment_penalty", "Late-payment penalty"),
]

HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Legal Doc Simplifier — AI Project</title>
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { font-family: -apple-system, "Segoe UI", Roboto, Arial, sans-serif;
         background: #f4f7fa; color: #1f2937; }
  header { background: #0f2a44; color: #fff; padding: 28px 20px; }
  header h1 { font-size: 26px; }
  header h1 span { color: #2bc0ae; }
  header p { color: #c7d6e6; margin-top: 6px; font-size: 15px; }
  .wrap { max-width: 860px; margin: 0 auto; padding: 24px 16px 60px; }
  .card { background: #fff; border-radius: 14px; padding: 22px;
          box-shadow: 0 2px 10px rgba(15,42,68,.08); margin-bottom: 20px; }
  .card h2 { font-size: 18px; color: #0f2a44; margin-bottom: 12px; }
  .card h3 { font-size: 16px; color: #0f2a44; margin: 18px 0 10px; }
  textarea { width: 100%; min-height: 130px; border: 2px solid #dbe4ec;
             border-radius: 10px; padding: 14px; font-size: 15px;
             font-family: inherit; resize: vertical; }
  textarea:focus { outline: none; border-color: #0e9a8b; }
  input[type=file] { font-size: 15px; margin: 6px 0; }
  .row { display: flex; gap: 10px; flex-wrap: wrap; margin-top: 14px; align-items: center; }
  button.main { background: #0e9a8b; color: #fff; border: none; border-radius: 10px;
                padding: 12px 26px; font-size: 16px; font-weight: 700; cursor: pointer; }
  button.main:hover { background: #0b7a6e; }
  button.main:disabled { opacity: .6; cursor: wait; }
  .chip { background: #e8f3f1; color: #0b7a6e; border: none; border-radius: 999px;
          padding: 7px 14px; font-size: 13px; cursor: pointer; }
  .chip:hover { background: #cde9e5; }
  .muted { color: #5b6b7b; font-size: 14px; }
  .err { color: #b91c1c; font-size: 14px; margin-top: 10px; }
  #status { font-size: 13px; color: #0b7a6e; margin-top: 10px; }
  ul.simple { padding-left: 20px; }
  ul.simple li { margin-bottom: 8px; line-height: 1.5; font-size: 15px; }
  table { width: 100%; border-collapse: collapse; font-size: 14px; }
  th { text-align: left; color: #0f2a44; padding: 8px 6px;
       border-bottom: 2px solid #dbe4ec; }
  td { padding: 9px 6px; border-bottom: 1px solid #eef2f7; vertical-align: top;
       line-height: 1.45; }
  .sev { display: inline-block; border-radius: 6px; padding: 2px 9px;
         font-size: 12px; font-weight: 700; color: #fff; }
  .sev.High { background: #b91c1c; }
  .sev.Medium { background: #d97706; }
  .sev.Low { background: #0e7490; }
  .ok { color: #0b7a6e; font-weight: 700; }
  .disclaimer { background: #fef3c7; border-left: 5px solid #d97706;
                border-radius: 10px; padding: 12px 16px; margin-top: 18px;
                font-size: 14px; }
  .hist { font-size: 14px; padding: 10px 0; border-bottom: 1px solid #eef2f7; }
  .hist b { color: #0f2a44; }
  .badge { display: inline-block; background: #0f2a44; color: #fff; border-radius: 6px;
           padding: 2px 8px; font-size: 12px; margin-right: 6px; }
  .risky-badge { display: inline-block; background: #b91c1c; color: #fff;
                 border-radius: 6px; padding: 2px 8px; font-size: 12px; margin-left: 6px; }
  .divider { text-align: center; color: #5b6b7b; font-size: 14px; margin: 14px 0 4px; }
  ol.steps { padding-left: 20px; }
  ol.steps li { margin-bottom: 6px; line-height: 1.5; font-size: 15px; }
</style>
</head>
<body>
<header>
  <div class="wrap" style="padding:0 16px;">
    <h1>📄 Legal Doc <span>Simplifier</span></h1>
    <p>Upload a legal document or paste the text — get it explained in simple English, with risky clauses flagged.</p>
    <p id="engine" style="color:#2bc0ae;font-size:13px;margin-top:4px;"></p>
  </div>
</header>

<div class="wrap">
  <div class="card">
    <h2>📎 Upload a PDF or paste the text</h2>
    <p class="muted">Rental agreement, terms &amp; conditions, loan agreement — PDF up to 5 MB.</p>
    <div class="row">
      <input type="file" id="pdf" accept=".pdf,application/pdf">
    </div>
    <div class="divider">— or paste the legal text here —</div>
    <textarea id="text" placeholder="Paste the agreement text here..."></textarea>
    <div class="row">
      <button class="main" id="go" onclick="simplify()">✨ Simplify this document</button>
      <button class="chip" onclick="loadSample()">Try a sample rental agreement</button>
    </div>
    <div id="status"></div>
    <div class="err" id="err"></div>
  </div>

  <div class="card" id="result" style="display:none;">
    <h2>📋 Results for <span id="docname"></span></h2>
    <p class="muted" id="engineUsed"></p>

    <h3>🟢 In Simple English</h3>
    <ul class="simple" id="simplePoints"></ul>

    <h3>⚠️ Risky Clauses</h3>
    <div id="risky"></div>

    <h3>🔢 Key Numbers</h3>
    <table id="numbers"></table>

    <div class="disclaimer">⚠️ This is a study aid, not legal advice. For important decisions, please talk to a real lawyer.</div>
  </div>

  <div class="card">
    <h2>🕘 History (saved in the database)</h2>
    <div id="stats"><p class="muted">Loading…</p></div>
    <div id="history" style="margin-top:10px;"><p class="muted">Nothing yet — your simplified documents will appear here.</p></div>
  </div>

  <div class="card">
    <h2>🧠 How it works</h2>
    <ol class="steps">
      <li><b>Read:</b> the app reads your PDF or pasted text.</li>
      <li><b>Simplify:</b> hard legal words are replaced with simple words (offline), or the Groq AI explains it when a key is set.</li>
      <li><b>Check:</b> keyword rules flag risky clauses, and the key numbers (rent, deposit, notice period) are pulled out.</li>
      <li><b>Save:</b> everything is stored in the database, so you can open it again later.</li>
    </ol>
    <p class="muted" style="margin-top:10px;">Example of the glossary: <i>lessor → landlord (owner), lessee → tenant, hereinafter → from now on, indemnify → pay for the loss, forfeit → lose.</i></p>
  </div>
</div>

<script>
function esc(s) {
  return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
}
function loadSample() {
  fetch('/api/sample').then(function(r){ return r.json(); }).then(function(d) {
    document.getElementById('text').value = d.text;
    document.getElementById('pdf').value = '';
    document.getElementById('text').focus();
  });
}
function renderResult(d) {
  document.getElementById('result').style.display = 'block';
  document.getElementById('docname').textContent = d.name || 'your document';
  document.getElementById('engineUsed').textContent = '⚙️ Engine used: ' + d.engine;
  document.getElementById('simplePoints').innerHTML =
    d.simple_points.map(function(p){ return '<li>' + esc(p) + '</li>'; }).join('');
  var r = document.getElementById('risky');
  if (!d.risky.length) {
    r.innerHTML = '<p class="ok">✅ No risky clauses found in this document.</p>';
  } else {
    r.innerHTML = '<table><tr><th>Clause</th><th>Why it is risky</th><th>Level</th></tr>' +
      d.risky.map(function(x) {
        return '<tr><td>“' + esc(x.quote) + '”</td><td>' + esc(x.why) +
          '</td><td><span class="sev ' + esc(x.severity) + '">' + esc(x.severity) +
          '</span></td></tr>';
      }).join('') + '</table>';
  }
  document.getElementById('numbers').innerHTML =
    '<tr><th>What</th><th>Value</th></tr>' +
    d.numbers.map(function(n) {
      return '<tr><td>' + esc(n.label) + '</td><td>' + esc(n.value) + '</td></tr>';
    }).join('');
  document.getElementById('result').scrollIntoView({behavior: 'smooth'});
}
async function simplify() {
  const file = document.getElementById('pdf').files[0];
  const text = document.getElementById('text').value.trim();
  const err = document.getElementById('err');
  const status = document.getElementById('status');
  err.textContent = '';
  if (!file && !text) { err.textContent = 'Please upload a PDF or paste some text first.'; return; }
  if (file && file.size > 5 * 1024 * 1024) { err.textContent = 'That PDF is bigger than 5 MB. Please use a smaller file.'; return; }
  const btn = document.getElementById('go');
  btn.disabled = true; btn.textContent = 'Reading…';
  status.textContent = 'Reading the document → explaining in simple English → checking risky clauses → finding key numbers…';
  try {
    let r;
    if (file) {
      const fd = new FormData();
      fd.append('file', file);
      r = await fetch('/api/simplify', {method: 'POST', body: fd});
    } else {
      r = await fetch('/api/simplify', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({text: text})
      });
    }
    const d = await r.json();
    if (!r.ok) throw new Error(d.error || 'Something went wrong');
    renderResult(d);
    status.textContent = 'Done ✅  (saved to the database, id #' + d.saved_id + ')';
    showHistory();
  } catch (e) {
    err.textContent = e.message;
  }
  btn.disabled = false; btn.textContent = '✨ Simplify this document';
}
function showHistory() {
  fetch('/api/history').then(function(r){ return r.json(); }).then(function(d) {
    document.getElementById('stats').innerHTML =
      '<p style="font-size:16px;"><b>Total documents: ' + d.stats.total + '</b></p>' +
      '<p class="muted" style="margin-top:4px;">Total risky clauses found: ' + d.stats.total_risky + '</p>';
    const el = document.getElementById('history');
    if (!d.history.length) {
      el.innerHTML = '<p class="muted">Nothing yet — your simplified documents will appear here.</p>';
      return;
    }
    el.innerHTML = d.history.map(function(x) {
      return '<div class="hist"><b>' + esc(x.name) + '</b> <span class="badge">' + esc(x.source) +
        '</span>' + (x.risky_count ? '<span class="risky-badge">⚠️ ' + x.risky_count +
        ' risky clause' + (x.risky_count > 1 ? 's' : '') + '</span>' : '') +
        '<br><span class="muted">' + esc(x.created_at) + '</span>' +
        ' <button class="chip" style="float:right;" onclick="deleteOne(' + x.id + ')">Delete</button>' +
        ' <button class="chip" style="float:right;margin-right:6px;" onclick="viewOne(' + x.id + ')">View</button></div>';
    }).join('');
  });
}
function viewOne(id) {
  fetch('/api/document/' + id).then(function(r){ return r.json(); }).then(function(d) {
    if (d.error) return;
    renderResult(d);
  });
}
function deleteOne(id) {
  fetch('/api/history/' + id, {method: 'DELETE'}).then(function(){ showHistory(); });
}
fetch('/api/status').then(function(r){ return r.json(); }).then(function(d) {
  document.getElementById('engine').textContent =
    '⚙️ Engine: ' + d.engine.mode + '  •  ' + d.engine.model;
});
showHistory();
</script>
</body>
</html>
"""


def extract_pdf_text(file_bytes):
    """Read the text out of a PDF file. Returns the text (may be empty)."""
    from PyPDF2 import PdfReader

    reader = PdfReader(io.BytesIO(file_bytes))
    pages = []
    for page in reader.pages:
        try:
            pages.append(page.extract_text() or "")
        except Exception:
            continue
    return "\n".join(pages).strip()


def _numbers_list(numbers):
    """Turn the numbers dict into an ordered label/value list for the UI."""
    return [
        {"key": key, "label": label, "value": numbers.get(key, "not found in this document")}
        for key, label in NUMBER_LABELS
    ]


@app.route("/")
def home():
    return HTML


@app.route("/api/status")
def status():
    return jsonify({"status": "ok", "engine": get_engine_info()})


@app.route("/api/sample")
def sample():
    return jsonify({"text": SAMPLE_TEXT})


@app.route("/api/history")
def history():
    """Past documents, newest first — stored in the backend database."""
    return jsonify({
        "history": database.list_documents(50),
        "stats": database.get_stats(),
    })


@app.route("/api/document/<int:doc_id>")
def get_one(doc_id):
    doc = database.get_document(doc_id)
    if not doc:
        return jsonify({"error": "Not found."}), 404
    return jsonify({
        "id": doc["id"],
        "name": doc["name"],
        "source": doc["source"],
        "created_at": doc["created_at"],
        "simple_points": doc["simple_points"],
        "risky": doc["risky"],
        "risky_count": doc["risky_count"],
        "numbers": _numbers_list(doc["numbers"]),
        "engine": "saved result",
    })


@app.route("/api/history/<int:doc_id>", methods=["DELETE"])
def delete_history(doc_id):
    if database.delete_document(doc_id):
        return jsonify({"deleted": True})
    return jsonify({"error": "Not found."}), 404


@app.route("/api/simplify", methods=["POST"])
def simplify():
    """Accept a PDF upload (multipart 'file') or pasted text (JSON 'text').
    Returns the three result sections + saves the document."""
    text = ""
    name = "pasted text"
    source = "pasted text"

    if "file" in request.files and request.files["file"].filename:
        f = request.files["file"]
        name = f.filename
        source = "pdf"
        data = f.read()
        if len(data) > MAX_PDF_BYTES:
            return jsonify({"error": "That PDF is bigger than 5 MB. Please use a smaller file."}), 400
        if not name.lower().endswith(".pdf"):
            return jsonify({"error": "Please upload a PDF file."}), 400
        try:
            text = extract_pdf_text(data)
        except Exception:
            return jsonify({"error": "Could not read that PDF. Please try another file."}), 400
        if not text:
            return jsonify({"error": "No text found in this PDF. It may be a scanned image — please paste the text instead."}), 400
    else:
        data = request.get_json(force=True, silent=True) or {}
        text = (data.get("text") or "").strip()

    if not text:
        return jsonify({"error": "Please upload a PDF or paste some text first."}), 400

    result = process_document(text)
    saved_id = database.save_document(name, source, text, result)
    return jsonify({
        "saved_id": saved_id,
        "name": name,
        "source": source,
        "simple_points": result["simple_points"],
        "risky": result["risky"],
        "risky_count": result["risky_count"],
        "numbers": _numbers_list(result["numbers"]),
        "engine": result["engine"],
    })


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    print("Legal Doc Simplifier running at http://127.0.0.1:%d" % port)
    app.run(host="127.0.0.1", port=port, debug=False)
