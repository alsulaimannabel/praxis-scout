"""Model comparison: same verified facts, two models, real numbers.

WRITE comparison: seconds, tokens, USD, rules result, judge score (1 to 5).
SORT comparison: seconds, tokens, USD, verified claims per model, score given.
"""
import json
from concurrent.futures import ThreadPoolExecutor

from . import nebius, models, verify

JUDGE_RUBRIC = (
    "Score 1 to 5. 5: specific, warm, natural German or English, one concrete observation with source, "
    "clear low-friction question, no filler. 3: correct but generic. 1: hype, errors, wrong register, "
    "or claims not in the facts. Return JSON {\"score\": int, \"reason\": one sentence}."
)


def _judge(run, p, draft, judge_model):
    prompt = (
        f"{JUDGE_RUBRIC}\n\nVerified facts:\n{run._facts(p)}\n\nSubject: {draft.get('subject','')}\n\n{draft.get('body','')}"
    )
    try:
        text = run.chat("JUDGE", [{"role": "system", "content": "You are a strict reviewer. JSON only."},
                                  {"role": "user", "content": prompt}],
                        step=f"judge:{p['name'][:24]}", json_mode=True, max_tokens=400, model=judge_model)
        data = nebius.extract_json(text)
        return {"score": int(data.get("score", 0)), "reason": str(data.get("reason", ""))[:240]}
    except Exception as exc:
        return {"score": 0, "reason": "judge failed: " + str(exc)[:120]}


def compare_write(run, p, model_a, model_b, lang="de"):
    """Returns a comparison table for one practice. Judge differs from both writers when possible."""
    judge = run.roles["JUDGE"]
    if judge in (model_a, model_b):
        for cand in models.CANDIDATES["JUDGE"]:
            if cand not in (model_a, model_b):
                judge = cand
                break
    rows = []

    def one(m):
        before = len(run.calls)
        draft = run._draft_one(p, model=m, lang=lang, attach=False) or {}
        my_calls = [c for c in run.calls[before:] if c["step"].startswith("draft:")]
        secs = round(sum(c["seconds"] for c in my_calls), 2)
        toks = sum(c["prompt_tokens"] + c["completion_tokens"] for c in my_calls)
        usd = round(sum(c["usd"] for c in my_calls), 6)
        j = _judge(run, p, draft, judge) if draft.get("body") else {"score": 0, "reason": "no draft"}
        return {"model": m, "seconds": secs, "tokens": toks, "usd": usd,
                "rules_passed": bool(draft.get("rules", {}).get("passed")),
                "rules_failed": [c["name"] for c in draft.get("rules", {}).get("checks", []) if not c["ok"]],
                "judge_score": j["score"], "judge_reason": j["reason"], "draft": draft}

    with ThreadPoolExecutor(max_workers=2) as ex:
        rows = list(ex.map(one, [model_a, model_b]))
    return {"kind": "write", "practice": p["name"], "judge_model": judge, "rows": rows,
            "takeaway": _takeaway_write(rows)}


def _takeaway_write(rows):
    a, b = rows
    if a["judge_score"] == b["judge_score"]:
        cheaper = a if a["usd"] <= b["usd"] else b
        return f"Equal quality, {cheaper['model'].split('/')[-1]} is cheaper and should be the default."
    best = a if a["judge_score"] > b["judge_score"] else b
    other = b if best is a else a
    ratio = (other["usd"] / best["usd"]) if best["usd"] else 0
    cost_note = f", at {ratio:.1f}x less cost" if ratio > 1 else (f", at {1/ratio:.1f}x the cost" if ratio else "")
    return f"{best['model'].split('/')[-1]} wins on judged quality ({best['judge_score']} vs {other['judge_score']}){cost_note}."


def compare_sort(run, model_a, model_b):
    """Re-scores the run's practices with two SORT models and reports the numbers."""
    rows = []
    for m in (model_a, model_b):
        before = len(run.calls)
        import copy
        clones = [dict(p) for p in run.practices]
        with ThreadPoolExecutor(max_workers=5) as ex:
            list(ex.map(lambda p: run._score_one(p, model=m), clones))
        my_calls = run.calls[before:]
        rows.append({
            "model": m,
            "seconds": round(max([c["seconds"] for c in my_calls] or [0]), 2),
            "tokens": sum(c["prompt_tokens"] + c["completion_tokens"] for c in my_calls),
            "usd": round(sum(c["usd"] for c in my_calls), 6),
            "verified_claims": sum(len(p.get("claims") or []) for p in clones),
            "dropped_claims": sum(len(p.get("dropped") or []) for p in clones),
            "scores": {p["name"][:40]: p.get("score", {}).get("total") for p in clones},
        })
    a, b = rows
    if a["verified_claims"] == b["verified_claims"]:
        cheaper = a if a["usd"] <= b["usd"] else b
        take = f"Same number of verified claims, {cheaper['model'].split('/')[-1]} is cheaper."
    else:
        best = a if a["verified_claims"] > b["verified_claims"] else b
        take = f"{best['model'].split('/')[-1]} produced more verifiable claims ({best['verified_claims']} vs {min(a['verified_claims'], b['verified_claims'])})."
    return {"kind": "sort", "rows": rows, "takeaway": take}
