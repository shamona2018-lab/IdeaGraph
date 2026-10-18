# Phase 0 baseline: idea engine before any change

Measured 2026-10-18 on `main` (`dd29dd8`). Spend: $0. Nothing in the engine changed.
Scripts: `benchmarks/engine_baseline.py`, `benchmarks/persona_run.py` (tests in `tests/test_engine_baseline.py`). Full suite: 2319 passed, 1 skipped.

**Sources.** "real" rows re-read the 19 saved Claude runs from the earlier benchmarks (Sonnet 4.6, 7 topics, 10-17 and 10-18). v2 is today's Balanced preset. "stub" rows run the swarm on the built-in stand-in model, which checks plumbing and app overhead only; its text is filler.

## The four numbers

| Metric | Today (Balanced, real runs) | Plan target | What it means |
|---|---|---|---|
| Verified novelty rate | **0%** (0 of 180 ideas checked) | ≥ 60% of shown ideas checked, each with a Known / Adjacent / New label | Balanced never runs the prior-art check, so no shown idea carries a verified label |
| Map coverage (7×3 grid) | **22%** (4.6 of 21 cells) | ≥ 50%, plus the new axes | 97% of ideas call themselves "substantial" novelty, so one of three columns holds almost everything |
| Extra map axes tagged (risk, data needs, domain) | **0%** | 100% | They don't exist yet |
| Time to first idea | **85 s** until the first idea exists; **355 s** until the user sees one | first card < 20 s, map < 60 s | Results only render when the whole run ends. The fastest scout is done after about a quarter of the run |
| Persona needs met | **9 of 25** (36%) | ≥ 22 of 25 | See the persona table below |

Other baseline facts:
- "Why this is new" is a paragraph, not a line: median 101 words (v2), 0% of ideas fit one plain line.
- 0% of ideas have 3+ method routes.
- The paper "evidence" shown on cards (v4 runs) is mostly irrelevant: 1% of cited papers pass a 0.30 similarity bar. Example: a wildfire idea cites a sea-ice paper. It comes from a 50-paper offline index, so this is expected, and it's one more reason to make the live check (PR #21) the default.
- Quick preset on the real model took about 94 s in the 10-17 run (not in the saved files, so not re-measured here).

## Engine metrics by arm

| arm | runs | n | verified_new | checked | evidence_rel | grid_coverage | substantial_share | map_axes_tagged | one_line_why | why_words | routes_3plus | first_ready_s | first_shown_s | done_s | cost_usd |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| real-v2 | 7 | 25.714 | 0.0 | 0.0 |  | 0.218 | 0.967 | 0.0 | 0.0 | 101.071 | 0.0 | 84.8 | 355.25 | 355.25 | 1.325 |
| real-v3 | 5 | 26 | 0.0 | 0.0 | 0.0 | 0.229 | 0.977 | 0.0 | 0.0 | 140.5 | 0.0 |  |  |  | 1.499 |
| real-v4 | 7 | 23.286 | 0.0 | 0.0 | 0.013 | 0.218 | 0.982 | 0.0 | 0.0 | 145.214 | 0.0 | 89.414 | 394.314 | 394.314 | 1.606 |
| stub-quick | 5 | 5.4 | 0.0 | 0.0 | 0.0 | 0.048 | 0.0 | 0.0 | 0.0 | 50.2 | 0.0 | 0.02 | 0.3 | 0.3 |  |
| stub-balanced | 5 | 10.2 | 0.0 | 0.0 | 0.0 | 0.048 | 0.0 | 0.0 | 0.0 | 69.5 | 0.0 | 0.1 | 2.2 | 2.2 |  |

Columns: `verified_new` share labelled new by a check that answered; `checked` share with any answering check; `evidence_rel` share of cited evidence papers with similarity ≥ 0.30; `grid_coverage` filled cells / 21; `substantial_share` share of ideas at the top novelty level; `one_line_why` share with a one-sentence why of ≤ 30 words; `why_words` median words; `routes_3plus` share with 3+ method routes; times in seconds; cost in USD per topic.

## Five first-time users (scripted, stand-in model)

Each persona opens the logged-in home screen with no AI key set, types its own topic into the first box, and presses the first button. That's 2 actions, and ideas appear on all five runs with no errors.

| persona | topic boxes | buttons on first screen | actions | ideas | needs met | jargon words |
|---|---|---|---|---|---|---|
| PhD student, machine learning | 2 | 17 | 2 | 12 | 3/5 | 54 |
| Professor planning a grant | 2 | 17 | 2 | 11 | 2/5 | 35 |
| Startup founder, non-technical | 2 | 17 | 2 | 8 | 1/5 | 32 |
| Product manager in a small team | 2 | 17 | 2 | 9 | 2/5 | 31 |
| Arabic-speaking university student | 2 | 17 | 2 | 23 | 1/5 | 61 |

| check | phd | prof | founder | pm | ar_student |
|---|---|---|---|---|---|
| one_topic_box | ❌ | ❌ | ❌* | ❌* | ❌* |
| ideas_shown | ✅* | ✅* | ✅* | ✅* | ✅* |
| why_new_shown | ✅* | ✅ | ✅ | ✅ | ✅ |
| why_new_one_line | ❌ | ❌ | ❌* | ❌ | ❌ |
| sources_on_card | ❌* | ❌* | ❌ | ❌ | ❌ |
| method_routes | ❌* | ❌* | ❌ | ❌ | ❌ |
| share_each_idea | ❌ | ❌ | ❌* | ❌* | ❌ |
| export_one_click | ✅* | ✅* | ✅ | ✅* | ✅ |
| low_jargon | ❌ | ❌ | ❌* | ❌ | ❌* |
| arabic_ui | ❌ | ❌ | ❌ | ❌ | ❌* |
| guided_mode | ❌ | ❌ | ❌ | ❌* | ❌* |
| power_mode | ❌ | ❌* | ❌ | ❌ | ❌ |
| no_errors | ✅ | ✅ | ✅ | ✅ | ✅ |

`*` = this persona cannot do without it.

What the personas hit:
- **Two topic boxes on the first screen** (the start card and the sidebar), plus 17 buttons. These include the roulette spin, five plan and credit buttons, "Run Automated Scientist" and "Analyze Portfolio Gaps".
- **Jargon** on the results screen, outside the ideas themselves: 31–61 words per run, such as prior-art, rigor, LLM, Pareto, TRIZ, strategist and cross-breed.
- **Share:** one "Share link" for the best idea only (and it's off in demo mode). Export works: "Download this idea", JSON, Markdown.
- **No Arabic** anywhere in the interface, and no language switch.
- **No guided mode** for beginners. The effort choice (Quick / Balanced / Deep) is the only power-user control on the swarm panel.
- **No sources on the cards** by default, and **no method routes**.
- Works on phones in principle (the app ships a mobile CSS block), but this run can't see layout. A screenshot pass at phone width is part of Phase 1.

Limits: this is a script, not a study with people. It checks the things the plan promises, the same way before and after. The stand-in model writes placeholder prose, so idea quality and the Arabic persona's output language need a real-model run, which costs money and waits for your word.
