# Phase 2: idea map, learning from what you keep, new operators (what changed and why)

Plan items 4, 6, 7 and 9 from `docs/idea-engine/plan.md`. Numbers are in
`benchmarks/results/phase2_after_2026-10-18.md`.

## What changed

| Change | Why | Where |
|---|---|---|
| **Idea map on every result**: a 7 × 3 grid (kind of work × size of step) in plain words, each idea's number in its cell, empty cells marked "open" | Baseline: grid coverage was 22% and nobody could see it. The map shows at a glance what kinds of idea the run covered and which directions nobody took. It fits a phone (scrolls sideways if needed) | `novelty_swarm_ui.idea_map`, `idea_map_html` |
| **Learning from what you keep** (lineage): each real run records which operator made each idea and its parents; Download, Share link, Add to session and 👍 count as keeps, 👎 as a dismissal. On your next run, operators whose ideas you keep get a small ranking nudge (at most ±0.1 on a 0–1 score) | Until now the app only learned from judge scores and 👍. Saving and sharing are the clearest signal that an idea was worth having. With no history the nudge is zero, so a new user sees exactly the old ranking | `lineage.py` (PR #24), `SwarmConfig.operator_weights`, `novelty_swarm_ui.lineage_track` |
| **Agent panel with gap mining** behind an "experimental" switch in Options: nine named agents, a Gap Miner that reads papers for contradictions and untried combinations, four judge seats that reward ideas which split the panel but look new, a MAP-Elites map, and losing ideas kept as seeds | This is the quality-diversity hypothesis from the plan. It stays opt-in because two fair benchmarks (#19, #20) showed fancier swarms losing to v2; it becomes the default only if a paid benchmark says so | `novelty_agents.py` (PR #23), `gap_mining.py` (PR #24), `novelty_swarm_ui.agents_config_for`, `_render_gaps` |
| **Gaps section**: each gap says "Backed by papers" (both sides cite a paper the search returned) or "Hypothesised", plus the test that would settle it | "Never invent a reference": a gap without a real paper is labelled as a guess | `novelty_swarm_ui._render_gaps` |
| **Two new creativity operators**: SCAMPER (one named move per idea, says what it changed) and Option matrix (design dimensions × options, each idea a different combination) | The swarm already had analogy, TRIZ, constraint inversion (inversion, heretic) and revive (counterfactual literature); these two were missing. Opt-in under Advanced → Skill agents, not in Balanced | `creative_ops.py`, `novelty_swarm.SKILLS`, `OPT_IN_SKILLS` |
| Benchmark arm **v2ops** = v2 plus the two new operators | So the operators can be tested against v2 on equal terms | `benchmarks/novelty_bench.py` |

`DEFAULT_SKILLS` is now pinned to the 12 benchmarked operators, so registering a new skill no
longer changes Balanced by accident.

## What is still unproven

- Whether the agent panel or the new operators beat v2 on real ideas. The stand-in model shows
  the plumbing works (v2ops: 14 agents, 91 calls vs 85 for v2; agent panel: 9 agents, 33 calls)
  but its text is placeholder, so idea quality and map coverage can't be judged here.
- Lineage weights need real use to mean anything; there is no history yet.

## Paid benchmark ready to run (needs your yes)

```
ANTHROPIC_BASE_URL=https://api.anthropic.com python -m benchmarks.novelty_bench \
  --topics "few-shot learning for medical NLP" "graph neural networks for drug repurposing" \
           "subscription app that cuts home energy bills" "reduce churn in a meal-kit delivery app" \
  --arms v2,v2ops,agents --pairwise v2 agents
python -m benchmarks.engine_baseline --relabel     # free: verified novelty + map coverage
```

12 runs at about $1.70 each on Sonnet plus the blind judge: about $22.
