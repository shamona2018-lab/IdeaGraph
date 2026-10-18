# Phase 1: plain idea cards (what changed and why)

Plan items 1, 2, 3 and 8 from `docs/idea-engine/plan.md`. Before/after numbers are in
`benchmarks/results/phase1_after_2026-10-18.md`.

## What changed

| Change | Why | Where |
|---|---|---|
| **Novelty label on each top idea**: Known / Adjacent / New / Unchecked, with the closest paper and which sources answered | Baseline: 0% of shown ideas had a checked label. A label only counts when a paper source answered. If none answered it says Unchecked, never New. A cheap model call (Haiku on Claude) can refine the label but may only cite papers the search returned | `idea_cards.check_novelty`, `literature.LiteratureTool.search_with_status` |
| **3 method routes** per top idea: approach, trade-off, data needed, main risk, first experiment, effort | No idea said how to carry it out. With no model answer the card shows no routes rather than invented ones | `idea_cards.design_routes` |
| **One-line "why this is new"** plus a two-sentence plain summary; the long provenance paragraph moved under **Details** | Baseline median was 101 words in one paragraph; now one sentence of 30 words or fewer | `idea_cards.one_line_why`, `novelty_swarm_ui._render_card_top` |
| **Download / Copy / Share link on every idea**, not just the best one | Baseline: one share button per run | `novelty_swarm_ui._share_row` |
| **First drafts appear as each scout finishes** | Baseline: the first idea existed after about 85 s but appeared after about 355 s, because results rendered only at the end | scout loop in `novelty_swarm.run_swarm`, `preview_markdown` |
| Quick preset now checks its ideas against papers too (scouts don't search first, to stay fast) | So the one-click first run also gets labels and routes | `PRESETS["quick"]` |

Presets: Quick labels 6 and routes 3; Balanced labels 12 and routes 5; Deep labels 30 and routes 10.
New config fields (all off by default in `SwarmConfig`): `novelty_label_k`, `routes_top_k`, `card_model`,
`stream_previews`, `lit_scouts`.

Field names match the agents engine in PR #23: `idea["novelty_label"]` is the display string
("New" etc.), `idea["plain_summary"]` and `idea["method_routes"]` (keys `name, approach, trade_off,
data_needed, main_risk, first_experiment`). The full check is in `idea["novelty_check"]`.

## Cost

Per Balanced run on Claude: 12 short label calls and 5 route calls on Haiku 4.5, roughly 2 cents.
Paper searches are free.

## Limits

- The lexical cut-offs (Known ≥ 0.50, Adjacent ≥ 0.25) are a cautious fallback for when no model
  answers; they have not been calibrated against human labels yet.
- The cloud sandbox can't reach the paper APIs, so every label here reads Unchecked. On a PC with
  internet the same code labels against live papers. `python -m benchmarks.engine_baseline --relabel`
  measures the verified-novelty rate on the saved real runs for free.
- Routes and labels on real ideas have not been run against a paid model yet.
