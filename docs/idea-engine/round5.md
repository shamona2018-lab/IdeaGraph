# Round five: prompt quality inside v2

Five paid rounds have now tested the engine. Rounds one to four showed that more machinery
(evolution, tournaments, paper scouts, grounding gates, new creative moves, a nine-agent panel)
does not beat the 12-agent v2 line-up. Round five tested the other lever: the words the agents
are given.

## What changed

| Change | Why | Where |
|---|---|---|
| **Quality bar** appended to every scout's brief, the planner's system prompt and the reviser's system prompt: name the mechanism in one checkable sentence; say who does what differently if it holds; give the metric, the strongest cheap baseline and the smallest effect that matters; say what would refute it; one-year scope for a small team; a different mechanism from the other ideas | These are the things the blind judges rewarded and penalised over three rounds of written reasons | `novelty_swarm.QUALITY_BAR`, `quality_note`, `_STRATEGIST_QUALITY`, `_REVISE_QUALITY`, `SwarmConfig.quality_bar` |
| **Bolder brief** switch in Advanced settings (off by default) | Opt-in until it beats v2 on the primary measure | `novelty_swarm_ui` |
| **v2p** benchmark arm | v2 with the bar and nothing else | `benchmarks/novelty_bench.py` |
| **Live novelty labels** for the top 4 v2 ideas per topic, through a paper-search connector reachable from the sandbox | The app's own paper check is blocked in the sandbox; this is the first look at how New/Adjacent/Known comes out on real papers | `benchmarks/results/live_labels_2026-10-22/` |

Tests: 2460 pass.

## Paid benchmark (2026-10-22, Sonnet 4.6 ideas, Opus 4.7 blind judge)

Full tables and the judge's reasons: `benchmarks/results/real_sonnet46_2026-10-22.md`.

| | v2 (Balanced) | v2p (quality bar) |
|---|---|---|
| Per-idea rating, top 8 rated alone (1-10) | 6.85 | 6.70 (-0.16, SE 0.14) |
| Novelty / testability / impact per idea | 6.53 / 7.97 / 6.06 | 6.97 / 7.47 / 5.66 |
| Side by side, order-balanced (v2p wins / ties / losses) | | 2 / 2 / 0 |
| Whole-set rating | 7.08 | 6.83 |
| Names a baseline to beat | 61% | 67% |
| Cost per topic | $1.34 | $1.31 |

- The bar is the first change in five rounds that wins topics head to head against v2 and the first to move novelty by more than 0.1. It pays for that with testability and impact, so the primary measure is a wash.
- Balanced stays on v2. The bar ships as "Bolder brief" for people who want newer ideas and will check them harder.
- Spend: $6.10 on the owner's key, under the $10 quote.

## Live novelty labels: what the top ideas look like against real papers

16 ideas (the top 4 of each v2 set) were searched one by one through a connector over Semantic Scholar, OpenAlex and PubMed and labelled by reading the results: **3 Known, 11 Adjacent, 2 New**.

- Most top ideas are one step from the literature: a known mechanism moved to a new setting or given a new design. That matches what the judges write ("novel framing, incremental mechanism").
- The two New ideas are both pre-registered null or debiasing designs, the kind the judges praised in every round.
- All three Known ideas collide with 2025-2026 papers the model could not have seen. A live paper check on the card catches exactly these, which is why running the app on a connected machine (or hosting it) matters more than any further prompt work.

## Next

1. A second iteration of the bar that keeps the novelty clause and strengthens the testability clause, benchmarked the same way (about $6).
2. The free live label check on the owner's PC (`python -m benchmarks.engine_baseline --relabel`), or hosting, so the paper check runs for real users.
3. Hosting on Render needs the owner's account; steps in `/mnt/project-files/ideagraph/upgrade-summary.md`.
