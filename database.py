"""SQLite backend for the AI Legal Document Simplifier.

Every document the system simplifies is stored in a small database file
(`documents.db`, next to this file) so past work is not lost when the page
is closed. No extra software is needed — SQLite is built into Python.

Table `documents`:
    id, created_at, name, source ('pdf' or 'pasted text'),
    text (full document text), simple_points (JSON), risky (JSON),
    numbers (JSON), risky_count
"""

import json
import os
import sqlite3
from datetime import datetime

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "documents.db")


def _connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    """Create the table if it does not exist yet."""
    conn = _connect()
    conn.execute(
        """CREATE TABLE IF NOT EXISTS documents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL,
            name TEXT NOT NULL,
            source TEXT NOT NULL,
            text TEXT NOT NULL,
            simple_points TEXT NOT NULL,
            risky TEXT NOT NULL,
            numbers TEXT NOT NULL,
            risky_count INTEGER NOT NULL DEFAULT 0
        )"""
    )
    conn.commit()
    conn.close()


def save_document(name, source, text, result):
    """Save one simplified document. Returns the new row id."""
    init_db()
    conn = _connect()
    cur = conn.execute(
        """INSERT INTO documents
           (created_at, name, source, text, simple_points, risky, numbers,
            risky_count)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            name,
            source,
            text,
            json.dumps(result.get("simple_points", [])),
            json.dumps(result.get("risky", [])),
            json.dumps(result.get("numbers", {})),
            result.get("risky_count", 0),
        ),
    )
    conn.commit()
    row_id = cur.lastrowid
    conn.close()
    return row_id


def list_documents(limit=50):
    """Newest first. Each row is a dict with summary fields only
    (the full text is loaded on demand by get_document)."""
    init_db()
    conn = _connect()
    rows = conn.execute(
        "SELECT id, created_at, name, source, risky_count FROM documents "
        "ORDER BY id DESC LIMIT ?",
        (limit,),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_document(doc_id):
    """Full row, with the JSON fields parsed back into Python objects."""
    init_db()
    conn = _connect()
    row = conn.execute(
        "SELECT * FROM documents WHERE id = ?", (doc_id,)
    ).fetchone()
    conn.close()
    if not row:
        return None
    doc = dict(row)
    for key in ("simple_points", "risky", "numbers"):
        try:
            doc[key] = json.loads(doc[key])
        except (ValueError, TypeError):
            doc[key] = [] if key != "numbers" else {}
    return doc


def delete_document(doc_id):
    init_db()
    conn = _connect()
    cur = conn.execute("DELETE FROM documents WHERE id = ?", (doc_id,))
    conn.commit()
    deleted = cur.rowcount
    conn.close()
    return deleted > 0


def get_stats():
    """Small numbers for the dashboard: total documents, total risky clauses."""
    init_db()
    conn = _connect()
    total = conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
    total_risky = conn.execute(
        "SELECT COALESCE(SUM(risky_count), 0) FROM documents"
    ).fetchone()[0]
    conn.close()
    return {"total": total, "total_risky": total_risky}
