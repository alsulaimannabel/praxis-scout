"""Model registry: one model per pipeline role, chosen by measurement (bench.py).

Roles:
  SORT  : small, fast, cheap. Many items, JSON scoring.
  PLAN  : strong reasoning model, few calls.
  WRITE : model with a good German voice.
  JUDGE : a different model than the writer, scores draft quality 1 to 5.

Defaults below are set from bench_results.json when it exists (see bench.py),
otherwise from the hand-picked fallbacks. Prices come live from /models.
"""
import json
from pathlib import Path

from . import nebius

BENCH_FILE = Path(__file__).resolve().parent.parent / "bench_results.json"

# Candidates per role. Reasoning models need a large max_tokens budget.
CANDIDATES = {
    "SORT": ["Qwen/Qwen3-235B-A22B-Instruct-2507", "Qwen/Qwen3-30B-A3B-Instruct-2507",
             "google/gemma-3-27b-it", "nvidia/nemotron-3-super-120b-a12b"],
    "PLAN": ["nvidia/Nemotron-3-Ultra-550b-a55b", "deepseek-ai/DeepSeek-V4.1-Flash-1017",
             "zai-org/GLM-5.3", "moonshotai/Kimi-K3.1-Pro"],
    "WRITE": ["nvidia/Nemotron-3-Ultra-550b-a55b", "Qwen/Qwen3-235B-A22B-Instruct-2507",
              "moonshotai/Kimi-K3.1-Pro", "zai-org/GLM-5.3"],
    "JUDGE": ["Qwen/Qwen3-235B-A22B-Instruct-2507", "nvidia/Nemotron-3-Ultra-550b-a55b",
              "deepseek-ai/DeepSeek-V4.1-Flash-1017"],
}

REASONING_MODELS = {
    "moonshotai/Kimi-K3.1-Pro", "moonshotai/Kimi-K3", "deepseek-ai/DeepSeek-V4-Pro-0813",
    "deepseek-ai/DeepSeek-V4.1-Flash-1017", "zai-org/GLM-5.3", "zai-org/GLM-5.3-Flash",
    "zai-org/GLM-5.2", "MiniMaxAI/MiniMax-M3.1-Flash", "MiniMaxAI/MiniMax-M3",
    "openai/gpt-oss-120b", "nvidia/Nemotron-3-Ultra-550b-a55b",
}

FALLBACK_DEFAULTS = {
    "SORT": "Qwen/Qwen3-235B-A22B-Instruct-2507",
    "PLAN": "nvidia/Nemotron-3-Ultra-550b-a55b",
    "WRITE": "nvidia/Nemotron-3-Ultra-550b-a55b",
    "JUDGE": "Qwen/Qwen3-235B-A22B-Instruct-2507",
}

NOTES = {
    "SORT": "many small JSON calls, cost and latency dominate",
    "PLAN": "few calls, reasoning quality matters more than price",
    "WRITE": "German register and tone, must respect strict rules",
    "JUDGE": "must differ from WRITE to avoid self-grading",
}


def max_tokens_for(model, base=1200):
    return max(base, 4000) if model in REASONING_MODELS else base


def _bench_defaults():
    if not BENCH_FILE.exists():
        return {}
    try:
        data = json.loads(BENCH_FILE.read_text(encoding="utf-8"))
        return data.get("chosen", {}) or {}
    except Exception:
        return {}


def defaults():
    out = dict(FALLBACK_DEFAULTS)
    out.update({k: v for k, v in _bench_defaults().items() if v})
    if out["JUDGE"] == out["WRITE"]:
        for cand in CANDIDATES["JUDGE"]:
            if cand != out["WRITE"]:
                out["JUDGE"] = cand
                break
    return out


def registry():
    """Role table with live prices (USD per million tokens) for the UI and README."""
    pricing = nebius.load_pricing()
    d = defaults()
    rows = []
    for role in ("SORT", "PLAN", "WRITE", "JUDGE"):
        mid = d[role]
        p = pricing.get(mid, (0, 0))
        rows.append({
            "role": role, "model": mid,
            "usd_per_m_prompt": round(p[0] * 1e6, 3),
            "usd_per_m_completion": round(p[1] * 1e6, 3),
            "reasoning": mid in REASONING_MODELS,
            "note": NOTES[role],
        })
    return rows


def all_model_ids():
    pricing = nebius.load_pricing()
    return sorted(k for k in pricing if not k.startswith("_") and "Embedding" not in k)
