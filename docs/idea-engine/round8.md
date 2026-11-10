# Round eight: clones, a jury, and sharper novelty checks

The ask: more advanced novelty, clones of the novelty agents, and more
accurate judging. This round adds three things to the arena and keeps it
opt-in until a paid test says it wins.

## What was built

| Part | What it does | Where |
|---|---|---|
| **Two new creative moves** | Scale-shifter (solve the problem one scale up or down: cell, person, city, planet) and Recombiner (pair a tool that became possible in the last two years with a problem the field gave up on). 25 fields × 12 moves × 4 goals = 1200 possible agents; a run still uses 1000 by default | `arena.MOVES` |
| **Clones of the best agents** | After screening, the 12 best agents get 3 clones each. Every clone keeps two of its parent's traits and changes exactly one (field, move or goal), so a run shows which trait made the parent strong. The changed trait goes to a value that is rare among the top ideas, and an unused combination is preferred. Clones see the parent's winning title, are de-duplicated against everything already written, screened, and compete for arena seats like everyone else | `arena.clone_agents`, clone stage in `run_arena` |
| **Clone report** | Each clone is recorded with its parent, the trait it changed, its score and whether it beat its parent; the run reports the clone average against the first wave and how many clones won a seat | `ArenaResult.clones`, `clone_gain` |
| **Three-judge jury** | After the 5 Swiss rounds the top 4 meet again, every pair in front of three jurors with different priorities (novelty, rigor, impact), each pair read in both orders: 6 pairs × 3 jurors × 2 orders = 36 calls. The jury reorders the top 4 and reports how much the jurors agreed, how many verdicts were unanimous, and how often a juror kept its verdict when the order flipped | `arena.JURORS`, jury stage in `run_arena`, `ArenaResult.jury` |
| **Three searches per finalist** | Before a finalist can be called New it is searched three ways (its title, its mechanism, its hypothesis) and the hits are merged, each paper keeping its highest similarity. One title search misses papers that describe the same mechanism in other words, which is how an idea gets wrongly called New | `idea_cards.idea_queries`, `idea_cards.search_idea` |
| **In the app** | A checkbox under the arena toggle, on by default: "Clone the best agents and use a 3-judge jury". The results line now reads, for example, "1000 agents and 36 clones wrote 1036 ideas → …", with one line on the clones ("The 12 best agents were cloned 36 times, each clone changing one trait. 4 clones won an arena seat and 4 beat their parent.") and one on the jury ("3 judges (novelty, rigor, impact) replayed the top 4: they agreed on 78% of votes…"). The standings table has a Jury column | `novelty_swarm_ui.arena_notes` |
| **Benchmark arms** | `arena` is now round eight; `arena_plain` is the round-seven arena (no clones, no jury, one search) for a fair before/after | `benchmarks/novelty_bench.py` |

## Free checks (stand-in model: structure and cost, not idea quality)

3 topics, `python -m benchmarks.novelty_bench --demo --arms v2,arena_plain,arena`.

| Measure | v2 (Balanced) | arena_plain (round 7) | arena (round 8) |
|---|---|---|---|
| Ideas written per run | about 24 | 1000 | 1036 (36 from clones) |
| Ideas kept, share complete | 8–16, 100% | 12, 100% | 12, 100% |
| Top ideas with 3 ways to do it | 0 on the stand-in | 8 | 8 |
| AI calls | 85 | about 400 | about 444 |
| Wall time on the stand-in | about 2 s | 9–32 s | 11–12 s |
| Estimated cost per topic (Haiku 4.5 / Sonnet 4.6) | $1.34 measured on Sonnet | $2.11 / $6.34 | $2.25 / $6.75 |

On one 1000-agent stand-in run, 30 of 36 clones survived de-duplication, 4
won arena seats and 4 beat their parent; the jury agreed on 78% of votes and
changed the top order. The stand-in's scores are seeded placeholders, so
these numbers check the plumbing, not whether clones write better ideas.

Personas: 23/25, unchanged. Tests: 2531 pass.

## What is not proven

Whether clones and the jury make better ideas. That needs the paid blind test.

## The paid test (needs the owner's word)

Same protocol as rounds 3–5: 4 topics, blind Opus 4.7 judge rating each top
idea alone (primary) and both sets side by side in both orders. v2 runs on
Sonnet 4.6 and the round-eight arena on Haiku 4.5, about the same cost per
topic.

Estimate: about $18 in total (v2 about $5.40, arena about $9, judge about
$3.50), stopped at $20. Adding the round-seven arena as a third arm, to see
what clones and the jury add on their own, brings it to about $27, stopped
at $30. If the arena wins on the primary measure it becomes a preset; if
not, it stays opt-in.
