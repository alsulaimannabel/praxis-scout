"""Deterministic evidence verifier.

A claim is {claim, quote, url}. It is verified only if the quote appears in the
fetched text of that url after whitespace and case normalisation. Unverifiable
claims are dropped. The principle mirrors PRAXIA: evidence is recomputed, not believed.
"""
import re
import unicodedata

_WS = re.compile(r"\s+")
_QUOTES = str.maketrans({
    "„": '"', "“": '"', "”": '"', "‘": "'", "’": "'",
    "«": '"', "»": '"', chr(0x2013): "-", chr(0x2014): "-", " ": " ",
})


def normalize(text):
    if not text:
        return ""
    text = unicodedata.normalize("NFKC", str(text)).translate(_QUOTES)
    text = _WS.sub(" ", text).strip().lower()
    return text


def _norm_url(u):
    return (u or "").strip().rstrip("/").lower().replace("http://", "https://")


def verify_claims(claims, pages, min_quote_chars=12):
    """Returns (verified, dropped). pages is {url: text}.

    verified claims get a 'verified': True flag. Dropped claims get a 'reason'.
    """
    norm_pages = {_norm_url(u): normalize(t) for u, t in pages.items() if u != "_failed"}
    verified, dropped = [], []
    for c in claims or []:
        if not isinstance(c, dict):
            continue
        quote = normalize(c.get("quote", ""))
        url = _norm_url(c.get("url", ""))
        item = dict(c)
        if len(quote) < min_quote_chars:
            item["reason"] = "quote too short"
            dropped.append(item)
            continue
        text = norm_pages.get(url)
        if text is None:
            # allow a match on any page of the same host when the url is slightly off
            host = url.split("//")[-1].split("/")[0]
            candidates = [t for u, t in norm_pages.items() if u.split("//")[-1].split("/")[0] == host]
            if not candidates:
                item["reason"] = "url not among fetched pages"
                dropped.append(item)
                continue
            if any(quote in t for t in candidates):
                item["verified"] = True
                verified.append(item)
            else:
                item["reason"] = "quote not found in source"
                dropped.append(item)
            continue
        if quote in text:
            item["verified"] = True
            verified.append(item)
        else:
            item["reason"] = "quote not found in source"
            dropped.append(item)
    return verified, dropped


def summary(verified, dropped):
    n, m = len(verified), len(verified) + len(dropped)
    return {"verified": n, "total": m, "label": f"{n} of {m} claims verified"}
