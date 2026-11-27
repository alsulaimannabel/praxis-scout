"""Benchmark: same German task per role, each candidate model, real numbers from Nebius.

Run: python3.14 bench.py        writes bench_results.json and sets the role defaults.
Scoring: SORT needs valid JSON plus an exact quote found in the fixture text (verifier),
WRITE needs a draft that passes the rules checker. Ties go to the cheaper and faster model.
"""
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from scout import nebius, models, verify, rules  # noqa: E402
from tests.fixtures import FIXTURE_PAGES, FIXTURE_URL  # noqa: E402

PAGE = FIXTURE_PAGES[FIXTURE_URL]

SORT_PROMPT = (
    "Lies den folgenden Praxistext. Antworte nur mit JSON: {\"selfpay\": 0 bis 5, \"claims\": [{\"claim\": kurzer Fakt, "
    "\"quote\": EXAKTES Zitat aus dem Text (12 bis 120 Zeichen), \"url\": \"" + FIXTURE_URL + "\"}]} mit 3 Claims.\n\n" + PAGE
)
PLAN_PROMPT = (
    "Fakten: Privatpraxis fuer plastische Chirurgie in Berlin, nur Selbstzahler, Terminvergabe nur telefonisch, "
    "Beratung 45 Minuten. Antworte nur mit JSON {\"opening\": ein Satz, \"risk\": ein Satz, \"first_question\": ein Satz} auf Deutsch, konkret, ohne Werbesprache."
)
WRITE_PROMPT = (
    "Schreibe eine deutsche Erstkontakt-E-Mail in der Sie-Form (maximal 100 Woerter) von SpitalVerse an eine "
    "Privatpraxis fuer plastische Chirurgie in Berlin. Beobachtung: Terminvergabe laeuft nur telefonisch (Quelle fixture-praxis.example). "
    "SpitalVerse baut KI-Dokumentation und einen Telefonassistenten fuer Privatpraxen. Keine Preise, keine Gedankenstriche, keine Werbefloskeln, "
    "endet mit einer Frage. Antworte nur mit JSON {\"subject\": ..., \"body\": ...}."
)
JUDGE_PROMPT = (
    "Bewerte diese E-Mail von 1 bis 5 (5 = konkret, natuerlich, eine Beobachtung mit Quelle, Frage am Ende). Antworte nur mit JSON {\"score\": int, \"reason\": ein Satz}.\n\n"
    "Betreff: Kurze Frage zur Terminvergabe\n\nSehr geehrte Frau Dr. Beispiel, auf Ihrer Seite fixture-praxis.example steht, dass Termine telefonisch vergeben werden. "
    "SpitalVerse baut KI-Dokumentation und einen Telefonassistenten fuer Privatpraxen. Waere ein kurzer Austausch dazu fuer Sie interessant? Mit freundlichen Gruessen, Ihr SpitalVerse-Team"
)


def quality(role, text):
    try:
        data = nebius.extract_json(text)
    except Exception:
        return 0, "no JSON"
    if role == "SORT":
        v, d = verify.verify_claims(data.get("claims") or [], FIXTURE_PAGES)
        return (1 + len(v)), f"{len(v)} of {len(v)+len(d)} claims verified"
    if role == "PLAN":
        ok = all(data.get(k) for k in ("opening", "risk", "first_question"))
        return (3 if ok else 0), "complete" if ok else "incomplete"
    if role == "WRITE":
        r = rules.check_draft(data.get("subject", ""), data.get("body", ""), ["https://fixture-praxis.example/"])
        return (3 if r["passed"] else 1), ("rules passed" if r["passed"] else "failed: " + ", ".join(c["name"] for c in r["checks"] if not c["ok"]))
    if role == "JUDGE":
        s = data.get("score")
        return (3 if isinstance(s, int) and 1 <= s <= 5 else 0), f"score {s}"
    return 0, ""


def one(role, model, prompt):
    try:
        text, rec = nebius.chat(model, [{"role": "system", "content": "Antworte nur mit JSON."}, {"role": "user", "content": prompt}],
                                step=f"bench:{role}", json_mode=True, max_tokens=models.max_tokens_for(model, 900), temperature=0.2)
        q, note = quality(role, text)
        return {"role": role, "model": model, "seconds": rec.seconds, "prompt_tokens": rec.prompt_tokens,
                "completion_tokens": rec.completion_tokens, "usd": rec.usd, "quality": q, "note": note,
                "reasoning_fallback": rec.used_reasoning_fallback}
    except Exception as exc:
        return {"role": role, "model": model, "seconds": None, "usd": None, "quality": 0, "note": "error: " + str(exc)[:120]}


def main():
    nebius.load_pricing(force=True)
    prompts = {"SORT": SORT_PROMPT, "PLAN": PLAN_PROMPT, "WRITE": WRITE_PROMPT, "JUDGE": JUDGE_PROMPT}
    jobs = [(role, m, prompts[role]) for role, cands in models.CANDIDATES.items() for m in cands]
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=6) as ex:
        results = list(ex.map(lambda j: one(*j), jobs))
    chosen = {}
    for role in models.CANDIDATES:
        rows = [r for r in results if r["role"] == role and r["seconds"] is not None and r["quality"] > 0]
        if rows:
            # quality first, then a combined latency and cost score: one cent counts like ten seconds
            best = sorted(rows, key=lambda r: (-r["quality"], r["seconds"] + r["usd"] * 1000))[0]
            chosen[role] = best["model"]
    if chosen.get("JUDGE") == chosen.get("WRITE"):
        alt = [r for r in results if r["role"] == "JUDGE" and r["quality"] > 0 and r["model"] != chosen["WRITE"]]
        if alt:
            chosen["JUDGE"] = sorted(alt, key=lambda r: r["seconds"] + r["usd"] * 1000)[0]["model"]
    out = {"ran_at": time.strftime("%Y-%m-%d %H:%M"), "task": "fixed German prompts per role, fixture page",
           "wall_seconds": round(time.time() - t0, 1), "results": results, "chosen": chosen}
    models.BENCH_FILE.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    for r in sorted(results, key=lambda r: (r["role"], -(r["quality"]), r["usd"] or 9)):
        print(f"{r['role']:5} {r['model']:45} {str(r['seconds']):>6}s  ${r['usd']}  q={r['quality']}  {r['note']}")
    print("\nchosen:", json.dumps(chosen, indent=1))


if __name__ == "__main__":
    main()
