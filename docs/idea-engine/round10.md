# Round ten: sharper novelty checks, and ideas that move away from the closest paper

The goal (same as rounds six to nine): the best idea engine in its field,
usable by anyone. Three paid rounds showed more swarm layers is not the lever,
so this round adds none. It works on the step every idea already passes
through: the novelty check on the card. No API money was spent: every number
below comes from free paper searches and the stand-in model, measured on the
owner's PC with arXiv, Semantic Scholar, OpenAlex, Crossref and PubMed live.

## Why this step

Round five's live check of the 16 best ideas found 3 Known, 11 Adjacent and
only 2 New. The agents write sound ideas that sit next to a paper they never
saw, and the card says so but does nothing about it. Two upgrades follow.

## What changed

| Upgrade | Where |
|---|---|
| **Three searches per labelled idea** (title, mechanism, hypothesis), merged, in Quick, Balanced and Deep. The arena's finalists have had this since round eight; the default engine used one title search. The three run side by side, and research-method words (provenance, ablation, falsification, baseline…) are left out of the queries | `SwarmConfig.novelty_queries`, `idea_cards.search_idea`, `idea_cards.idea_queries` |
| **Sharpen ideas that sit next to a paper.** When a top idea comes back Known or Adjacent, one rewrite sees its closest papers and changes the mechanism, problem, data or test so it is clearly different. The rewrite is searched three ways and labelled again, then judged again. It replaces the idea only when the fresh check is further from the papers (better label, or the nearest paper at least 0.05 less similar) **and** its judged quality drops by no more than 0.05. A dead search never counts as a gain | `idea_cards.sharpen_idea`, `sharpen_gain`, `SwarmConfig.sharpen_top_k` (Balanced 3, Deep 6, Quick 0), `result.sharpen` |
| **On the card**: "✂️ Sharpened: moved away from “<paper>”. <what is now different>", in English and Arabic. A toggle under Advanced turns it off | `novelty_swarm_ui._render_card_top`, `i18n` |
| **MCP**: new `sharpen_idea` tool (6 tools now); `check_novelty` searches three ways. New `/sharpen` skill; `/novelty-check` points to it | `mcp_server.py`, `.claude/skills/sharpen/` |
| **Benchmarks**: `label_bench` (free: 16 ideas that restate a famous published paper in everyday words; does the check catch them and find the original?) and a `balanced_r9` arm for the paid test | `benchmarks/label_bench.py`, `benchmarks/novelty_bench.py` |

## Before and after (owner's PC, live paper sites, no AI cost)

**Label bench**, 16 restated published papers (two runs):

| | 1 search (round nine) | 3 searches (round ten) |
|---|---|---|
| Labelled Known or Adjacent | 16 / 16 | 16 / 16 |
| Wrongly called New | 0 | 0 |
| The original paper itself found and shown | 2 and 1 | 10 and 9 |

So the label was already cautious; what changes is that the card now names
the paper the idea actually restates, five times as often. That is the paper
a student needs to read, and the one sharpening has to move away from.

**Sharpening** ran in every Balanced probe run: 1 or 2 of 3 rewrites moved
away from the papers and kept their score. On the stand-in model the
rewrites are placeholder text, so this checks the plumbing, not quality.

**Personas** (`benchmarks.persona_run`, stand-in model):

| | round nine | round ten, first build | round ten, final |
|---|---|---|---|
| Needs met, English | 25/25 | 24/25 | 25/25 |
| Needs met, with Arabic run | 28/30 | 25/30 | 28/30 |
| Jargon words, English / Arabic run | 0 / 0 | 25 / 47 | 1 / 3 |
| Seconds to ideas, English | 29–59 | 69–127 | 45–66 |
| Seconds to ideas, Arabic run | 21–33 | 79–111 | 45–63 |

The first build ran the three searches one after another and put
"provenance / ablation" in the visible search log; both were fixed. The
remaining 1–3 jargon words are inside titles of real papers the search
returned, shown in the search log. Round ten is still 10–25 s slower on the
stand-in because the Balanced first-run card now checks three ways and
sharpens up to three ideas; the "Get my first idea" button with a real key
uses Quick, which does the three searches but no sharpening.

Tests: 2569 pass, 0 fail in the sandbox (Python 3.13); 23 new in
`tests/test_round10_sharpen.py`.

## Not proven, and the paid test

Whether sharpened ideas are better ideas, not just further from the papers.
Paid blind test, same protocol as rounds 3–5: 4 topics, `balanced` vs
`balanced_r9` on Sonnet 4.6, blind Opus judge reading each top idea alone and
both sets side by side in both orders, plus a live label check of the top ideas
(share labelled New, and whether the sharpened ones read as real ideas).
Estimate about $14, stopped at $18. Needs the owner's word.

## Not done

- Arena finalists are not sharpened yet (the arena is opt-in).
- The rest of the sidebar in Arabic (left from round nine).
