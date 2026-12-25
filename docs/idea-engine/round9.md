# Round nine: first ideas fast on a real connection, plain words, Arabic details

The goal (same as rounds six to eight): the best idea engine in its field,
usable by anyone. "First in the domain" and "millions of users" can't be
checked, so this round again turns the goal into upgrades that can, and
measures each one. Three paid rounds showed more swarm layers is not the
lever, so this round adds none. No API money was spent: every number below
comes from the stand-in model with the real paper APIs.

This is the first round measured on the owner's PC instead of a sandbox,
with arXiv, Semantic Scholar, OpenAlex, Crossref and PubMed all reachable.
That changed the picture: the sandbox's 23/25 came from paper sources
being blocked (cards read Unchecked and runs finished fast). With the
sources live, the same benchmark scored 19/25, because the first run of a
newcomer could take minutes.

## What was wrong (measured on main, live sources)

| Finding | Evidence |
|---|---|
| The PhD persona's first click never produced ideas: the app hit its 4-minute limit | `persona_run`: "AppTest script run timed out after 240(s)" |
| The other personas waited 47–105 s for ideas the stand-in model writes in under 2 s | `seconds_to_ideas_stub` 47, 55, 92, 105 |
| Semantic Scholar answers every request with 429 (rate limit) from this PC, and each search waited 6–7 s for that 429: one 5 s retry, held behind a one-at-a-time lock, so dozens of searches queued for minutes | timing each source on two queries: arXiv 0.7–1.8 s, OpenAlex 0.9–1.6 s, Crossref 1.9–3.3 s, PubMed 1.2–2.0 s, Semantic Scholar 5.9–7.0 s then `rate-limit hit` |
| A search waited for its slowest source, so one bad source slowed every search | `prior_art._run_sources` had no deadline |
| The Arabic student's cards used "falsification" three times and "cross-breed" once, so its plain-language check failed | `jargon` in the persona JSON |
| With the app switched to Arabic, 280 lines on the page were still English, including every label in the idea details | new `english_lines` measure |

## What changed

| Upgrade | Where |
|---|---|
| **Each paper search waits at most 8 s** for its sources. Sources that answered are used; a late one is logged as failed ("no answer within 8s") and finishes in the background (its own cache still fills). `IDEAGRAPH_LIT_DEADLINE_S` sets it; 0 restores the old wait-for-all | `prior_art._run_sources(deadline_s=)`, `literature.LiteratureTool(deadline=)` |
| **Semantic Scholar pauses for 60 s after a rate limit** that survived its retry: during the pause every call answers "rate-limited" at once instead of queueing and sleeping again. `SEMANTIC_SCHOLAR_RL_COOLDOWN_S` sets it; a new pipeline run (`clear_cache`) ends the pause | `tools/semantic_scholar.py` |
| **Plain words**: the Heretic agent now "designs the test that could prove it wrong"; combined ideas say "Combined from two top ideas that came from different agents"; the run log says "combining" | `novelty_swarm.SKILLS`, `_why_novel` |
| **Arabic on the idea details**: score chips, "How this idea was made", nearest papers and their notes, idea fields, the novelty review, the searches line, the rating box, and the first-run card's help and "More ways" text | 49 new keys in `i18n.STRINGS`, `novelty_swarm_ui` |
| **New measures** in the persona benchmark: `english_lines` (lines with four or more English words and no Arabic, after idea prose and paper titles are stripped) and `--arabic`, which also runs the Arabic persona with the app in Arabic | `benchmarks/persona_run.py` |

## Before and after

All on the owner's PC, stand-in model, live paper APIs, `python -m benchmarks.persona_run`.
Times are wall-clock from the first click until the ideas are on screen; the
stand-in model itself takes under 2 s, so nearly all of it is paper search.

**Cold start** (empty paper cache, the case a new user meets), three personas:

| Persona | main | this branch |
|---|---|---|
| PhD student (few-shot medical NLP) | 78 s | 37 s |
| Professor (GNN drug repurposing) | 67 s | 38 s |
| Arabic student (battery recycling) | 92 s | 45 s |

The very first run on main, before any cache existed, was worse: the PhD
persona hit the 4-minute limit and got no ideas, and the others took 47–105 s.

**Warm cache, all five personas** (both branches read the same paper cache):

| Measure | main | this branch |
|---|---|---|
| Personas' needs met | 25/25 (19/25 on the first, cold run) | 25/25 |
| Seconds to ideas | 27–45 | 16–38 |
| Jargon words on the cards (all personas) | 8 (7 × "falsification", 1 × "cross-breed") | 2 × "cross-breed" from the demo notice, fixed after this run (now 0 in the app's own wording, checked by `tests/test_round9_plain_and_arabic.py`) |
| Arabic persona with the app in Arabic: its own needs met | 3/5 (jargon, and the "guided" check reads English labels) | 5/5 |
| English lines on the page in Arabic mode, first screen | 81 | 78 |
| English lines in Arabic mode, after the ideas arrive | 271 | 149 |

Most of the English left in Arabic mode is the sidebar (levels, badges, plan
prices, provider list) and the per-search log; the idea cards and their
details are now Arabic.

| Tests (this PC's Python 3.12, Streamlit 1.55) | main | this branch |
|---|---|---|
| Pass | 2526 | 2539 (13 new) |
| Fail | 6 | the same 6 |

The 6 failures happen on main too, with this PC's Python: three AppTest
checks that hit Streamlit 1.55 API changes (`AppTest.download_button`,
`session_state.get`), `test_expired_cache_is_ignored` (fails only after
other test files run first) and two `test_run_guard` log checks. None is
caused by this branch.
## Not done, and why

- **The rest of the page in Arabic.** The sidebar (levels, badges, plans and
  prices, provider list) and the Power-mode pipeline are still English.
  They are long and change often; translating them is a separate pass.
- **Idea quality.** Nothing here changes what the agents write. The paid
  blind test from round eight (about $18, capped at $20) is still the next
  quality step and still needs the owner's word.
- **A Semantic Scholar key.** With `SEMANTIC_SCHOLAR_API_KEY` in `.env` the
  source would answer instead of pausing. Free from semanticscholar.org.
