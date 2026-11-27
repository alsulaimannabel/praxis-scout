"""Nebius Token Factory client (OpenAI compatible), standard library only.

Every call returns a CallRecord with model, seconds, tokens and USD cost computed
from the live /models pricing. Reasoning models may put their output into
reasoning_content when max_tokens is small; we read content first and fall back.
"""
import json
import time
import urllib.request
import urllib.error
from dataclasses import dataclass, field, asdict

from . import config

BASE = "https://api.tokenfactory.nebius.com/v1"
_PRICING = {}


class NebiusError(RuntimeError):
    pass


@dataclass
class CallRecord:
    step: str
    model: str
    seconds: float
    prompt_tokens: int
    completion_tokens: int
    usd: float
    ok: bool = True
    note: str = ""
    used_reasoning_fallback: bool = False

    def as_dict(self):
        return asdict(self)


def _headers():
    key = config.get("NEBIUS_API_KEY")
    if not key:
        raise NebiusError("NEBIUS_API_KEY missing")
    return {
        "Authorization": "Bearer " + key,
        "Content-Type": "application/json",
    }


def _request(path, payload=None, timeout=120):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(BASE + path, data=data, headers=_headers(),
                                 method="POST" if data else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def load_pricing(force=False):
    """Returns {model_id: (usd_per_prompt_token, usd_per_completion_token)}."""
    global _PRICING
    if _PRICING and not force:
        return _PRICING
    try:
        data = _request("/models?verbose=true")
        out = {}
        for m in data.get("data", []):
            p = m.get("pricing") or {}
            out[m["id"]] = (float(p.get("prompt") or 0), float(p.get("completion") or 0))
        if out:
            _PRICING = out
    except Exception as exc:  # pricing is informational; never block the pipeline
        _PRICING = _PRICING or {}
        _PRICING.setdefault("_error", str(exc))
    return _PRICING


def cost_usd(model, prompt_tokens, completion_tokens):
    p = load_pricing().get(model)
    if not p:
        return 0.0
    return prompt_tokens * p[0] + completion_tokens * p[1]


def chat(model, messages, step="call", max_tokens=4000, temperature=0.3,
         json_mode=False, retries=3, timeout=75):
    """One chat completion. Returns (text, CallRecord). Raises NebiusError on final failure."""
    payload = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    last = None
    for attempt in range(retries):
        t0 = time.time()
        try:
            data = _request("/chat/completions", payload, timeout=timeout)
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", "replace")[:300]
            last = NebiusError(f"HTTP {exc.code} from Nebius for {model}: {body}")
            if exc.code in (429, 500, 502, 503, 504) and attempt < retries - 1:
                time.sleep(1.5 * (attempt + 1))
                continue
            if exc.code == 400 and json_mode and attempt < retries - 1:
                payload.pop("response_format", None)  # model may not support json mode
                continue
            raise last
        except Exception as exc:
            last = NebiusError(f"Nebius request failed for {model}: {exc}")
            if attempt < retries - 1:
                time.sleep(1.5 * (attempt + 1))
                continue
            raise last
        secs = time.time() - t0
        choice = (data.get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        text = (msg.get("content") or "").strip()
        fallback = False
        if not text and msg.get("reasoning_content"):
            text = msg["reasoning_content"].strip()
            fallback = True
        usage = data.get("usage") or {}
        pt = int(usage.get("prompt_tokens") or 0)
        ct = int(usage.get("completion_tokens") or 0)
        rec = CallRecord(step=step, model=model, seconds=round(secs, 2),
                         prompt_tokens=pt, completion_tokens=ct,
                         usd=round(cost_usd(model, pt, ct), 6),
                         ok=bool(text), used_reasoning_fallback=fallback,
                         note="" if text else "empty content")
        return text, rec
    raise last or NebiusError("unknown failure")


def extract_json(text):
    """Pulls the first JSON object or array out of a model answer."""
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:]
    try:
        return json.loads(text)
    except Exception:
        pass
    for open_c, close_c in (("{", "}"), ("[", "]")):
        start = text.find(open_c)
        end = text.rfind(close_c)
        if start != -1 and end > start:
            try:
                return json.loads(text[start:end + 1])
            except Exception:
                continue
    raise ValueError("no JSON found in model answer")
