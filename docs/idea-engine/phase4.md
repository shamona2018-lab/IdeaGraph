# Phase 4: loved by normal users (what changed and why)

Plan item 11 plus the UX Critic checks from `docs/idea-engine/plan.md`. Numbers in
`benchmarks/results/phase4_after_2026-10-18.md`.

| Change | Why | Where |
|---|---|---|
| **Guided / Power mode** switch at the top of the sidebar. Guided (default) shows one topic box, on the main page; the sidebar pipeline box appears in Power mode or once a pipeline run exists. Power mode also opens the full swarm settings on the home screen | The first screen had two topic boxes competing (main card + sidebar pipeline). A newcomer now sees one box and one button | `novelty_swarm_ui.render_view_settings`, `is_power_mode`, app.py sidebar |
| **English / العربية** language switch. Arabic flips the page right to left and translates the first-run card, examples, demo notice, idea cards (novelty label, closest paper, why this is new, ways to do it, download/copy/share, idea map) | The plan promises English + Arabic. Code and links stay left to right inside RTL | `i18n.py`, `novelty_swarm_ui` |
| **Plain words**: score chips say "how solid", "new vs papers"; "AI calls" not "LLM calls"; operators renamed "Trade-off breaker" (was Contradiction (TRIZ)) and "Everyone wins" (was Stakeholder Pareto); "Planner" not "Strategist"; pricing says "Existing-papers report" | The persona run counted 25–57 jargon words per screen; now 0–3 | `novelty_swarm_ui`, `novelty_swarm.SKILLS`, `billing.py` |
| Persona script: radio and dropdown choices count as on-screen labels; paper titles inside links are not counted as the app's jargon | They were measurement gaps, not app changes | `benchmarks/persona_run.py` |

## Follow-up (2026-10-19): Arabic results and Arabic ideas

- The swarm's results page is translated too: metrics, the ranked list, best idea, idea map rows and
  columns, gaps, method-route labels, add/save/download/copy/share, demo notice, options and effort.
- With Arabic chosen, the agents are asked to write every field in Arabic (`SwarmConfig.output_language`,
  `novelty_swarm.language_note`): scouts, reviser, grounding, evolution, novelty labels and method
  routes. JSON keys and allowed values stay English so parsing is unchanged. Demo runs skip this
  because the stand-in model can't write Arabic.

## Limits

- Deeper pages (full pipeline tabs, admin, account, the Advanced settings help text) are still English.
- The agent-panel engine (experimental switch) does not take the language setting yet.
- Arabic output has not been run on a real model yet.
- `sources_on_card` still fails for the two researcher personas here only because the sandbox
  can't reach the paper APIs, so every label reads Unchecked. On a connected PC the same check passes
  when a search answers.
