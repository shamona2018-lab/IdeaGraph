# Experiments A and B: written before any run (2026-12-27)

MOHAMMAD approved paid tests, capped at $15 in total, with Jais included (decision card, 2026-12-27 17:43 UTC).
The paid calls run on his PC through Remote Control with his own key. `benchmarks/experiments.py` stops
itself once its spend file reaches $14.

## Shared setup
- Gaps: the 33 round-2 gaps from the 10 fixed topics (`benchmarks/exp/gaps_r2.json`), frozen. Every arm
  writes titles for exactly these gaps, so only the title writer changes.
- Claude model: `claude-sonnet-4-6`. It is the app's default, at $3 / $15 per million tokens, called
  directly at api.anthropic.com.
- Open models: Qwen3.5 4B (Q4 GGUF) and Jais 3 3.7B (IFM/Jais-3-3.7B-GGUF, Q4_K_M), both run free in the
  cloud container with llama.cpp. Their candidates are written before the paid run and committed.
- Grading: field_score's literature checks (free) plus the frozen rubric. The judge is agent 8, the
  Opponent, who grades blind, with all arms of one experiment shuffled into one batch. A score is
  compared only with scores from the same batch.
- Cost: from the API's own token counts, priced with the app's price table. Speed: wall-clock seconds
  per gap.

## Experiment A: mixed models
- A0 (current setup): Claude writes 2 titles per gap with the app's own prompt (`gap_flow.model_titles`).
- A1 (mixed): Qwen and Jais each draft 4 candidates per gap for free. Claude sees the gap, the papers
  and the 8 drafts, judges them, and writes the final 2 titles. It may keep, merge or rewrite drafts.
- Arabic check: 3 topics written in Arabic. Jais, Qwen and Claude each write titles with the app's
  translated-title prompt. The Opponent grades the Arabic titles on the same rubric and also marks
  whether each reads as natural Arabic (`arabic_ok`).

**Pass rule A (fixed now).** A1 goes into the app only if all three hold:
1. A1's title points (Precise + Novel + Creative, 55 points at most) are at least 2.0 above A0's.
2. A1 costs no more than 2 times A0 per gap.
3. A1 takes no more than 20 seconds longer per gap, counting the time to write the open-model drafts on
   a 4-core CPU.

Jais counts as better for Arabic only if its `arabic_ok` rate and its Precise share both match or
beat Qwen's on the 3 Arabic topics. That is too few topics to change the app's default on its own.

## Experiment B: learning swarm
- Topics: 2, 3, 4, 6 and 9 (green roofs, remote work, perovskite, groundwater, carbon pricing). These
  are the topics with at least 3 gaps: 22 gaps in all.
- Three Claude writers, each with a fixed stance: (1) borrow a method from another field, (2) move to a
  new population or setting, (3) test a risky or contrary hypothesis.
- Each writer keeps a private memory of at most 6 lessons. The shared board holds the 2 best titles per
  gap so far and up to 6 shared lessons.
- One cycle runs like this:
  1. Every writer writes 2 titles per gap, using its memory and the board.
  2. A cheap critic (`claude-haiku-4-5`) grades all titles of a gap in one call. It applies the rubric
     fields, plus "close paper", against the top 5 OpenAlex hits for each title.
  3. The board keeps the 2 best titles per gap.
  4. Each writer reads its own grades and rewrites its memory.
  5. One shared lesson goes on the board.
- 6 cycles. The critic's score of the board is recorded after each cycle (`cycle_scores` in the output).

**Pass rule B (fixed now).** The swarm goes into the app only if all three hold:
1. In one blind Opponent batch, the cycle-6 board beats the cycle-1 board by at least 2.0 title points.
2. The cycle-6 board beats A0 on the same 5 topics by at least 2.0 title points.
3. The swarm costs no more than $0.50 per topic.

If B passes rule 1 but not rule 3, it is reported as "works but too costly" and stays out.

## Human test
A blind sheet mixes 20 of the app's best titles with 20 titles of real papers from 2025 to 2026, found
by OpenAlex search on the same topics, in random order and with no source shown. A reader marks each
title "real paper" or "app" and rates its interest from 1 to 5. The sheet is built from free data. The
readers are people MOHAMMAD chooses; the app does not claim "better than human researchers" unless the
returned sheets support it.

## Free variant (written 2026-12-27 20:45 UTC, before running it)
The paid run could not start because Anthropic rejected the Claude key on MOHAMMAD's PC, so nothing was
spent. He asked to leave the paid step for later and carry on. Until a working key is in place, the same
experiments run free, with the largest local model standing in for Claude as the leader. The results are
labelled "free variant". They say nothing about Claude as the leader.

- A0f (current free setup): Qwen3.5 4B writes 2 titles per gap with the app's prompt. These are the
  round-2 titles, so nothing is regenerated.
- A1f (mixed, free): Qwen3.5 9B leads. It judges the Qwen 4B and Jais 3 drafts and writes the final 2
  titles, using the same prompt as A1.
- Bf (swarm, free): the same design as B. Qwen3.5 4B plays the three writers and the critic.
- Arabic: Jais 3 versus Qwen 4B on the 3 Arabic topics, graded blind (`arabic_ok` and the rubric fields).

**Pass rules (fixed now).**
- A1f passes if its title points beat A0f's by at least 2.0 in one blind batch, and it adds at most
  90 seconds per gap on this 4-core CPU.
- Bf passes if the cycle-6 board beats the cycle-1 board by at least 2.0 title points and beats A0f by at
  least 2.0, in one blind batch.

A free result that passes still needs the paid Claude run before anything changes the app's default
for Claude users. A free result that passes may be offered as an option for users who run local models.
- Change made before Bf ran (2026-12-27 21:20 UTC): on this CPU, Bf takes about 160 s per gap per cycle, which would be about 6 hours for all 22 gaps. So Bf uses only the first gap of each of the 5 topics (5 gaps, 6 cycles). The pass rules are unchanged. The paid B keeps all 22 gaps.
