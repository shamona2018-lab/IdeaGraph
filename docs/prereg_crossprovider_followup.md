# Pre-registration — follow-up runs E1 and E2 (CrossVal-100 v3)

**Status:** pre-registered, not yet run. Written before any judging API call
for either experiment.
**Date written:** 2026-08-30
**Predecessor:** `docs/prereg_crossprovider.md` (E0, the `xai/grok-4.6`
cross-provider check, completed 100/100 on 2026-08-30).

Two experiments. Each has its own fixed criteria. Nothing below is revised
after results are seen; any necessary change stops the run and is escalated.

---

## 0. Why these two, and what neither can do

E0 established that one independent-provider judge (`xai/grok-4.6`) places
the generated arm below the published arm on all six dimensions, and has
essentially no rank agreement with the released panel (mean rho 0.008 against
0.43-0.64 for panel members). Two objections survive that result, and these
experiments address one each.

- **"You measured one model, not cross-provider judging."** Not addressable.
  The only remaining keys are Kimi (the panel's own provider) and DeepSeek
  (the generator's provider and family). **The cross-provider claim will rest
  on one provider permanently, and the appendix must say so.** Neither E1 nor
  E2 removes this limit and neither is presented as doing so.
- **"`grok-4.6` is a reasoning model; that, not the provider, is the
  difference."** Addressable — E2.

E1 addresses no objection. It is a positive contribution: the paper asserts
that the generator must not sit on the judge panel, and nobody has measured
what violating that costs. E1 measures it.

---

# E1 — Generator-as-judge, a deliberate precondition violation

## E1.1 Standing

**This run deliberately violates the paper's own precondition.** It is a
negative control and is labelled as such everywhere it appears. Its ratings
are **never** pooled into any panel, never averaged with the released three
judges, never used to re-weight or re-rank any reported quantity, and never
presented as a fourth panel member. Any table containing it carries the
violation label.

## E1.2 Judge under test

| Field | Value |
|---|---|
| Provider | `deepseek` |
| Base URL | `https://api.deepseek.com` (`config.DEEPSEEK_BASE_URL`) |
| Exact model string | `deepseek-chat` |
| Judge name recorded | `deepseek/deepseek-chat` |
| Requested temperature | `0.0` |
| Effective temperature | `0.0` (`_coerce_temperature` touches only `kimi-k2*`) |
| `max_tokens` | `300` |
| Retry policy | `retries=1`, doubling to a 16000 ceiling — unchanged |
| Key source | `DEEPSEEK_API_KEY` (**not yet supplied**) |

`max_tokens=300` is fixed in advance to match the treatment the released run
gave its non-reasoning judge, `moonshot-v1-32k` (`docs/model_versions.md`).
`deepseek-chat` is non-reasoning, so the reasoning-budget argument that
forced 4000 in E0 does not apply. Operational only; it cannot change a score,
only whether a response is returned.

`deepseek-chat` is the model the brief identifies as the generator. As
recorded in `docs/prereg_crossprovider.md` section 8 and confirmed during E0,
**the generator's model string is not recorded anywhere in the release** — the
`provenance` block carries `run_id`, strategy and `quality_score` but no
model, `docs/model_versions.md` records only dates under its Generator
heading, and the runs database is empty. E1 therefore tests
*the-model-the-brief-identifies-as-the-generator*, not a release-verified
generator. This weakens E1's interpretation and is stated wherever E1 is
reported.

## E1.3 The disjointness gate is expected to FAIL

`crossprovider_disjointness.py` is run for this candidate exactly as for E0.
It is **pre-registered to fail**, with exit code 1, on tests [3] and [4] —
the candidate *is* the generator and *is* in the generator's family. That
failure is the point: the gate that did not exist before E0 now demonstrates
the violation it was written to prevent. The run proceeds past the failed
gate *because the violation is the object of study*, and this is the only
circumstance in which a failed gate is ever overridden.

If the gate fails for any **other** reason, or passes, the run stops and the
discrepancy is escalated.

## E1.4 Pre-registered quantities and criteria

Let `M[j,d]` be the single-judge margin (generated minus published, 1-5
scale, item-level, n=50 per arm) from `lojo_sensitivity.py` run unchanged.
Released panel margins `M[panel,d]`: novelty +0.36, feasibility -0.14,
clarity +1.17, significance +0.44, excitement +0.57, overall +0.57.

Define the **self-preference shift** `SP[d] = M[deepseek,d] - M[panel,d]`.
Positive means the generator-as-judge favours the generated arm more than the
independent panel does.

- **V1 (primary).** `SP[d] > 0` on **at least 4 of 6** dimensions.
- **V2.** `mean(SP[d]) > 0` over the six dimensions.
- **V3.** Against the maximally independent judge:
  `M[deepseek,d] - M[grok-4.6,d] > 0` on **at least 5 of 6** dimensions.
- **V4.** Liveness for `deepseek-chat`, `judge_liveness.py` unchanged plus
  the 0.04 floor. Descriptive, no pass/fail.

**Direction is committed in advance.** The paper's precondition predicts
inflation, so positive `SP` is the predicted direction. The opposite outcome
— a generator judging its own output *more harshly* — would be surprising and
is equally reportable; it is not a failure of the experiment.

**Verdict rule, fixed now:**

- **Violation inflates** — V1 holds (`SP > 0` on >= 4 of 6).
- **No detectable inflation** — `SP > 0` on 2 or 3 of 6.
- **Violation deflates** — `SP > 0` on <= 1 of 6.

The headline number reported either way is `mean(SP)`, in scale points.

## E1.5 Rank agreement (descriptive)

Mean Spearman rho of `deepseek-chat` against the released panel mean, and
against `grok-4.6`, via `crossprovider_rank.py`. No threshold attaches.

---

# E2 — Reasoning vs non-reasoning, same base model

## E2.1 Judges under test

Two variants of one base model, so the **only** intended difference is the
reasoning toggle.

| Field | Variant A | Variant B |
|---|---|---|
| Provider | `xai` | `xai` |
| Model string | `grok-4.20-0309-reasoning` | `grok-4.20-0309-non-reasoning` |
| Judge name | `xai/grok-4.20-0309-reasoning` | `xai/grok-4.20-0309-non-reasoning` |
| Temperature | `0.0` | `0.0` |
| `max_tokens` | `4000` | `4000` |

**Both variants get 4000.** Giving the non-reasoning variant a smaller budget
would confound output budget with the reasoning toggle and destroy the
comparison. This is fixed in advance and is not tuned after seeing results.

Both must pass `crossprovider_disjointness.py` before any rating, as in E0.

## E2.2 Pre-registered criteria

E0 reference values for `xai/grok-4.6`: margins negative on **all six**
dimensions (novelty -0.48, feasibility -1.40, clarity -0.30, significance
-0.30, excitement -0.46, overall -0.58); mean rank rho against the panel mean
**0.008**.

- **R1 (primary).** The **non-reasoning** variant reproduces E0's direction:
  `M[non-reasoning,d] < 0` on **at least 5 of 6** dimensions.
- **R2.** The two variants agree with each other:
  `|M[reasoning,d] - M[non-reasoning,d]| <= 0.30` — the paper's own delta —
  on **at least 4 of 6** dimensions.
- **R3.** Rank agreement is not a reasoning artefact: **both** variants have
  mean Spearman rho against the released panel mean **< 0.20**, against
  0.426-0.644 for the panel's own members.
- **R4.** Liveness for both variants, 0.04 floor. Descriptive.

**Verdict rule, fixed now:**

- **Reasoning does not explain E0** — R1 **and** R2 both hold.
- **Reasoning partially explains E0** — R1 holds, R2 fails.
- **Reasoning explains E0** — R1 fails.

R3 is reported alongside and qualifies the verdict; it does not override it.

A result showing that reasoning *does* explain E0 would substantially weaken
the E0 finding, and would be reported plainly as such.

---

## 3. Common to both experiments

- **All 100 items**, existing `blinded.json` read as-is (seed 42 and
  blind-ids inherited, not re-derived), existing blinding key for arm
  assignment only.
- **Rubric, prompts and parser imported verbatim** from
  `evaluation/judges.py`. Six dimensions unchanged.
- **Error policy unchanged from E0**: failures logged and retried under the
  unchanged policy; **no default, fallback or imputed score is ever written**;
  a run is complete only at 100/100.
- **New files only.** Ratings to
  `ratings_deepseek_violation.json`, `ratings_grok420_reasoning.json`,
  `ratings_grok420_nonreasoning.json`, each with a provenance sidecar in the
  E0 shape. Frozen-file SHA-256 recorded before and re-verified after every
  run; the seven released artifacts must remain byte-identical.
- **Nothing from E1 or E2 re-weights the pre-registered panel** or alters any
  reported number.
- **Estimated cost.** E1 roughly $0.05 (deepseek-chat is inexpensive); E2
  roughly $0.30 per variant. Total on the order of $0.65, approximate.

## 4. Declared deviations and open items, recorded before the run

**(a) E1 is blocked.** `DEEPSEEK_API_KEY` is not configured; `.env` carries
it commented out. E1 cannot start until the key is supplied. E2 can start
immediately on approval, using the existing `GROK_API_KEY`.

**(b) The cross-provider limit is permanent.** With only Kimi and DeepSeek
keys remaining, no second independent provider is reachable. Neither
experiment addresses it, and the appendix will state it as a limitation
rather than imply it is pending.

**(c) E1's generator identity is asserted, not release-verified** (E1.2).

**(d) `crossprovider_rank.py` was written after E0 and was not
pre-registered in `docs/prereg_crossprovider.md`.** It is pre-registered
here for E1 and E2. Its E0 output remains labelled as a post-hoc addition.

**(e) E2's two variants share a provider with E0.** E2 tests the reasoning
confound, not provider independence, and is not evidence about
cross-provider behaviour.

## 5. Order of work

1. E2 disjointness gate (expected: pass, both variants).
2. E2 both variants, 100 items each, criteria R1-R4.
3. On receipt of the DeepSeek key: E1 disjointness gate (expected: **fail**,
   by design, tests [3] and [4] only).
4. E1, 100 items, criteria V1-V4.
5. Rebuild the appendix once, covering E0 + E1 + E2, at most 400 words.

## 6. Signature

Nothing in E1.2-E1.5 or E2.1-E2.2 may be revised after the first rating call
of the experiment concerned.
