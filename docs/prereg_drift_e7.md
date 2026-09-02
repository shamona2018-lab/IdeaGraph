# Pre-registration — E7, drift vs topic-sensitivity for kimi-k2.6

**Status:** pre-registered, not yet run. Written before any E7 judging call.
**Date written:** 2026-09-01
**Predecessor:** E6 (`docs/prereg_notopic_e6.md`), which found `kimi-k2.6`
shifted −0.78 on feasibility between its released run (2026-08-22, topic
payload) and its E6 run (2026-08-31, topic-stripped) — a shift confounding
topic removal with model drift.

## 0. Design

Three measurements of the same judge string, `kimi/kimi-k2.6`, same
configuration (max_tokens 4000, temperature coerced 1.0, retry policy
unchanged):

| arm | payload | date |
|---|---|---|
| **A** | topic (frozen `blinded.json`) | 2026-08-22 (released ratings — not re-run) |
| **B** | no topic (`blinded_notopic.json`) | 2026-08-31 (E6 — not re-run) |
| **C** | topic (frozen `blinded.json`) | **2026-09-01 (E7, this run)** |

C differs from A only in date; C differs from B only in payload. If the E6
shift was **drift**, C lands near B and far from A. If it was
**topic-sensitivity**, C lands near A and far from B — in which case the E6
appendix's drift attribution is wrong and will be corrected, not defended.

**Stochasticity, declared:** the judge is sampled at temperature 1.0, so all
pairwise differences include sampling noise. Noise affects C−A and C−B
symmetrically; the margins compared are means over 50 items per arm, where
sampling noise is strongly attenuated. No determinism is assumed anywhere.

## 1. Criteria, fixed now

`M[X]` = single-judge feasibility margin (gen − pub, 1–5 scale, n=50/arm).
Reference values: `M[A] = −0.22`, `M[B] = −1.00`.

- **W1.** `|M[C] − M[B]| ≤ 0.30` — today-with-topic matches today-no-topic.
- **W2.** `|M[C] − M[A]| > 0.30` — today does not match the released run.
- **W3 (descriptive).** Full six-dimension three-way table, plus exact-match
  and within-1 rates of C against A on the raw 600 paired scores.
- **W4 (descriptive).** Liveness of C, 0.04 floor.

**Verdict rule:** **DRIFT CONFIRMED** = W1 ∧ W2. **TOPIC-SENSITIVE**
= ¬W1 ∧ ¬W2. **INDETERMINATE** = anything else (reported as such; the
appendix then keeps only what both readings support).

## 2. Mechanics

All 100 items of the frozen `blinded.json`, read as-is; rubric, prompts,
parser verbatim; errors logged and retried, never defaulted; complete only
at 100/100; new files only (`ratings_k26_retopic.json` + sidecar); the seven
released artifacts SHA-256 verified before and after. Estimated cost ~$0.85.
Nothing here re-weights the pre-registered panel; A is never modified.

## 3. Signature

Nothing in sections 0–1 may be revised after the first E7 rating call.
