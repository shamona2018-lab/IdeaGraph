# Pre-registration — E3, a fourth Moonshot judge (CrossVal-100 v3)

**Status:** pre-registered, not yet run. Written before any judging API call
and **before the account's model list was inspected**.
**Date written:** 2026-08-31
**Predecessors:** `docs/prereg_crossprovider.md` (E0),
`docs/prereg_crossprovider_followup.md` (E1, E2).

---

## 0. The question E3 exists to answer

E0-E2 established that the sign of the generated-vs-published comparison
tracks the judging family: the three Moonshot judges are positive on all five
non-feasibility dimensions, while all four non-Moonshot judges (three xAI, one
DeepSeek) are negative on most of them.

That evidence admits **two readings**, and nothing collected so far separates
them:

1. **Family effect.** Moonshot models genuinely rate this material differently
   from other families.
2. **Selection artifact.** The three Moonshot judges are precisely the models
   the paper chose for its panel. Their agreement may reflect how the panel
   was assembled rather than a property of the family, in which case the
   released panel's positive results are an artifact of panel selection.

E3 tests this with **one Moonshot model that was not part of the original
panel selection.** It is a within-family control, **not** a cross-provider
check, and is never described as one.

**Reading 2 is the damaging outcome and is reported plainly if observed.** A
fresh Moonshot judge that behaves like the outsiders would mean the released
panel's positivity is a selection artifact — a more serious finding about the
paper than anything in E0-E2. It is far better discovered here than in review.

---

## 1. Judge selection rule — fixed before inspecting the account

The exact model string is **not** chosen by hand. It is whatever the
following deterministic rule returns when applied to the account's model
list. The rule was committed before that list was retrieved, so no model can
be picked because it flatters the result.

Among Moonshot models available on the account, take those that are:

- **(a)** not `moonshot-v1-32k`, not `kimi-k2.5`, not `kimi-k2.6` — i.e. not
  a member of the released panel;
- **(b)** general-purpose chat models — excluding vision, audio, embedding,
  moderation, and preview-only or explicitly deprecated endpoints.

Among the remainder:

- prefer the **highest `kimi-k*` generation number**;
- if no `kimi-k*` model qualifies, take the **largest `moonshot-v1-*` context
  window**;
- ties broken by **ascending lexicographic model id**.

The resolved id is recorded in the provenance sidecar and in the report
before any rating is made. If the rule returns **no** qualifying model, E3 is
abandoned and reported as not runnable — no substitute is chosen by hand.

## 2. Operational parameters, inherited unchanged

| Field | Value |
|---|---|
| Provider | `kimi` |
| Base URL | `https://api.moonshot.ai/v1` (`config.KIMI_BASE_URL`; the `.cn` endpoint is not used, matching the release) |
| Model | resolved by section 1 |
| Requested temperature | `0.0` |
| Effective temperature | ~~inherited from `_coerce_temperature` unchanged: `1.0` if the resolved id starts with `kimi-k2`, else `0.0`~~ — **superseded by Amendment 1 below: `1.0`** |
| `max_tokens` | the released rule applied unchanged: `4000` if the resolved id starts with `kimi-k2` or `k2`, else `300` |
| Retry policy | `retries=1`, doubling to a 16000 ceiling — unchanged |
| Key source | `KIMI_API_KEY` (**not yet supplied**) |

Temperature and token budget are **inherited from the released treatment
rather than chosen for E3**, so the new judge is configured exactly as a
panel member of its kind would have been. E2 showed that judge configuration
can move a margin by 1.08 points, so deviating here would confound E3.

Disjointness (`crossprovider_disjointness.py`) must **pass** before any
rating: the candidate is not a panel member and not in the generator's
family. A failure stops the run.

## 3. What is judged, and what is untouched

As E0. All 100 items, existing `blinded.json` read as-is (seed 42 and
blind-ids inherited), blinding key for arm assignment only, rubric and
prompts and parser imported verbatim from `evaluation/judges.py`, six
dimensions unchanged, unit mapping unchanged.

Error policy unchanged: failures logged and retried under the unchanged
policy, **no default or imputed score ever written**, complete only at
100/100.

New files only: `ratings_moonshot_e3.json` plus provenance sidecar. The seven
released artifacts are SHA-256 verified before and after and must remain
byte-identical. E3 does not replace, re-weight, or pool with the
pre-registered panel.

## 4. Reference values this is tested against

Released single-judge margins (`docs/lojo_v3.txt`), the five non-feasibility
dimensions, on which **all three** Moonshot judges are positive:

| dimension | k2.5 | k2.6 | moonshot-v1-32k |
|---|---|---|---|
| novelty | +0.28 | +0.40 | +0.40 |
| clarity | +1.34 | +1.30 | +0.86 |
| significance | +0.32 | +0.34 | +0.66 |
| excitement | +0.38 | +0.46 | +0.86 |
| overall | +0.40 | +0.46 | +0.86 |

Feasibility is **excluded from the primary criterion** because the Moonshot
judges are already split on it (-0.36, -0.22, +0.16); it is reported but
carries no pass/fail.

Non-Moonshot judges measured in E0-E2: `grok-4.6`, `grok-4.20-0309-reasoning`,
`grok-4.20-0309-non-reasoning`, `deepseek-chat`.

Mean rank rho against the released panel mean: panel members 0.426, 0.599,
0.644; all four outsiders between 0.008 and 0.261.

## 5. Pre-registered criteria

Let `M[E3,d]` be the single-judge margin from `lojo_sensitivity.py` run
unchanged. Let `m_M[d]` be the mean of the three released Moonshot singles
and `m_X[d]` the mean of the four non-Moonshot singles.

- **S1 (primary).** `M[E3,d] > 0` on **at least 4 of the 5** non-feasibility
  dimensions. All three released Moonshot judges score 5 of 5.
- **S2.** `|M[E3,d] - m_M[d]| < |M[E3,d] - m_X[d]|` on **at least 4 of the 5**
  — the new judge sits nearer the Moonshot centroid than the outsider
  centroid.
- **S3.** Mean Spearman rho against the released panel mean **>= 0.40**. The
  weakest panel member is 0.426; the strongest outsider is 0.261, so 0.40
  separates the two groups cleanly and is fixed here in advance.
- **S4.** Liveness, `judge_liveness.py` unchanged plus the 0.04 floor.
  Descriptive, no pass/fail.

**Verdict rule, fixed now:**

- **Family effect confirmed** — S1 **and** S3 both hold.
- **Mixed** — exactly one of S1, S3 holds.
- **Selection artifact** — **neither** S1 nor S3 holds; a fresh Moonshot
  judge behaves like the outsiders.

S2 is reported alongside and qualifies the verdict; it does not override it.

## 6. What E3 cannot establish, recorded in advance

- One fresh judge cannot distinguish "the Moonshot family rates this way"
  from "these four particular Moonshot models rate this way". Models within a
  provider share training lineage, so family agreement is not independent
  evidence in the way cross-family agreement is.
- E3 says nothing about which panel is correct.
- E3 is **not** a cross-provider check and does not extend the provider count.
- A "family effect confirmed" verdict does **not** rehabilitate the released
  panel's numbers; it only removes one alternative explanation for them.

## 7. Declared deviations and open items

**(a) E3 is blocked.** `KIMI_API_KEY` is not configured; `.env` carries it
commented out. Nothing runs until a key is supplied.

**(b) The resolved model may itself be an alias.** E1 found that
`deepseek-chat` silently resolved to `deepseek-v4-flash`. The API's returned
`model` field is recorded alongside the requested id, and any mismatch is
reported.

**(c) If the resolved model is a `kimi-k2*` variant it runs at temperature
1.0**, non-deterministically, exactly as two of the three released judges did.
This is inherited, not chosen, and is disclosed in the report.

**(d) Estimated cost.** Roughly $0.20, approximate.

## 8. Order of work

1. Supply `KIMI_API_KEY`; record the account's model list verbatim.
2. Apply the section 1 rule; record the resolved id **before** any rating.
3. Disjointness gate — must pass.
4. Synthetic ping.
5. 100 items, criteria S1-S4.
6. Report, and fold into the appendix only if it changes what the appendix
   can claim.

## 8a. Amendment 1 — effective temperature (2026-08-31)

**Made before any benchmark item was rated. Approved by the author before the
run. Forced by an API constraint, not by any observed result.**

The section 1 rule resolved to `kimi-k3`. Under section 2 as originally
written that judge would run at effective temperature `0.0`, because
`OpenAICompatClient._coerce_temperature` matches the literal prefix
`kimi-k2`. The Moonshot API rejects this outright:

```
API 400: invalid temperature: only 1 is allowed for this model
```

E3 was therefore **unrunnable as pre-registered**. This is also a repository
defect: `claude_provider.py` cannot run any `kimi-k3` judge at all.

**Amendment:** effective temperature for E3 is **`1.0`**, applied by an
instance-level override in the runner (`--force-temperature`);
`claude_provider.py` is not modified. This restores the *intent* of section 2
— that the judge be configured exactly as a panel member of its kind would
have been — since the released `kimi-k2.5` and `kimi-k2.6` judges also ran at
a coerced `1.0`. The literal prefix match was an implementation detail of the
released code, not a design choice about E3.

**Scope of the amendment.** Temperature only. `max_tokens` remains `300` as
pre-registered; a synthetic ping (rating no benchmark item) confirmed 300 is
sufficient at temperature 1.0, so no budget change is warranted. Sections 1,
4 and 5 — the selection rule, the reference values and the criteria S1-S4 —
are **untouched**.

**Cost of the amendment, recorded honestly.** E3 is now non-deterministic, as
two of the three released judges were. A rerun would not reproduce it
exactly. The alternative considered and rejected was falling back to
`moonshot-v1-128k`, which runs deterministically at `0.0` but would have
violated the section 1 selection rule and tested an older non-reasoning model.

## 8b. Amendment 2 — max_tokens (2026-08-31)

**Approved by the author before the amended run. Forced by observed judge
behaviour, not by any observed margin, score, or analysis result.**

Amendment 1 fixed temperature but left `max_tokens` at the pre-registered
`300`. A first attempt under that configuration produced **17 errors in 21
items, with only 4 rated**. Every failure was `empty response`: the HTTP call
succeeded, but `output_tokens` came back pinned at exactly `300` and then
`600` on retry — the caps. `kimi-k3` consumes its entire output budget on
hidden reasoning and emits no content.

This is the exact failure mode `evaluation/judges.py` documents for
`kimi-k2*`, and the exact reason the released run gave `kimi-k2.5` and
`kimi-k2.6` a budget of `4000`.

**Why the original 300 was wrong.** It was inferred from the synthetic ping,
which succeeded using 242 of 300 output tokens on a trivial item. Real
benchmark tuples are far longer and leave no room. That inference was
mistaken and is recorded as such.

**Amendment:** `max_tokens` for E3 is **`4000`**, the same budget the released
run gave the reasoning judges of this family. Verified before the amended run
on a real benchmark item (`b001`); that probe's score was **discarded** and
written to no ratings file.

**The 4 items rated at 300 are discarded and all 100 are re-run at 4000.**
E2 measured a 1.08-point feasibility-margin swing from a configuration change
on a single base model, so mixing two budgets inside one judge would make E3
indefensible. `ratings_moonshot_e3.json` is deleted before the amended run
rather than resumed.

**Scope.** `max_tokens` only. Sections 1, 4 and 5 — the selection rule, the
reference values and the criteria S1-S4 — remain untouched, as they were
under Amendment 1. No criterion, threshold or verdict rule has been altered
at any point.

**Recorded honestly:** E3 required two amendments before it could run at all.
Both were forced by API and model behaviour rather than by results, and both
were approved before the run they affected. A reader is entitled to weigh
that E3 was the most operationally fragile of the four experiments.

## 9. Signature

Nothing in sections 1, 2, 4 or 5 may be revised after the account's model
list is retrieved.
