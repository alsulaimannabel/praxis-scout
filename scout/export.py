"""CRM-ready export (JSON and CSV). Shape matches the owner's CRM batch upsert.

No CRM API is called here. The owner imports the file later.
"""
import csv
import io
import json
import re
import unicodedata


def slug(text):
    text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    text = re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-").lower()
    return text[:48] or "praxis"


FIELDS = ["id", "name", "company", "city", "segment", "email", "website",
          "score", "approved_draft", "sources"]


def rows_from_run(run):
    rows = []
    for p in run.get("practices", []):
        draft = p.get("draft") or {}
        approved = draft.get("status") == "approved"
        text = ""
        if approved:
            text = f"Betreff: {draft.get('subject','')}\n\n{draft.get('body','')}"
        rows.append({
            "id": "SCOUT-" + slug(p.get("name", "")),
            "name": p.get("name", ""),
            "company": "SpitalVerse",
            "city": p.get("city", run.get("city", "")),
            "segment": p.get("segment", run.get("specialty", "")),
            "email": p.get("public_email", "") or "",
            "website": p.get("website", ""),
            "score": p.get("score", {}).get("total", ""),
            "approved_draft": text,
            "sources": " | ".join(sorted({c.get("url", "") for c in p.get("claims", []) if c.get("url")})),
        })
    return rows


def to_json(run):
    return json.dumps(rows_from_run(run), ensure_ascii=False, indent=2)


def to_csv(run):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=FIELDS)
    w.writeheader()
    for r in rows_from_run(run):
        w.writerow(r)
    return buf.getvalue()


def to_eml(practice, sender="hello@example.com"):
    """An RFC 822 style draft. It is a file, not a sent mail."""
    d = practice.get("draft") or {}
    to = practice.get("public_email") or ""
    lines = [
        f"From: {sender}",
        f"To: {to}",
        f"Subject: {d.get('subject','')}",
        "X-Unsent: 1",
        "Content-Type: text/plain; charset=utf-8",
        "",
        d.get("body", ""),
        "",
    ]
    return "\r\n".join(lines)
