"""The Praxis-Scout pipeline: Discover, Score, Plan, Draft.

emit(event, data) streams progress to the UI. Every model claim carries
{claim, quote, url} and is verified against the fetched page text before use.
Nothing is ever sent. The result is a draft a human approves or rejects.
"""
import re
import time
import json
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

from . import tavily, nebius, models, verify, rules

PORTALS = ("jameda", "doctolib", "google.", "facebook", "instagram", "linkedin", "yelp",
           "gelbeseiten", "11880", "arzt-auskunft", "sanego", "werkenntdenbesten", "youtube",
           "wikipedia", "kununu", "xing", "dasoertliche", "cylex", "medfuehrer", "estheticon",
           "kvberlin", "aerztekammer", "tiktok", "pinterest", "focus.de", "stern.de", "tagesspiegel")

EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")
MAX_PAGE_CHARS = 7000

RUBRIC = [
    ("selfpay", "Self-pay or private patient focus (Privatpraxis, Selbstzahler, IGeL, aesthetic services)"),
    ("owner_led", "Owner-led practice (inhabergefuehrt, named physician owner)"),
    ("no_online_booking", "No online booking visible (gap means higher fit)"),
    ("digital_gaps", "Digital maturity gaps (no online forms, phone only, outdated site, no recall)"),
    ("ai_fit", "Fit for AI documentation or a phone assistant (high patient contact, consultations, calls)"),
]


def _domain(url):
    try:
        host = urllib.parse.urlparse(url if "://" in url else "https://" + url).netloc.lower()
        return host[4:] if host.startswith("www.") else host
    except Exception:
        return ""


def _is_portal(url):
    d = _domain(url)
    return any(p in d for p in PORTALS)


def _trim(text, n=MAX_PAGE_CHARS):
    text = re.sub(r"\n{3,}", "\n\n", text or "")
    return text[:n]


def _sys(role_text):
    return {"role": "system", "content": role_text}


class Run:
    def __init__(self, params, emit):
        self.params = params
        self.emit = emit
        self.calls = []
        self.t0 = time.time()
        self.roles = models.defaults()
        for k in ("SORT", "PLAN", "WRITE", "JUDGE"):
            if params.get("model_" + k.lower()):
                self.roles[k] = params["model_" + k.lower()]
        self.lang = params.get("lang", "de")
        self.city = params.get("city") or "Berlin"
        self.specialty = params.get("specialty") or "Plastische Chirurgie"
        self.practices = []

    # ---------- helpers ----------
    def record(self, rec):
        self.calls.append(rec.as_dict())
        self.emit("call", rec.as_dict())

    def chat(self, role, messages, step, json_mode=False, max_tokens=1200, model=None):
        model = model or self.roles[role]
        text, rec = nebius.chat(model, messages, step=step, json_mode=json_mode,
                                max_tokens=models.max_tokens_for(model, max_tokens))
        self.record(rec)
        return text

    def totals(self):
        return {
            "usd": round(sum(c["usd"] for c in self.calls), 5),
            "seconds": round(time.time() - self.t0, 1),
            "calls": len(self.calls),
            "tokens": sum(c["prompt_tokens"] + c["completion_tokens"] for c in self.calls),
        }

    def step(self, name, status, detail=""):
        self.emit("step", {"name": name, "status": status, "detail": detail})

    # ---------- discover ----------
    def discover(self):
        self.step("Discover", "running", "searching with Tavily")
        target = (self.params.get("target") or "").strip()
        fixture_pages = self.params.get("_fixture_pages")  # tests only
        if fixture_pages:
            self.practices = [{
                "name": self.params.get("_fixture_name", "Fixture Praxis"),
                "website": self.params.get("_fixture_url", next(iter(fixture_pages))),
                "pages": fixture_pages, "city": self.city, "segment": self.specialty,
            }]
        elif target:
            self.practices = [self._discover_single(target)]
        else:
            self.practices = self._discover_batch()
        for i, p in enumerate(self.practices):
            p["idx"] = i
            if "pages" not in p:
                p["pages"] = self._fetch_pages(p["website"])
            p["page_count"] = len([u for u in p["pages"] if u != "_failed"])
            p["public_email"] = self._public_email(p["pages"])
            p["sources"] = [u for u in p["pages"] if u != "_failed"]
            self.emit("practice", self._public(p))
        n = len(self.practices)
        self.step("Discover", "done", f"{n} practice{'s' if n != 1 else ''}, pages fetched")

    def _discover_single(self, target):
        if re.match(r"^(https?://)?[\w.-]+\.[a-z]{2,}(/.*)?$", target, re.I):
            url = target if "://" in target else "https://" + target
            name = _domain(url)
            return {"name": name, "website": url, "city": self.city, "segment": self.specialty}
        results = tavily.search(f"{target} {self.city} Praxis Website", max_results=6)
        for r in results:
            if r["url"] and not _is_portal(r["url"]):
                return {"name": target, "website": r["url"], "city": self.city, "segment": self.specialty}
        raise RuntimeError(f"no practice website found for '{target}' (only portals in results)")

    def _discover_batch(self):
        limit = int(self.params.get("limit") or 5)
        queries = [
            f"{self.specialty} Privatpraxis {self.city}",
            f"{self.specialty} Praxis {self.city} Selbstzahler Termin",
        ]
        seen, found = set(), []
        for q in queries:
            for r in tavily.search(q, max_results=10):
                d = _domain(r["url"])
                if not d or d in seen or _is_portal(r["url"]):
                    continue
                seen.add(d)
                root = "https://" + urllib.parse.urlparse(r["url"]).netloc
                found.append({"name": (r["title"] or d).split("|")[0].split(" - ")[0].strip()[:80],
                              "website": root, "city": self.city, "segment": self.specialty,
                              "snippet": r["snippet"][:200]})
                if len(found) >= limit:
                    return found
        if not found:
            raise RuntimeError("Tavily returned no practice websites for this query")
        return found

    def _fetch_pages(self, website):
        urls = [website]
        try:
            subs = tavily.search("Kontakt Impressum Leistungen Termin", max_results=3,
                                 include_domains=[_domain(website)])
            for s in subs:
                if s["url"] and s["url"].rstrip("/") != website.rstrip("/") and len(urls) < 3:
                    urls.append(s["url"])
        except tavily.TavilyError as exc:
            if "missing" in str(exc):
                raise
        pages = tavily.extract(urls)
        return pages

    def _public_email(self, pages):
        for u, t in pages.items():
            if u == "_failed":
                continue
            for m in EMAIL_RE.findall(t or ""):
                if not m.lower().endswith((".png", ".jpg", ".svg", ".webp")) and "@example.com" not in m.lower():
                    return m
        return ""

    def _public(self, p):
        return {k: v for k, v in p.items() if k != "pages"}

    # ---------- score ----------
    def score_all(self, model=None):
        self.step("Score", "running", f"{self.roles['SORT'] if not model else model}")
        with ThreadPoolExecutor(max_workers=5) as ex:
            list(ex.map(lambda p: self._score_one(p, model), self.practices))
        self.practices.sort(key=lambda p: -(p.get("score", {}).get("total") or 0))
        for p in self.practices:
            self.emit("practice", self._public(p))
        self.step("Score", "done", "ranked, claims verified")

    def _page_block(self, p):
        parts = []
        for u, t in p["pages"].items():
            if u == "_failed" or not t:
                continue
            parts.append(f"=== SOURCE URL: {u} ===\n{_trim(t)}")
        return "\n\n".join(parts) or "(no page text)"

    def _score_one(self, p, model=None):
        rubric = "\n".join(f"- {k}: {d}" for k, d in RUBRIC)
        prompt = (
            "You assess a German medical practice as a sales lead for an AI documentation and phone assistant "
            "product sold to private and self-pay practices. Use ONLY the page text below.\n"
            f"Rubric (0 to 5 each):\n{rubric}\n\n"
            "Return JSON: {\"name\": practice name, \"owner\": named owner or \"\", "
            "\"scores\": {selfpay, owner_led, no_online_booking, digital_gaps, ai_fit}, "
            "\"claims\": [ {\"claim\": one short English fact, \"quote\": an EXACT verbatim substring copied "
            "from the page text (12 to 160 characters, same language as the page, do not paraphrase), "
            "\"url\": the SOURCE URL it came from} ] }\n"
            "Give 4 to 6 claims. If a fact has no exact quote in the text, do not claim it.\n\n"
            + self._page_block(p)
        )
        try:
            text = self.chat("SORT", [_sys("You answer with strict JSON only."), {"role": "user", "content": prompt}],
                             step=f"score:{p['name'][:30]}", json_mode=True, max_tokens=1500, model=model)
            data = nebius.extract_json(text)
        except Exception as exc:
            p["score"] = {"total": 0, "error": str(exc)[:200]}
            p["claims"], p["dropped"] = [], []
            p["evidence"] = verify.summary([], [])
            return
        scores = data.get("scores") or {}
        vals = {k: max(0, min(5, int(float(scores.get(k, 0) or 0)))) for k, _ in RUBRIC}
        total = round(sum(vals.values()) / (5 * len(RUBRIC)) * 100)
        verified, dropped = verify.verify_claims(data.get("claims") or [], p["pages"])
        if data.get("name") and not re.match(r"^[\w.-]+\.[a-z]{2,}$", p["name"]):
            pass
        elif data.get("name"):
            p["name"] = str(data["name"])[:80]
        p["owner"] = data.get("owner") or ""
        p["score"] = {"total": total, "parts": vals, "note": "assessment by SORT model, not a fact"}
        p["claims"] = verified
        p["dropped"] = dropped
        p["evidence"] = verify.summary(verified, dropped)

    # ---------- plan ----------
    def plan_all(self):
        self.step("Plan", "running", self.roles["PLAN"])
        top = [p for p in self.practices if p.get("claims")][:int(self.params.get("plan_top") or 3)]
        with ThreadPoolExecutor(max_workers=3) as ex:
            list(ex.map(self._plan_one, top))
        for p in self.practices:
            self.emit("practice", self._public(p))
        self.step("Plan", "done", f"{len(top)} strategies")

    def _facts(self, p):
        return "\n".join(f"- {c['claim']} (quote: „{c['quote']}“, source: {c['url']})" for c in p["claims"])

    def _plan_one(self, p):
        prompt = (
            "You plan the first contact with a German medical practice for a founder who sells AI documentation "
            "and a phone assistant to private practices. Use ONLY these verified facts:\n"
            f"{self._facts(p)}\n\n"
            "Return JSON: {\"opening\": the single best specific observation to open with (English, one sentence), "
            "\"risk\": the main reason this practice might not need us (one sentence), "
            "\"first_question\": one low-friction question to ask (English), "
            "\"used_quotes\": [the exact quotes from the facts you relied on] }"
        )
        try:
            text = self.chat("PLAN", [_sys("You answer with strict JSON only. Be concrete, no hype."),
                                      {"role": "user", "content": prompt}],
                             step=f"plan:{p['name'][:30]}", json_mode=True, max_tokens=800)
            data = nebius.extract_json(text)
            known = {verify.normalize(c["quote"]) for c in p["claims"]}
            used = [q for q in data.get("used_quotes", []) if verify.normalize(q) in known]
            p["plan"] = {"opening": data.get("opening", ""), "risk": data.get("risk", ""),
                         "first_question": data.get("first_question", ""),
                         "grounded": bool(used), "used_quotes": used}
        except Exception as exc:
            p["plan"] = {"error": str(exc)[:200]}

    # ---------- draft ----------
    def draft_all(self):
        self.step("Draft", "running", self.roles["WRITE"])
        top = [p for p in self.practices if p.get("plan") and not p["plan"].get("error")]
        with ThreadPoolExecutor(max_workers=3) as ex:
            list(ex.map(lambda p: self._draft_one(p), top))
        for p in self.practices:
            self.emit("practice", self._public(p))
        self.step("Draft", "done", f"{len(top)} drafts, rules checked")

    def draft_prompt(self, p, lang, feedback=""):
        plan = p.get("plan") or {}
        src = p["claims"][0]["url"] if p["claims"] else p["website"]
        if lang == "de":
            prompt = (
                "Schreiben Sie eine deutsche Erstkontakt-E-Mail, vollstaendig auf Deutsch, kein einziges englisches Wort, "
                "in der Sie-Form, vom Gruenderteam von SpitalVerse (Berlin), an diese Praxis.\n"
                "Regeln, alle verpflichtend: hoechstens 110 Woerter im Text; genau eine konkrete Beobachtung aus den "
                f"geprueften Fakten unten, mit dem Quellenlink {src} im Text; keine Preise, keine Waehrung; "
                "keine Gedankenstriche und keine Bindestriche als Satzzeichen (stattdessen Komma, Doppelpunkt, Punkt); "
                "keine Werbewoerter wie revolutionaer, bahnbrechend, next level; kein Eigenlob; kurz erwaehnen, dass "
                "SpitalVerse KI-Dokumentation und einen Telefonassistenten fuer Privatpraxen baut; am Ende eine Frage mit "
                "niedriger Huerde. Reiner Text, kein Markdown.\n\n"
                f"Gepruefte Fakten:\n{self._facts(p)}\n\nEinstiegsbeobachtung (ins Deutsche uebertragen): {plan.get('opening','')}\n"
                f"Vorgeschlagene Schlussfrage (ins Deutsche uebertragen): {plan.get('first_question','')}\n"
                + (f"\nDer vorige Versuch hat diese Pruefungen nicht bestanden, bitte beheben: {feedback}\n" if feedback else "")
                + "\nAntwort als JSON: {\"subject\": Betreff, \"body\": Mailtext}. Grussformel: Mit freundlichen Gruessen, Ihr SpitalVerse-Team."
            )
            return prompt
        else:
            voice = ("Write an English first-contact email from the founding team of SpitalVerse "
                     "(Berlin), to this practice, formal register. ")
            fmt = "Answer as JSON: {\"subject\": subject, \"body\": email text}. Sign off: Kind regards, the SpitalVerse team."
        prompt = (
            voice +
            "Rules, all mandatory: maximum 110 words in the body; exactly one specific observation taken from the "
            f"verified facts below, with its source link {src} written in the body; no prices, no currency; "
            "no dash characters of any kind (no em dash, no en dash, no hyphen used as punctuation, use commas, colons, periods); "
            "no marketing words like revolutionary, game-changing, next level, cutting-edge, bahnbrechend; "
            "no boasting about ourselves; mention briefly that SpitalVerse builds AI documentation and a phone assistant "
            "for private practices; close with one low-friction question. Plain text, no markdown.\n\n"
            f"Verified facts:\n{self._facts(p)}\n\nOpening observation to use: {plan.get('opening','')}\n"
            f"Suggested closing question: {plan.get('first_question','')}\n"
            + (f"\nPrevious attempt failed these checks, fix them: {feedback}\n" if feedback else "")
            + "\n" + fmt
        )
        return prompt

    def _draft_one(self, p, model=None, lang=None, attach=True):
        lang = lang or self.lang
        feedback = ""
        result = None
        for attempt in range(2):
            try:
                text = self.chat("WRITE", [_sys("You write concise, warm, precise business German or English. JSON only."),
                                           {"role": "user", "content": self.draft_prompt(p, lang, feedback)}],
                                 step=f"draft:{p['name'][:30]}", json_mode=True, max_tokens=900, model=model)
                data = nebius.extract_json(text)
                subject = str(data.get("subject", "")).strip()
                body = str(data.get("body", "")).strip()
            except Exception as exc:
                result = {"error": str(exc)[:200], "status": "error"}
                break
            check = rules.check_draft(subject, body, [c["url"] for c in p["claims"]], lang=lang)
            result = {"subject": subject, "body": body, "lang": lang, "rules": check,
                      "status": "pending", "model": model or self.roles["WRITE"], "attempts": attempt + 1}
            if check["passed"]:
                break
            feedback = "; ".join(f"{c['name']} ({c['detail']})" for c in check["checks"] if not c["ok"])
        if attach:
            p["draft"] = result
        return result

    # ---------- run ----------
    def run(self):
        try:
            self.discover()
            self.score_all()
            self.plan_all()
            self.draft_all()
            self.emit("done", {"totals": self.totals(), "roles": self.roles})
        except Exception as exc:
            self.emit("error", {"message": str(exc)[:400], "totals": self.totals()})
        return self

    def snapshot(self):
        return {
            "params": {k: v for k, v in self.params.items() if not k.startswith("_")},
            "city": self.city, "specialty": self.specialty, "roles": self.roles,
            "practices": [self._public(p) for p in self.practices],
            "calls": self.calls, "totals": self.totals(),
        }
