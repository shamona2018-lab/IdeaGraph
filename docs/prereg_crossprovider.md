# Pre-registration — cross-provider judge check (CrossVal-100 v3)

**Status:** pre-registered, not yet run. Written before any judging API call.
**Date written:** 2026-08-29
**Scope:** appendix-level cross-provider replication, IdeaGraph / CrossVal-100 v3

This document fixes, in advance, every analysis decision for an
appendix-level cross-provider judging check. Nothing below is to be
adjusted after results are seen. If something must change once the run
starts, the run stops and the change is escalated for a decision, and
every deviation is listed in the final report.

---

## 0. Scope and standing

This is an **appendix-level robustness check**. It does **not**:

- replace the pre-registered three-judge Moonshot panel;
- re-weight, re-rank, or pool with that panel for any reported quantity;
- alter the primary analysis, the non-inferiority tests, Nov-A / Feas-A /
  NFT, or any number already reported in the paper.

The primary analysis remains exactly the released three-judge panel
(`kimi/moonshot-v1-32k`, `kimi/kimi-k2.5`, `kimi/kimi-k2.6`, 300 ratings).
The Grok judge is reported **alongside** it as an independent-provider
replication, and is reported whether it agrees or disagrees.

It addresses one stated limitation only: that the released panel is
single-provider (all Moonshot), so panel agreement cannot be separated
from shared-provider idiosyncrasy.

---

## 1. Judge under test

| Field | Value |
|---|---|
| Provider | `xai` (xAI), OpenAI-compatible chat-completions |
| Base URL | `https://api.x.ai/v1` (`config.XAI_BASE_URL`) |
| Exact model string sent to the API | `grok-4.6` |
| Judge name recorded in ratings | `xai/grok-4.6` |
| Requested temperature | `0.0` |
| Effective temperature | `0.0` — `OpenAICompatClient._coerce_temperature` coerces only `kimi-k2*`; `xai` is not coerced |
| `max_tokens` | `4000` (see 1.1) |
| Retry policy | `retries=1`, budget doubles per attempt to a 16000 ceiling — unchanged from `evaluation/judges.py` |
| API seed | not set; provider exposes none |
| Key source | environment variable `GROK_API_KEY` |
| Planned run date | 2026-08-29 (recorded exactly, per run, in the provenance sidecar) |

### 1.1 Why max_tokens = 4000, fixed in advance

`grok-4.6` is a reasoning model: it spends output budget on hidden
reasoning tokens before emitting content. A probe of this account on
2026-08-29 returned `completion_tokens: 1` alongside
`reasoning_tokens: 225` on a one-word answer. `evaluation.judges.build_panel`
assigns `max_tokens=300` to every model whose name does not start with
`kimi-k2`/`k2`, which would very likely yield empty responses and
spurious `EvaluationError`s for this judge.

`4000` is therefore fixed here **in advance**, and is the same budget the
released run gave the two reasoning judges (`kimi-k2.5`, `kimi-k2.6`; see
`docs/model_versions.md`). This is an operational parameter, not an
analysis parameter: it cannot change any score, only whether a response is
returned at all. It will not be tuned after seeing results. If 4000 proves
insufficient, that is reported as an error rate (section 3), not silently
raised.

---

## 2. What is judged, and what is left untouched

- **All 100 blinded items.** No subsetting, no sampling, no early stop.
- **The existing frozen blinded view**, `data/crossval/eval_out/blinded.json`,
  is read as-is. The benchmark is *not* re-blinded, so blinding seed 42 and
  the blind-id assignment are inherited byte-identically rather than
  reproduced.
- **The existing blinding key**, `data/crossval/eval_out/blinded_key.json`,
  is read only at analysis time to assign arms. Never shown to the judge.
- **The rubric and prompts are unchanged.** `RUBRIC`, `_JUDGE_SYSTEM`,
  `_judge_user_prompt`, and `_parse_scores` are imported from
  `evaluation/judges.py` and used verbatim. No re-wording, no added
  instruction, no JSON-schema change.
- **Six dimensions, unchanged**, in the frozen order:
  `novelty`, `feasibility`, `clarity`, `significance`, `excitement`, `overall`
  — each an integer 1-5 on the existing anchors.
- **Unit mapping unchanged**: `score_unit = (score - 1) / 4`.

**Files that must remain byte-identical** (verified by SHA-256 before and
after the run, and reported):

- `data/crossval/eval_out/ratings.json` (the 300 released ratings)
- `data/crossval/eval_out/blinded.json`
- `data/crossval/eval_out/blinded_key.json`
- `data/crossval/crossval100.jsonl`, `crossval_generated.jsonl`,
  `crossval_published.jsonl`
- `data/crossval/eval_out/report.md`

**New files only.** Grok ratings are written to a new path,
`data/crossval/eval_out/ratings_grok.json`, in the same shape as the
released file (`{"per_item": {blind_id: {judge_name: {dim: int}}},
"skipped": []}`). Because that shape carries no provenance fields, and
because changing the shape would break `judge_liveness.py`,
`lojo_sensitivity.py`, and `icc_uncertainty.py`, per-run provenance is
recorded in a **sidecar**, `data/crossval/eval_out/ratings_grok_meta.json`,
carrying: resolved model string, provider, base URL, temperature,
`max_tokens`, retry policy, run start/end timestamps (ISO 8601, UTC+3),
per-item call outcome, per-item token usage, and the SHA-256 of the input
blinded view. A merged 4-judge view used only for agreement and ICC is
written to `data/crossval/eval_out/ratings_merged_crossprovider.json`,
also new.

---

## 3. Error policy

A call that fails, times out, or returns unparseable or out-of-range JSON
is an **error**. It is logged with the item id, attempt number, and the
raw response prefix, and it is retried under the unchanged policy
(`retries=1`, doubling budget). If it still fails, it is recorded as a
failure and reported in the error count.

**No default, fallback, imputed, or substituted score is ever written.**
An unrated cell stays absent. This is deliberate: a truncated response
falling through to a default value that then cleared a gate is one of the
defects the paper reports, and reproducing it here would be
self-refuting.

The run is reported as complete only at 100/100. Anything less is reported
as a partial run with the exact count, and every affected item is named.

---

## 4. Liveness criteria — reused unchanged from the paper

For each judge x dimension x arm cell (here: 1 judge x 6 dimensions x
2 arms = 12 cells), computed on the raw 1-5 integer scores with
population variance (`statistics.pvariance`), matching `judge_liveness.py`:

- **Degenerate** — the cell takes a **single distinct value** (variance 0).
- **Near-degenerate** — the cell's **variance < 0.04**.

Also reported, from the same script unchanged: whether any two dimensions
are identical across all 100 items for this judge (the "copying one score
into several fields" check that flagged `excitement == overall` for
`kimi/moonshot-v1-32k`).

`judge_liveness.py` is run **unmodified** on the new ratings file; it
prints distinct-count and variance per cell and flags constant cells. The
0.04 near-degeneracy floor is applied to the variances it reports.

**Pre-committed:** degeneracy in the Grok judge is a *finding to report*,
not a defect to fix, and not grounds for re-running, re-prompting, or
swapping the model. If Grok is degenerate or near-degenerate on any cell,
that is stated plainly in the summary and the appendix table.

---

## 5. Severity ordering — the reproduction criterion, fixed numerically

### 5.1 Definitions

- **Single-judge margin** for judge *j* on dimension *d*:
  `M[j,d] = mean(gen items, 1-5 score) - mean(pub items, 1-5 score)`,
  unit of analysis the item, n = 50 per arm. This is exactly the
  `SINGLE:` block of `lojo_sensitivity.py`, run unchanged.
- **Severity ordering on feasibility**: judges ranked by `M[j,feasibility]`
  ascending. More negative = more severe toward generated ideas.

### 5.2 The released ordering being tested against

From `docs/lojo_v3.txt` (released, unmodified), feasibility, `SINGLE:` blocks:

| judge | gen | pub | M (gen-pub) | two-sided 95% Welch CI |
|---|---|---|---|---|
| `kimi/kimi-k2.5` | 3.66 | 4.02 | **-0.36** | [-0.67, -0.05] |
| `kimi/kimi-k2.6` | 3.60 | 3.82 | **-0.22** | [-0.53, +0.09] |
| `kimi/moonshot-v1-32k` | 4.00 | 3.84 | **+0.16** | [+0.05, +0.27] |

Severity, most to least: `kimi-k2.5`, then `kimi-k2.6`, then
`moonshot-v1-32k`. The degenerate judge (`moonshot-v1-32k`) is the only
one with a positive feasibility margin.

### 5.3 Pre-registered criteria

`grok-4.6` is a **new** judge with no prior rank, so "the ordering
reproduces" cannot mean "Grok lands in a predicted slot". It is defined as
the following four checks, each decided numerically:

- **P1 — sign (primary).** `M[grok,feasibility] < 0`.
  *Reproduces* if strictly negative; *fails* if strictly positive;
  *indeterminate* if it rounds to exactly 0.00 at 2 dp.
- **P2 — magnitude compatibility.** `M[grok,feasibility]` lies within the
  union of the two live judges' two-sided 95% Welch CIs, i.e. within
  **[-0.67, +0.09]**.
- **P3 — the degenerate judge stays the outlier.** In the 4-judge severity
  ordering, `M[moonshot,feasibility] (+0.16) > M[grok,feasibility]` — i.e.
  `moonshot-v1-32k` remains strictly the least severe judge on feasibility.
- **P4 — direction on the other five dimensions.** The released full-panel
  margins are positive on all five non-feasibility dimensions
  (novelty +0.36, clarity +1.17, significance +0.44, excitement +0.57,
  overall +0.57). *Reproduces* if `M[grok,d] > 0` for **at least 4 of those 5**.

### 5.4 Verdict rule, fixed in advance

- **Reproduces** — P1 **and** P3 both hold.
- **Partially reproduces** — P1 holds, but P2 or P3 fails.
- **Does not reproduce** — P1 fails.

P4 is reported alongside and qualifies the verdict; it does not override it.

A "does not reproduce" outcome is a publishable negative result and will
be reported as such, without re-specification, model substitution, or
additional runs.

---

## 6. Agreement and reliability — descriptive, no pass/fail

Reported for completeness, with **no pre-registered threshold** and no gate
attached, so that they cannot become a post-hoc criterion:

1. **Pairwise agreement**, Grok vs each of the three Moonshot judges, per
   dimension and pooled: exact-match rate, within-plus-or-minus-1 rate, and
   quadratic-weighted Cohen's kappa on the 1-5 integer scores.
2. **ICC(2,1) and ICC(2,k)**, two-way random effects, absolute agreement,
   per dimension and averaged over the six — via `icc_uncertainty.py` run
   unchanged on the merged 4-judge file, with item-level stratified
   bootstrap 95% CIs (B = 5000, seed 20260823, as released).

These describe how far the cross-provider judge sits from the panel. They
do not decide section 5.

---

## 7. Disjointness precondition (verified before any rating)

The paper's precondition is that the generator must not sit on the judge
panel. To be confirmed before the first rating call:

- `grok-4.6` / provider `xai` is **not** the generator
  (`deepseek/deepseek-chat`, provider `deepseek`);
- `xai/grok-4.6` is **not** a member of the released panel
  (`kimi/moonshot-v1-32k`, `kimi/kimi-k2.5`, `kimi/kimi-k2.6`), which is
  read from the released `ratings.json` rather than asserted by hand.

**Declared deviation:** the brief asks that this run via "the repo's own
disjointness check". No such check exists in this repository — see 8(c).

---

## 8. Declared deviations and open items

Recorded before the run, per the requirement to list every deviation:

**(a) `metrics.py` is not the serialization contract.** The brief
describes `evaluation/metrics.py` as holding the frozen serialization
contract. It does not: it holds RAS, DI / Div-Pair, and NFT definitions.
The serialization contract lives in `serialize_manifest.py` with
`docs/serialization_manifest.json`. Nothing in this check touches either.

**(b) `judge_liveness.py` does not itself apply the 0.04 floor.** It flags
only constant cells, and prints per-cell variance. The 0.04
near-degeneracy threshold is applied to its reported variances. The script
is not modified.

**(c) No disjointness check exists in the repo.** The nearest existing
guard is the duplicate-judge-name check in `build_panel` / `rate_all`,
which does not compare against the generator. Satisfying Step 2 as written
is therefore impossible. Proposed: a **new** file
`crossprovider_disjointness.py` that reads the panel from the released
`ratings.json` and the generator identity from `docs/model_versions.md`
and `config.py`, and exits non-zero on any overlap. This is new code, not
an existing repo check, and is flagged as a deviation from Step 2.

**(d) `build_panel` cannot be used as-is.** It would assign
`max_tokens=300` to `grok-4.6` (1.1). Rather than edit
`evaluation/judges.py` — a released file — the runner constructs the
`Judge` directly with `max_tokens=4000`, importing the rubric, prompts,
and parser from `evaluation/judges.py` unchanged. `evaluation/judges.py`
stays byte-identical.

**(e) No `main.tex` or `custom.bib` exists in this repository.** The hard
constraints reference both. Neither is present, and no `.tex` file of any
kind is. The appendix draft is therefore delivered as a standalone file,
`docs/appendix_crossprovider.md`, containing the 400-word-maximum section
and its single table, ready to paste. No `.tex` file is created, edited,
or touched, and no reference or bibliography entry is added anywhere.

**(f) Estimated cost.** Roughly 100-120 calls at 1-2k prompt tokens and up
to 4k output tokens each; on the configured rate table this is on the
order of $1-3. The rate table at `config.py:325` is grok-2-era and may
understate `grok-4.6`, so this is approximate.

---

## 9. Analysis plan, in order

1. Verify disjointness (section 7). Stop on any overlap.
2. Record SHA-256 of all frozen files (section 2).
3. Judge 100 items, write `ratings_grok.json` plus provenance sidecar
   (sections 2, 3).
4. Re-verify SHA-256 of all frozen files; report unchanged.
5. Liveness, `judge_liveness.py` unchanged, plus 0.04 floor (section 4).
6. Per-dimension single-judge margins, `lojo_sensitivity.py` unchanged
   (5.1).
7. Severity ordering, P1-P4, verdict rule (5.3, 5.4).
8. Pairwise agreement and ICC (section 6).
9. Report: plain summary, then `docs/appendix_crossprovider.md` (400 words
   maximum, one table), listing every deviation from this document.

---

## 10. Signature

Nothing in sections 1-6 may be revised after the first rating call. Any
necessary change stops the run and is escalated for a decision rather than
applied.
