# Pre-registration — E4, disentangling panel membership from model generation

**Status:** pre-registered, not yet run. Written before any judging API call.
**Date written:** 2026-08-31
**Predecessors:** E0 (`docs/prereg_crossprovider.md`), E1/E2
(`docs/prereg_crossprovider_followup.md`), E3 (`docs/prereg_moonshot_e3.md`).

---

## 0. The confound E4 exists to resolve

E3 returned **SELECTION ARTIFACT**: `kimi-k3`, a Moonshot model, behaved like
the non-Moonshot judges on every criterion (S1 0/5, S2 0/5, S3 rho 0.077).
That falsified the "sign tracks provider family" reading built after E1.

But two explanations remain, and E0-E3 cannot separate them, because the two
properties are perfectly confounded across every judge measured so far:

| judge | in released panel | generation | margins |
|---|---|---|---|
| `moonshot-v1-32k` | yes | older | positive on 5/6 |
| `kimi-k2.5` | yes | older | positive on 5/6 |
| `kimi-k2.6` | yes | older | positive on 5/6 |
| `kimi-k3` | no | newer | negative on 6/6 |
| `grok-4.6` | no | newer | negative on 6/6 |
| `grok-4.20-*` (x2) | no | newer | negative on most |
| `deepseek-chat` | no | newer | negative on 6/6 |

**Every panel member is an older generation. Every dissenting judge is newer.**
So the pattern may be:

1. **Panel membership** — the released panel was selected, by whatever route,
   in a way that favours positive margins; or
2. **Model generation / capability** — newer and stronger models simply rate
   machine-generated ideas below published ones.

Reading 2 involves no impropriety and would be a substantive, publishable
finding. Reading 1 is a methodological problem. They demand different
responses from the paper, so the distinction is worth one more run.

E4 breaks the confound with a judge that is **older generation and Moonshot
family, like the panel, but not in the panel.**

## 1. Judge

| Field | Value |
|---|---|
| Provider | `kimi` |
| Base URL | `https://api.moonshot.ai/v1` |
| Model | `moonshot-v1-128k` |
| Requested temperature | `0.0` |
| Effective temperature | `0.0` — `_coerce_temperature` matches only `kimi-k2*`; **no amendment needed** |
| `max_tokens` | `300` — released rule unchanged (not a `kimi-k2*` model) |
| Retry policy | `retries=1`, doubling to 16000 — unchanged |

Chosen because it is the **only** model on the account that is older
generation, Moonshot family, general-purpose, and not a released panel
member. `moonshot-v1-8k` shares those properties but has a smaller context
window and is otherwise identical; `moonshot-v1-auto` is a router alias, and
`kimi-k2.7-code` is code-specialised.

Unlike E3, this configuration requires **no amendments**: it runs
deterministically at temperature 0.0 and is non-reasoning. Before the run,
both a synthetic ping **and a probe on one real benchmark item** must
succeed — E3 showed that a passing synthetic ping does not establish that the
budget is sufficient for real items. The probe's score is discarded.

Disjointness must pass.

## 2. Criteria — thresholds copied unchanged from E3

The thresholds below are **identical to E3's S1-S3 and are not re-tuned**,
so E3 and E4 are directly comparable. `m_M[d]` is the mean of the three
released Moonshot singles; `m_X[d]` the mean of the five non-panel judges
measured in E0-E3.

- **G1 (primary).** `M[E4,d] > 0` on **at least 4 of the 5** non-feasibility
  dimensions.
- **G2.** `|M[E4,d] - m_M[d]| < |M[E4,d] - m_X[d]|` on **at least 4 of 5**.
- **G3.** Mean Spearman rho against the released panel mean **>= 0.40**.
- **G4.** Liveness, 0.04 floor. Descriptive.

**Verdict rule, fixed now:**

- **GENERATION EXPLAINS IT** — G1 **and** G3 hold. A non-panel judge of the
  panel's own generation behaves like the panel, so what predicts the sign is
  model generation, not panel membership. Reading 2.
- **MIXED** — exactly one of G1, G3 holds.
- **PANEL MEMBERSHIP EXPLAINS IT** — **neither** holds. A judge of the same
  family *and* generation as the panel still behaves like the outsiders once
  it is outside the panel. Reading 1.

## 3. The evidence is asymmetric, and this is committed in advance

`moonshot-v1-8k`, `-32k` and `-128k` are very probably the **same base model
served at different context lengths**. `moonshot-v1-32k` is a released panel
member. Therefore:

- A **positive** E4 result (GENERATION EXPLAINS IT) is **weak evidence**,
  close to tautological: it may show only that a model agrees with itself
  under a longer context window. It will be reported as weak and will **not**
  be presented as clearing the panel.
- A **negative** E4 result (PANEL MEMBERSHIP EXPLAINS IT) is **strong
  evidence**: a near-twin of a panel member, same family and same generation,
  disagreeing with that panel would leave panel membership as the only
  property that still tracks the sign.

This asymmetry is fixed **before** the result is seen precisely so that a
positive outcome cannot later be described as exonerating.

A further caveat, recorded now: `moonshot-v1-32k` is the judge that **fails
the liveness invariant** on three cells. If `moonshot-v1-128k` is the same
base model, it may inherit that degeneracy. G4 will show this, and a
degenerate E4 judge weakens G1 regardless of sign.

## 4. Common to all experiments

All 100 items; existing `blinded.json` read as-is (seed 42 and blind-ids
inherited); blinding key for arm assignment only; rubric, prompts and parser
imported verbatim from `evaluation/judges.py`; six dimensions unchanged.
Errors logged and retried, **never defaulted**; complete only at 100/100. New
files only (`ratings_moonshot_e4.json` plus sidecar); the seven released
artifacts SHA-256 verified before and after and must remain byte-identical.
E4 does not replace, re-weight or pool with the pre-registered panel.

Estimated cost: roughly $0.05.

## 5. What E4 cannot establish

- It cannot rule out that some third property, correlated with both panel
  membership and generation, drives the sign.
- It cannot say which judges are correct.
- With one judge per cell of the design, every conclusion here is directional,
  not quantitative.

## 5a. OUTCOME — E4 NOT RUNNABLE (2026-08-31)

**No benchmark item was ever rated under E4. No criterion was evaluated.**

`moonshot-v1-128k` returns `API 404: Not found the model ... or Permission
denied`. A full callability sweep of the account's advertised list found that
**only 4 of 12 advertised models are actually callable**, and the entire
`moonshot-v1-*` line is unreachable:

| model | callable | note |
|---|---|---|
| `kimi-k2.5` | **no** (404) | **released panel member** |
| `kimi-k2.6` | yes | released panel member |
| `kimi-k2.7-code` | yes | code-specialised |
| `kimi-k2.7-code-highspeed` | yes | code-specialised |
| `kimi-k3` | yes | used as E3 |
| `moonshot-v1-8k` / `-32k` / `-128k` | **no** (404) | `-32k` is a **released panel member** |
| `moonshot-v1-auto` | no (404) | router alias |
| all `*-vision-preview` | no (404) | excluded anyway |

E4 required an older-generation, general-purpose, non-panel Moonshot model.
**No such model is reachable.** The only callable non-panel Moonshot models
are `kimi-k2.7-code` and `kimi-k2.7-code-highspeed`, both code-specialised —
a confound at least as bad as the one E4 exists to remove — and `kimi-k3`,
already spent as E3.

Per the discipline used throughout, **no substitute is chosen by hand.** E4
is abandoned and reported as not runnable.

**Consequence, to be stated in the appendix:** the confound identified in
section 0 — panel membership versus model generation — **cannot be resolved
with the available accounts.** E3's SELECTION ARTIFACT verdict therefore
stands as pre-registered, but the competing generation/capability explanation
cannot be excluded, and the appendix must present both readings as live.

## 5b. Incidental finding — the released panel is not reproducible

Materially more important than E4 would have been.

**Only one of the three released panel judges is callable on this account:**
`kimi-k2.6`. Both `kimi-k2.5` and `moonshot-v1-32k` return 404. The released
300 ratings therefore **cannot be regenerated** with this key, and neither can
any leave-one-judge-out or re-run analysis that requires them.

Recorded honestly: the API message is `"Not found the model ... or Permission
denied"`, which is ambiguous. It is **not** possible to distinguish, from this
account alone, between:

- the models having been retired by the provider, and
- the models not being enabled for this particular key or tier.

Either way, on the account used for this work, two thirds of the
pre-registered panel are unreachable. Establishing which explanation holds
would require a second Moonshot account or a statement from the provider, and
is left open.

This bears directly on the paper's reproducibility claims and belongs in the
appendix regardless of what happens to E3's verdict.

Artifacts: `docs/moonshot_model_list_2026-08-31.json`,
`docs/moonshot_callable_2026-08-31.json`,
`docs/moonshot_callability_2026-08-31.txt`.

## 6. Signature

Nothing in sections 1-3 may be revised after the first rating call.
