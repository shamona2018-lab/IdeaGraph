# Score by round (0-100, 10 fixed topics)

Topic swap, 2026-12-27, before round 1 was graded: the Claude judge (agent 8, Opus 5.5) was stopped by Anthropic's [bio] safety filter on a batch that held "microplastics in freshwater fish" (topic 2) and "mobile health apps for type 2 diabetes self-management" (topic 5). Both topics were replaced by "urban heat islands and green roofs" and "e-commerce return policies and consumer trust". The baseline was re-run on the new set with the baseline code (commit 098ec72). The old 67.9 is kept in r0-score.md for the record, but it is not compared.

Grading: one blind, shuffled batch held both rounds' gaps and titles (batch3-input.json, verdicts in batch3-judge.json, id map in batch3-map.json). The same judge graded both rounds in the same pass.

| Round | Total | Accurate /25 | Precise /15 | Novel /25 | Creative /15 | Friendly /20 |
|---|---|---|---|---|---|---|
| 0 (baseline, new set) | 68.0 | 16.25 | 9.57 | 18.78 | 10.39 | 13.0 |
| 1 | 70.6 | 16.38 | 12.47 | 17.31 | 10.40 | 14.0 |

Round 1 gained 2.6 points. Precise rose 2.9: titles now name the method and data more often. Friendly rose 1: gaps now appear before sign-up, and the first screen has one fewer choice. Novel fell 1.5. More specific titles find closer papers, but each topic has only 1 to 10 titles, so some of the fall is noise. No single change lowered the total, so nothing was undone.
Limits: one judge, one run per round. The local Qwen 4B wrote the titles in both rounds (the paid models are not approved yet).

## Round 2 (2026-12-27)
Changes:
- The off-topic check now reads only the gap sentence and its paper's title, not the abstract's opening. Tested on the 36 gaps graded in batch 3, it caught 6 of the 9 off-topic gaps with 0 false alarms; the old rule caught 2. This is an in-sample test.
- The title prompt asks for one less obvious angle (a new setting, or a method borrowed from a neighbouring field) and forbids invented dataset names.
  - The first draft held an example phrase, and the small model copied it into 5 titles, for instance "rooftop temperature logs" in traffic titles. I removed the example and wrote the titles again before grading.

Grading: batch 4 held round 1 and round 2 together, blind and shuffled.

| Round | Total | Accurate | Precise | Novel | Creative | Friendly |
|---|---|---|---|---|---|---|
| 1 (re-graded in batch 4) | 75.3 | 17.88 | 13.55 | 19.00 | 10.83 | 14.0 |
| 2 | 77.3 | 18.38 | 13.84 | 20.39 | 10.69 | 14.0 |

Round 2 gained 2.0 over round 1 in the same batch.

**Noise warning.** The same round-1 items scored 70.6 in batch 3 and 75.3 in batch 4, a swing of 4.7 points from the grader alone. The source-text download also fails at random: round 2's first check run found 28 of 33 quotes, and the second found 30 of 33, a swing of 1.7 points. So compare rounds only inside one batch, and treat gains under about 2 points as noise.

## Round 3 (2026-12-27)
I tried adding a third paper search ("<topic> future research", up to 32 papers). It did not help: topics 1 and 7 lost a gap each, no topic gained one, and runs took about 1 second longer. I undid it before measuring.

Kept, both on the first screen only:
- The English and العربية radio buttons are replaced by a single button that names the other language.
- The landing title no longer has a hidden hover link.

First screen choices went from 9 to 7. Time to the first gap was 6.3 s, still the full 10 points. Friendly rose from 14 to 16.

Gap finding and titles are unchanged from round 2, so the other parts carry over: **79.3** (77.3 + 2.0), on the batch-4 basis. This gain comes from the choice count alone. It is a real but small cleanup, not a better answer.

Plateau count: round 2 gained 2.0 and round 3 gained 2.0, so neither counts as under 2.

## Round 4 (2026-12-27): mixed-model mode, off by default
- Free experiment A passed: title points 43.3 → 47.1 in blind batch 5 (see experiment-a-free.md). It was added as an option (IDEAGRAPH_DRAFT_MODELS) for people who run local models. The default app is unchanged, so the gain in the default score is **0**.

## Round 5 (2026-12-27): guard against invented standard codes
- A title is dropped if it names an ISO, IEC, ASTM or similar code that neither the gap nor its papers mention. On batch 5 this removed 1 of 65 titles: 75.6 → 75.7 (**+0.1**).

## Plateau
- Rounds 4 and 5 each gained under 2 points, so the stopping rule is met.
- Score by round, each compared in the same blind batch: baseline 68.0 → R1 70.6 (+2.6) → R2 +2.0 → R3 +2.0 (79.3 by carryover) → R4 +0 → R5 +0.1, so about 79.4.
