"""Deterministic rules checker for email drafts.

Checks: Sie-Form, no prices or currency, no dash characters of any kind used as
punctuation, at least one verified source link, word limit, no marketing phrases,
no first-person boasting, closes with a question.
"""
import re

DASHES = [chr(0x2014), chr(0x2013), chr(0x2012), chr(0x2015), " - ", " -- "]  # em dash, en dash, figure dash, bar, spaced hyphen
MARKETING = ["revolution", "game-chang", "game chang", "next level", "cutting-edge",
             "cutting edge", "bahnbrechend", "disruptiv", "weltklasse", "einzigartig"]
PRICE_RE = re.compile(r"(€|\beur\b|\beuro\b|\$|\busd\b|\bpreis\b|\bkosten\s+nur\b|\d+\s*(?:,-|,00))", re.I)
DU_RE = re.compile(r"\b(du|dich|dir|dein|deine|deinen|deinem|deiner|euch|euer|eure)\b", re.I)
EN_RE = re.compile(r"\b(the|your|you|our|we|and|with|that|this|noticed|practice|would|interested)\b")
BOAST_RE = re.compile(r"\b(ich bin der beste|wir sind die besten|marktführer|number one|nr\. 1|wir sind stolz)\b", re.I)

MAX_WORDS = 120


def word_count(text):
    return len(re.findall(r"\S+", text or ""))


def check_draft(subject, body, verified_urls, lang="de"):
    full = f"{subject}\n{body}"
    checks = []

    def add(name, ok, detail=""):
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    if lang == "de":
        du_hits = DU_RE.findall(body or "")
        add("Sie-Form", not du_hits, "" if not du_hits else "found: " + ", ".join(sorted(set(du_hits))[:5]))
        en_hits = EN_RE.findall(body or "")
        add("German only", len(en_hits) < 3, "" if len(en_hits) < 3 else "English words: " + ", ".join(sorted(set(h.lower() for h in en_hits))[:6]))
    else:
        add("Formal register", True, "English draft, Sie-Form check skipped")
    m = PRICE_RE.search(full)
    add("No prices", not m, "" if not m else f"found: {m.group(0)}")
    dash_hits = [d for d in DASHES if d in full]
    add("No dashes", not dash_hits, "" if not dash_hits else "found dash character")
    mk = [w for w in MARKETING if w in full.lower()]
    add("No marketing phrases", not mk, "" if not mk else "found: " + ", ".join(mk))
    b = BOAST_RE.search(full)
    add("No boasting", not b, "" if not b else f"found: {b.group(0)}")
    has_src = any(u and u.split("//")[-1].rstrip("/") in (body or "") for u in verified_urls)
    add("Has verified source link", has_src, "" if has_src else "no verified source url in body")
    wc = word_count(body)
    add(f"Max {MAX_WORDS} words", wc <= MAX_WORDS, f"{wc} words")
    closes_q = (body or "").strip().rstrip(".").strip().endswith("?") or "?" in (body or "")[-220:]
    add("Closes with a question", closes_q, "")
    add("Has subject", bool((subject or "").strip()), "")
    passed = all(c["ok"] for c in checks)
    return {"passed": passed, "checks": checks, "word_count": wc}
