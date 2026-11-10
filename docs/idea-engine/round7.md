# Round seven: the 1000-agent arena

The ask: 1000 novelty agents, an upgraded arena, and an app that stays easy
to use. Five paid rounds showed that adding stages to the 12-agent swarm
does not beat v2. So this round tests a different idea, **breadth**: many
cheap agents that are different by construction, plus a staged arena that
keeps judging cost bounded while the best of that breadth rises to the top.
It is opt-in until a paid test says it wins.

## What was built

| Part | What it does | Where |
|---|---|---|
| **1000 distinct agents** | Each agent combines a far field (25: ecology, game design, law, immunology…), a creative move (10: invert, push to an extreme, TRIZ, revive, fuse rivals, remove the essential part…) and a goal (4: contrarian, frugal, moonshot, people-first). 25 × 10 × 4 = 1000 different briefs. Smaller pools still cover every move and goal | `arena.build_pool` |
| **Panels** | Agents write in panels of 8 per call, told which mechanisms other panels already took | `arena._gen_prompt` |
| **Near-copy removal** | Word-overlap clustering with an inverted index (fast at 1000 ideas, free) | `arena.dedupe` |
| **Screening judge** | Rates 10 ideas per call on novelty, testability and impact; heuristic fallback | `arena._SCREEN_SYSTEM` |
| **Upgraded arena** | 32 seats with field and move quotas (no field takes more than 3), 5 Swiss rounds, each duel judged twice with the order swapped (a split verdict is a draw), ties broken by the opponents' strength | `arena.pick_seats`, `swiss_pairs`, `run_arena` |
| **Finals** | Winners are written out in full (the winning mechanism is kept word for word), checked Known / Adjacent / New against five paper databases, and given three ways to do them | `run_arena` finals |
| **Cost control** | The price is shown before launch; generation stops at 70% of a spending limit (default $5) and the arena stops at 100% | `arena.estimate`, `cost_cap_usd` |
| **In the app** | "🏟️ Arena: up to 1000 agents" under options: agent count (100–1000), spending limit, price on Haiku 4.5 and Sonnet 4.6, free in demo mode. Results open with one plain line, for example "1000 agents wrote 1000 ideas → 905 after removing near-copies → 32 from 20 fields met head to head for 5 rounds", plus an Arena standings table | `novelty_swarm_ui` |
| **In other AI apps** | `generate_ideas` with `effort: "arena"` on the MCP server | `mcp_server.py` |
| **Benchmark arms** | `arena` (1000 agents) and `arena250` | `benchmarks/novelty_bench.py` |

## Free checks (stand-in model: structure and cost, not idea quality)

3 topics, `python -m benchmarks.novelty_bench --demo --arms v2,arena250,arena`.

| Measure | v2 (Balanced) | arena250 | arena (1000) |
|---|---|---|---|
| Agents | 12 | 250 | 1000 |
| Ideas written per run | about 24 | 250 | 1000 |
| Fields represented in the final 20 (1000-agent run) | n/a | n/a | 15 of 25 |
| Near-copies removed (1000-agent run) | n/a | n/a | 9.5% |
| Ideas kept, share complete (all six fields) | 7–12, 100% | 12, 100% | 12, 100% |
| Top ideas with 3 ways to do it | 0 on the stand-in | 8 | 8 |
| AI calls | 85 | 141 | about 396 |
| Wall time on the stand-in | 2–6 s | 3–7 s | 8–10 s |
| Estimated cost per topic (Haiku 4.5 / Sonnet 4.6) | $1.34 measured on Sonnet | $0.64 / $1.92 | $2.11 / $6.34 |

Personas: 23/25, unchanged. Tests: 2523 pass.

## What is not proven

The stand-in model writes placeholder text, so none of this says whether the
arena's ideas are better. That needs the paid blind test below.

## The paid test (needs the owner's word)

Same protocol as rounds 3–5: 4 topics, blind Opus 4.7 judge rating each top
idea alone (primary) and both sets side by side in both orders. The arena
runs on Haiku 4.5, which costs about the same per topic as v2 on Sonnet 4.6,
so it is a cost-matched test.

Estimate: about $17 in total (v2 about $5.40, both arenas about $11, judge
about $3), stopped at $20. If the arena wins on the primary measure it
becomes a preset; if not, it stays opt-in.
