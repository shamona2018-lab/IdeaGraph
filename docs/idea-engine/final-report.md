# Idea engine: final report (2026-10-18)

The goal: make IdeaGraph the best product for generating ideas, finding real gaps and proposing
methods. Plan: `plan.md`. Phase notes: `phase1.md`, `phase2.md`, `phase4.md`.

## Before and after

| Measure | Phase 0 baseline | Now | How measured |
|---|---|---|---|
| Verified novelty (ideas labelled New after a paper search answered) | 0% (0/180) | Built: every top idea gets Known / Adjacent / New / Unchecked against real papers. Not measured live yet: this sandbox can't reach the paper APIs | `benchmarks/engine_baseline.py --relabel` (free, run on a connected PC) |
| Idea map coverage (7 × 3 grid) | 22% | Not re-measured on real ideas; the map is now on screen, and the agent panel (MAP-Elites) and two new operators are ready to test | paid benchmark below |
| Time to first idea on screen | about 355 s (ready at about 85 s) | Drafts show as each agent finishes, so shown = ready; Quick preset targets about a minute | `engine_baseline.timing` |
| "Why it is new" | 101-word paragraph | one sentence, 13–16 words | `engine_baseline` |
| Ideas with 3+ ways to carry them out | 0% | top 3–10 per run (52–58% of shown ideas) | `engine_baseline` |
| 5-persona usability | 9 / 25 | **23 / 25** | `benchmarks/persona_run.py` |
| Tests | 2423 at the start of Phase 2 | 2442 pass | `pytest` |

## Where IdeaGraph is now best-in-class

- **Honest novelty labels.** Each top idea says Known, Adjacent or New, and names the closest real
  paper. When no paper source answered it says Unchecked, never New, and a reference the search
  didn't return is never shown. In the competitor review in `plan.md`, none of the five put a
  checked label on every idea in a list (a reading of their public product, not a test).
- **Ideas you can act on.** Three different ways to carry out each top idea (approach, trade-off,
  data, risk, first experiment), plus a one-line reason it is new.
- **A visible idea map** of what kinds of idea a run covered and which directions are still open.
- **It learns what you keep.** Downloads, shares and 👍/👎 shift which creative moves rank first for you.
- **For everyone.** One box, one button, plain words, guided and power modes, Arabic with
  right-to-left, works on a phone, runs free in demo mode and can be self-hosted.

## Where it still lags

- **Idea quality is unproven against the leaders** (Google Co-Scientist, Elicit, Deep Research). Our
  own blind tests (#19, #20) found extra swarm machinery did not beat v2, and the new engine pieces
  have only run on the stand-in model.
- **Live paper checks have not been seen working end to end** here; they need a machine with
  internet.
- **Arabic stops at the first screen and the idea cards.**
- **Not hosted yet**, so nobody outside your PC can use it.

## Next three upgrades

1. **Run the paid benchmark (about $22) and promote the winner.** Arms v2, v2ops (new operators) and
   agents (gap mining + judge panel + MAP-Elites), 4 topics, blind pairwise judge. Command in
   `phase2.md`. If an arm wins, make it Balanced; if not, keep v2 and drop the loser.
2. **Calibrate the novelty labels on real papers.** Run `--relabel` on your PC (free), then hand-check
   about 50 labels and tune the Known/Adjacent cut-offs, so "New" can be trusted.
3. **Go live.** Host on Render (blueprint is ready; needs your account), set the Stripe and AI keys,
   and finish Arabic on the results pages so Arabic-speaking users can stay in Arabic end to end.
