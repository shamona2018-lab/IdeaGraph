# Phase 1 after-numbers (2026-10-18)

Same scripts as the Phase 0 baseline (`benchmarks/results/phase0_baseline_2026-10-18.md`), stand-in model,
`IDEAGRAPH_LIT_LIVE=0` (the cloud sandbox cannot reach the paper APIs). Spend: $0.

## Engine (stand-in runs)

| arm | runs | n | verified_new | checked | evidence_rel | grid_coverage | substantial_share | map_axes_tagged | one_line_why | why_words | routes_3plus | first_ready_s | first_shown_s | done_s | cost_usd |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| stub-quick | 5 | 5.4 | 0.0 | 0.0 | 0.0 | 0.048 | 0.0 | 0.0 | 1.0 | 12.8 | 0.576 | 0.0 | 0.0 | 0.3 |  |
| stub-balanced | 5 | 10 | 0.0 | 0.0 | 0.0 | 0.048 | 0.0 | 0.0 | 1.0 | 16.0 | 0.517 | 0.1 | 0.1 | 2.24 |  |

Compared with the baseline stub rows: `one_line_why` 0 → 1.0, median "why" words 50–70 → 13–16,
`routes_3plus` 0 → 0.52–0.58 (the top 3 or 5 ideas get routes), `first_shown_s` now equals
`first_ready_s` (ideas are shown as each scout finishes). `verified_new` and `checked` stay 0 here
because no paper source can answer from the sandbox. Real-model timing from the saved runs: first
idea ready at about 85 s; with previews it should now also appear then instead of at about 355 s
(inferred from the code path, not yet re-measured on the real model).

## Five first-time users

| persona | topic boxes | buttons on first screen | actions | ideas | needs met | jargon words |
|---|---|---|---|---|---|---|
| PhD student, machine learning | 2 | 17 | 2 | 11 | 4/5 | 43 |
| Professor planning a grant | 2 | 17 | 2 | 9 | 3/5 | 23 |
| Startup founder, non-technical | 2 | 17 | 2 | 8 | 3/5 | 30 |
| Product manager in a small team | 2 | 17 | 2 | 8 | 3/5 | 27 |
| Arabic-speaking university student | 2 | 17 | 2 | 21 | 1/5 | 57 |

| check | phd | prof | founder | pm | ar_student |
|---|---|---|---|---|---|
| one_topic_box | ❌ | ❌ | ❌* | ❌* | ❌* |
| ideas_shown | ✅* | ✅* | ✅* | ✅* | ✅* |
| why_new_shown | ✅* | ✅ | ✅ | ✅ | ✅ |
| why_new_one_line | ✅ | ✅ | ✅* | ✅ | ✅ |
| sources_on_card | ❌* | ❌* | ❌ | ❌ | ❌ |
| method_routes | ✅* | ✅* | ✅ | ✅ | ✅ |
| share_each_idea | ✅ | ✅ | ✅* | ✅* | ✅ |
| export_one_click | ✅* | ✅* | ✅ | ✅* | ✅ |
| low_jargon | ❌ | ❌ | ❌* | ❌ | ❌* |
| arabic_ui | ❌ | ❌ | ❌ | ❌ | ❌* |
| guided_mode | ❌ | ❌ | ❌ | ❌* | ❌* |
| power_mode | ❌ | ❌* | ❌ | ❌ | ❌ |
| no_errors | ✅ | ✅ | ✅ | ✅ | ✅ |

`*` = this persona cannot do without it.

Needs met: **9 → 14 of 25**. Still missing: one topic box (the sidebar box is still there),
low jargon (the Details section is collapsed, but the script counts it), Arabic, guided and power
modes (Phase 4), and sources on cards, which needs paper access (works on a PC with internet).

Screenshots of the new card: `/mnt/project-files/ideagraph/idea-engine/phase1/`.
