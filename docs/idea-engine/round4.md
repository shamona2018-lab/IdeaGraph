# Round four: new creative moves, phone share card, paid benchmark

What this round added, what the numbers say, and the one free check left for a connected PC.

## What changed

| Change | Why | Where |
|---|---|---|
| **Three new creative moves**: SCAMPER (one move per idea: substitute, combine, adapt, modify, put to other use, eliminate, reverse), **option matrix** (name the dimensions of the problem, pick unusual cells), **revive a failed idea** (take a published approach that stalled, say why it failed, change the one thing that makes it work now) | The plan's operator list; revive is the "revive-failed-idea" operator | `creative_ops.py`, `novelty_swarm.SKILLS`, `OPT_IN_SKILLS` |
| Moves are **opt-in** (Power mode, "Creative moves" picker); the Balanced preset keeps the 12 benchmarked agents | v2 beat every richer swarm in rounds one to three; the moves had to earn their place | `novelty_swarm.DEFAULT_SKILLS` |
| **Benchmark arms** per move: `v2+scamper`, `v2+option_matrix`, `v2+revive`, and `v2ops` (all three) with map coverage, verified-new share, routes and operators-kept columns | Before/after numbers per move, not per bundle | `benchmarks/novelty_bench.py` |
| **Plain names** in the moves picker ("Trade-off breaker: find the hidden contradiction…") | Guided-mode users read the picker too | `novelty_swarm_ui._skill_plain` |
| **Phone share card**: a shared idea opens as the plain card first (label, why new, three ways to do it) with a "Get ideas on your own topic" button | Growth: a share link is the cheapest way in | `sharing.render_shared_idea_page` |
| Arabic through the results pages and Arabic ideas from real runs (see phase4.md follow-up) | | `i18n.py`, `SwarmConfig.output_language` |

Tests: 2455 pass (`python -m pytest -q`).

## Paid benchmark (2026-10-21, Claude Sonnet 4.6)

Full tables and the judge's reasons: `benchmarks/results/real_sonnet46_2026-10-21.md`.

| | v2 (Balanced) | v2ops (v2 + 3 moves) | agents (9 named agents) |
|---|---|---|---|
| Per-idea rating, top 8 rated alone (1-10) | 6.66 / 6.68 | 6.53 (-0.12, SE 0.08) | 6.34 (-0.33, SE 0.13) |
| Side by side, order-balanced (wins / ties / losses vs v2) | | 0 / 2 / 2 | 0 / 1 / 3 |
| Novelty per idea | 6.25 | 6.34 | 5.34 |
| Testability per idea | 7.88 | 7.59 | 8.09 |
| Cost per topic | $1.34 | $1.42 | $0.70 |
| Time per topic | ~355 s | 381 s | 222 s |

- **v2 stays the Balanced preset.** The three moves add a little novelty but lose testability, and the judge calls it a wash at best.
- The moves' ideas rank 5th to 17th in their own sets (the swarm's ranking, not the judge, keeps them out of the top 8). All 15 operators kept ideas in every v2ops run.
- **Revive produced nothing** in every run: the sandbox cannot reach arXiv, Semantic Scholar, OpenAlex or Crossref, so there were no published papers to revive. It needs the paper search on, which only works on a connected machine.
- **The agent panel is half the cost and 40% faster** but clearly weaker on novelty. It stays experimental; a cheap Quick preset built on it is a hypothesis for a later test, not a change made now.
- Judge: Sonnet 4.6 (the generating model), not Opus 4.7 as in rounds two and three, to stay inside the cap. Scores are comparable within this run only.
- Spend: $9.23 for this run, plus about $1.50 for a first attempt that crashed before saving. About $10.70 of the quoted $22.

Three paid rounds now agree: the 12-agent v2 line-up is the engine. The remaining quality levers are prompt quality inside v2 and real sources on the cards, not more swarm machinery.

## Free check on a connected PC: do the New / Known labels work live?

Every label in the sandbox reads Unchecked because the paper sites are blocked. On a PC with internet this
costs nothing (no model is called) and labels the top 12 ideas of each saved real run against live papers:

```
cd D:\Claude\IdeaGraph
.venv\Scripts\activate          (run_local.bat creates .venv on first use)
python -m benchmarks.engine_baseline --relabel --out benchmarks\results\labels_live.md
```

Expected: `real-v2+labels` rows with `verified_new` above 0 and a Known / Adjacent / New split instead of
all Unchecked. If `verified_new` stays 0, the search returned nothing (check `literature.py` logs for
`connect_rejected`), and the labels still cannot be trusted.

## Still waiting on the owner

- PR #26 (all of phases 2 and 4 plus this round) is open and green; it merges on his word.
- Going live online needs his Render account; steps are in `/mnt/project-files/ideagraph/upgrade-summary.md`.
