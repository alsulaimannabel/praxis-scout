# SpitalVerse Praxis-Scout

A go-to-market agent for SpitalVerse (and the PRAXIA vision behind it). It finds private medical practices, reads their public web presence, scores them, plans the approach and drafts a German first-contact email. A human approves, edits or rejects. **There is no send function anywhere.**

Built on 20.11.2026 at the Hack Day Berlin for two challenges: "Nebius x Tavily: Agents that win customers" and "GTM Tech Week: Build Something Useful". All model calls go through Nebius Token Factory, all web research goes through Tavily. Standard library Python only, no third party dependencies.

## The user and the problem

SpitalVerse is a Berlin startup founded by a physician. It sells AI documentation and a phone assistant to private and self-pay practices (plastic surgery, dermatology, dentistry). The go-to-market work is done by one person, by hand: find practices, open each website, read it, judge whether it fits, find the one specific observation that earns a reply, write a short email that does not sound like spam, and record all of it in the CRM.

## Before and after for a GTM person

| | Before | After |
|---|---|---|
| Find 5 candidate practices | 20 to 30 minutes of searching and opening tabs | one search, under a minute |
| Judge fit | gut feeling, inconsistent | a fixed rubric (self-pay focus, owner-led, online booking, digital gaps, AI fit) with every supporting claim linked to its source |
| Personalised first email | 10 to 15 minutes each, often generic | a draft in seconds that may use only verified facts and passes a deterministic rules check |
| Quality control | none | "n of m claims verified" is shown, unverifiable claims are dropped, drafts fail visibly |
| CRM entry | manual copy and paste | JSON and CSV export in the CRM upsert shape |
| Risk of sending something wrong | real | zero, nothing is sent, approval only unlocks copy and download |

## Headline feature: evidence is recomputed, not believed

Every claim a model makes carries `{claim, quote, url}`. A deterministic verifier (`scout/verify.py`) checks that the quote appears in the fetched text of that url after whitespace and case normalisation. Claims that do not pass are dropped and listed as dropped. The plan and the email may use only verified claims. This mirrors the core idea of PRAXIA, where every statement in a medical note is searched in the transcript and dropped if not found. Unit tests plant a fake quote and confirm it is dropped.

## Pipeline

1. **Discover** (Tavily search, then extract of the practice site and up to two further pages such as contact or services).
2. **Score** (SORT model, JSON rubric, 4 to 6 claims with verbatim quotes, then verification).
3. **Plan** (PLAN model, only verified facts as input: best opening observation, main risk, first question).
4. **Draft** (WRITE model, German Sie-Form or English, max 120 words, one sourced observation, no prices, no dashes, no marketing phrases, closes with a question). A rules checker (`scout/rules.py`) validates every draft and the model gets one retry with the failed checks listed.
5. **Human decides**: Edit, Approve, Reject per draft. Approve enables Copy and Download .eml draft. No send.

Progress streams live via server-sent events: step chips, a call timeline with model names, seconds and USD, and a cost and time footer.

## Model choice, measured

`bench.py` runs the same German task per role on every candidate and writes `bench_results.json`. Quality is scored mechanically (SORT: verified claims, WRITE: rules checker, PLAN and JUDGE: complete JSON). Ties go to the lower combined latency and cost. The role table in the UI reads the live prices from Nebius `/models`.

Measured on 20.11.2026, second run, 13:10 (one call each, fixture page, times include network; the first run at 12:55 gave the same ranking except GLM-5.3, see below):

| Role | Model | Seconds | USD per call | Result |
|---|---|---|---|---|
| SORT | Qwen/Qwen3-235B-A22B-Instruct-2507 | 1.3 | 0.00016 | 3 of 3 claims verified, chosen |
| SORT | Qwen/Qwen3-30B-A3B-Instruct-2507 | 2.3 | 0.00009 | 3 of 3 claims verified |
| SORT | google/gemma-3-27b-it | 61.9 (5.7 in run 1) | 0.00007 | 3 of 3 claims verified |
| SORT | nvidia/nemotron-3-super-120b-a12b | 4.2 | 0.00088 | no JSON |
| PLAN | nvidia/Nemotron-3-Ultra-550b-a55b | 1.1 | 0.00071 | complete, chosen |
| PLAN | deepseek-ai/DeepSeek-V4.1-Flash-1017 | 1.8 | 0.00052 | complete |
| PLAN | moonshotai/Kimi-K3.1-Pro | 9.1 | 0.00862 | complete |
| PLAN | zai-org/GLM-5.3 | 12.1 | 0.00315 | complete |
| WRITE | moonshotai/Kimi-K3.1-Pro | 12.5 | 0.01034 | rules passed, chosen |
| WRITE | Qwen/Qwen3-235B-A22B-Instruct-2507 | 1.4 | 0.00011 | failed: source link |
| WRITE | nvidia/Nemotron-3-Ultra-550b-a55b | 1.5 | 0.00104 | failed: dashes, source link |
| WRITE | zai-org/GLM-5.3 | 45.5 (17.0 in run 1) | 0.01781 | no JSON (all 4000 tokens spent on hidden reasoning) |
| JUDGE | Qwen/Qwen3-235B-A22B-Instruct-2507 | 0.8 | 0.00007 | valid score, chosen |
| JUDGE | deepseek-ai/DeepSeek-V4.1-Flash-1017 | 1.7 | 0.00042 | valid score |
| JUDGE | nvidia/Nemotron-3-Ultra-550b-a55b | 1.4 | 0.00135 | valid score |

Full pipeline on the fixture practice with these defaults: 3 calls, 17.8 seconds, 0.028 USD, 6 of 6 claims verified, draft passed all rules at the first attempt.

Lessons from the numbers: the cheap instruct models are 10x faster and 50x to 100x cheaper, so they do the many small scoring calls. In the short benchmark prompt only the reasoning models followed the strict writing rules, so one of them writes the few emails. Reasoning models return empty content when `max_tokens` is small because they spend the budget on hidden thinking, so the client gives them at least 4000 tokens and falls back to `reasoning_content`; GLM-5.3 still used the whole budget twice today and is therefore not a default. The live comparison panel then showed the counterpoint on the full pipeline prompt: Qwen3-235B produced a German draft that passed every rule and got the same judge score (5 of 5) as Kimi-K3.1-Pro at 3.4 seconds and 0.0005 USD against 24.5 seconds and 0.025 USD. The honest conclusion is that the longer, fully German production prompt closes most of the gap, and the expensive writer should be kept only where the cheap one fails the rules. The latest run and the chosen defaults are in `bench_results.json` (the file wins over the table above).

The UI has a comparison panel: run the WRITE step with two models on the same verified facts and see seconds, tokens, USD, rules result and a judge score from a third model with a stated rubric. A second button compares two models on the SORT step.

![Fixture run](docs/screenshot_fixture_run.png)

## How to run

```
cd praxis-scout
cp .env.example .env            # fill NEBIUS_API_KEY and TAVILY_API_KEY
python3 server.py        # http://localhost:8765
python3 -m unittest     # tests (one live test needs the Nebius key)
python3 bench.py        # re-measure and reset the model defaults
```

Offline demo without web research: start with `SCOUT_FIXTURE=1` and tick the fixture box. The page is a hand written FIXTURE, labelled as such, never a real website.

## How to review a result

1. Look at the fit score. It is an assessment by the SORT model, not a fact.
2. Open "Evidence". Every verified claim shows its quote and a source link. Dropped claims show why.
3. Read the plan: opening, risk, first question.
4. Read the draft and the rule badges. Edit if needed, the rules are rechecked. Approve or Reject.
5. Export JSON or CSV. Fields: id (`SCOUT-<slug>`), name, company (`SpitalVerse`), city, segment, email (only if the practice publishes it), website, score, approved_draft, sources.

## Privacy and honesty

Only public pages are read. The only contact data kept is what the practice publishes for business contact. No prices appear anywhere. Scores are labelled as assessments. Nothing is sent, posted, deployed or written to a CRM by this tool.

## Limits

What works: the full pipeline on fixture pages against the real Nebius API, the verifier with planted fakes (tests), the rules checker, the SSE UI, approve and export, the model comparison panel, the benchmark.

What is unfinished or untested: the live Tavily path was built against the documented API but could not be run until a key arrived (see the status line in the UI, no results are faked). Practice discovery depends on search quality and filters out portals by a fixed list. The email detection is a regex over page text. Judge scores are from one model call and vary. No persistence: runs live in server memory.

What existed before the event: SpitalVerse as a company, its offer and the PRAXIA vision ("evidence is recomputed, not believed") existed. This agent, its code, the verifier, the rules checker, the UI and the benchmark were built on the day.
