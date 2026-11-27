"""Tavily client (search and extract), standard library only.

Without TAVILY_API_KEY every call raises TavilyError("TAVILY_API_KEY missing").
Web results are never faked.
"""
import json
import time
import urllib.request
import urllib.error

from . import config

BASE = "https://api.tavily.com"


class TavilyError(RuntimeError):
    pass


def _post(path, payload, timeout=60, retries=2):
    key = config.get("TAVILY_API_KEY")
    if not key:
        raise TavilyError("TAVILY_API_KEY missing: add it to the .env file, no web research possible until then")
    req = urllib.request.Request(
        BASE + path,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
        method="POST",
    )
    last = None
    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", "replace")[:200]
            last = TavilyError(f"Tavily HTTP {exc.code}: {body}")
            if exc.code in (429, 500, 502, 503) and attempt < retries:
                time.sleep(1.5 * (attempt + 1))
                continue
            raise last
        except Exception as exc:
            last = TavilyError(f"Tavily request failed: {exc}")
            if attempt < retries:
                time.sleep(1.5)
                continue
            raise last
    raise last


def search(query, max_results=8, include_domains=None, exclude_domains=None):
    payload = {
        "query": query,
        "max_results": max_results,
        "search_depth": "basic",
        "include_answer": False,
        "include_raw_content": False,
    }
    if include_domains:
        payload["include_domains"] = include_domains
    if exclude_domains:
        payload["exclude_domains"] = exclude_domains
    data = _post("/search", payload)
    out = []
    for r in data.get("results", []):
        out.append({
            "title": r.get("title") or "",
            "url": r.get("url") or "",
            "snippet": r.get("content") or "",
            "score": r.get("score"),
        })
    return out


def extract(urls):
    """Returns {url: text}. Failed urls are omitted and listed under key '_failed'."""
    if isinstance(urls, str):
        urls = [urls]
    data = _post("/extract", {"urls": urls, "extract_depth": "basic"}, timeout=90)
    pages = {}
    for r in data.get("results", []):
        pages[r.get("url")] = r.get("raw_content") or ""
    failed = [f.get("url") for f in data.get("failed_results", [])]
    if failed:
        pages["_failed"] = failed
    return pages
