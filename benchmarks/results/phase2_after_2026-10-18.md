# Phase 2 after (2026-10-18)

## 5-persona run (stand-in model, `python -m benchmarks.persona_run`)

Needs met: **14/25**, the same as after Phase 1 (baseline 9/25). Phase 2 changed the engine, not
the first screen; the misses (one topic box, Arabic, guided/power mode, jargon in the Details
section, labels Unchecked because the sandbox can't reach paper APIs) are Phase 4 work.

| persona | topic boxes | buttons on first screen | actions | ideas | needs met | jargon words |
|---|---|---|---|---|---|---|
| PhD student, machine learning | 2 | 17 | 2 | 10 | 4/5 | 36 |
| Professor planning a grant | 2 | 17 | 2 | 7 | 3/5 | 25 |
| Startup founder, non-technical | 2 | 17 | 2 | 9 | 3/5 | 31 |
| Product manager in a small team | 2 | 17 | 2 | 10 | 3/5 | 32 |
| Arabic-speaking university student | 2 | 17 | 2 | 22 | 1/5 | 57 |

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

## Arms on the stand-in model (structure only)

_Generated 2026-10-18 19:58 UTC_

| set | topic | n | distinct | diversity | completeness | quality | best | score | falsifiable | baseline | map_coverage | verified_new | with_routes | agents_ok | llm_calls | elapsed_s |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| v2 | battery recycling in small towns | 9 | 1.0 | 0.441 | 1.0 | 0.601 | 0.67 | 0.76 | 0.0 | 0.333 |  |  |  | 12 | 85 | 2.3 |
| v2ops | battery recycling in small towns | 9 | 1.0 | 0.443 | 1.0 | 0.595 | 0.684 | 0.76 | 0.0 | 0.333 |  |  |  | 14 | 91 | 2.2 |
| agents | battery recycling in small towns | 4 | 1.0 | 0.589 | 1.0 | 0.568 | 0.658 | 0.789 | 0.0 | 0.0 | 0.0476 | 0.0 | 3 | 9 | 33 | 6.9 |

Metrics: distinct = share surviving near-duplicate folding; diversity = mean pairwise lexical distance; completeness = share with all six fields; quality/best = heuristic judge composite; score = mean of distinct, diversity, completeness, quality; falsifiable = share stating what would refute them; baseline = share naming a baseline to beat. See the module docstring for the head-to-head protocol.


## Idea map coverage

On the saved real v2 runs coverage is 22% (Phase 0). The map now shows it on screen. Whether the
agent panel or the new operators raise it needs the paid benchmark in `docs/idea-engine/phase2.md`.
