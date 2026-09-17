# Pre-registration — E5, does model generation predict severity?

**Status:** pre-registered, not yet run. Written before any E5 judging call.
**Date written:** 2026-08-31
**Predecessors:** E0-E3 completed; E4 not runnable
(`docs/prereg_moonshot_e4.md` section 5a).

---

## 0. The confound, and why xAI can break it

E3 returned SELECTION ARTIFACT: the judges giving positive margins are
exactly the three that were in the released panel. But panel membership is
perfectly confounded with model generation — every panel member is older,
every dissenting judge newer — so two readings survive:

1. **Panel membership.** The released panel was selected in a way that
   favours positive margins.
2. **Model generation.** Newer, stronger models simply rate machine-generated
   ideas below published ones.

E4 would have separated them inside Moonshot and is not runnable. E5
separates them a different way: **inside xAI, where panel membership is held
constant at zero.** None of the xAI models is or ever was a panel member, so
any severity gradient across them cannot be a panel-selection effect. If
severity tracks generation there, reading 2 gains direct support and E3's
verdict is most likely explained by model age rather than panel construction.

## 1. The ladder

Four xAI models spanning four generations, **holding the reasoning mode
constant** (all reasoning variants), since E2 measured a 1.08-point swing
from the reasoning toggle alone and mixing modes would re-confound the test.

| rung | model | status |
|---|---|---|
| 1 | `grok-4.20-0309-reasoning` | **already measured** (E2): feasibility -0.26 |
| 2 | `grok-4.3` | **to run** |
| 3 | `grok-4.5` | **to run** |
| 4 | `grok-4.6` | **already measured** (E0): feasibility -1.40 |

**Recorded honestly: two of the four rungs were measured before this
pre-registration was written.** E5 is therefore only partly blind. T1 below
is the genuinely blind test — it concerns solely the two new rungs and their
order. T3 is partly determined by data already in hand and is reported as
corroborative, not as independent evidence.

## 2. Configuration

Provider `xai`, temperature requested `0.0` (xAI is not coerced), retry
policy unchanged, `max_tokens` `4000` — matching E0 and E2, so budget is held
constant across the whole ladder. Any deviation forced by a model rejecting
this configuration stops the run and is escalated, as in E3.

Both new judges must pass the disjointness gate. Before either full run, a
synthetic ping **and a probe on a real benchmark item** must succeed; the
probe's score is discarded. E3 established that a passing synthetic ping does
not show the budget suffices for real items.

## 3. Criteria

Let `M[j]` be the single-judge feasibility margin from `lojo_sensitivity.py`
run unchanged. Generation index: `4.20 -> 1`, `4.3 -> 2`, `4.5 -> 3`,
`4.6 -> 4`.

- **T1 (primary, fully blind).** `M[grok-4.3] > M[grok-4.5]` — the later
  generation is the more severe of the two new rungs.
- **T2.** Both new rungs interpolate between the known endpoints, within one
  delta (0.30) of tolerance at each end:
  `-1.70 <= M[grok-4.5] <= M[grok-4.3] <= +0.04`.
- **T3 (corroborative only).** Spearman rho between generation index and
  margin across all four rungs `<= -0.80`. With n = 4 this tolerates one
  adjacent inversion. Partly determined by rungs 1 and 4, already known.
- **T4.** Mean rank rho against the released panel mean for each new judge,
  read against the existing ladder (4.20-reasoning 0.261, 4.6 0.008).
  Descriptive.
- **T5.** Liveness, 0.04 floor, both judges. Descriptive.

**Verdict rule, fixed now:**

- **GENERATION PREDICTS SEVERITY** — T1 **and** T3 hold.
- **MIXED** — exactly one of T1, T3 holds.
- **GENERATION DOES NOT PREDICT SEVERITY** — neither holds.

T2 qualifies the verdict; it does not override it.

## 4. What each outcome licenses, fixed in advance

- **GENERATION PREDICTS SEVERITY** — reading 2 is supported. E3's SELECTION
  ARTIFACT verdict stands as pre-registered, but the most likely explanation
  becomes model age rather than panel construction, and the appendix says so.
  This does **not** vindicate the released panel's numbers: it would mean the
  panel is old, not that it is right.
- **GENERATION DOES NOT PREDICT SEVERITY** — reading 2 loses its main
  support inside the one provider where it can be tested cleanly, and panel
  membership survives as the better explanation. That is the more serious
  outcome for the paper and is reported plainly.
- **MIXED** — the confound stays open and the appendix says so.

## 5. What E5 cannot establish

- It tests generation **inside xAI only**. That Moonshot behaves the same way
  is an inference, not a measurement, and is labelled as such.
- Vendor generation numbers are marketing labels, not a measured capability
  scale. "Later" does not strictly mean "stronger".
- One judge per rung; every conclusion is directional, not quantitative.
- E5 says nothing about which judges are correct.

## 6. Common to all experiments

All 100 items; frozen `blinded.json` read as-is; rubric, prompts and parser
imported verbatim; six dimensions unchanged; errors logged and retried,
**never defaulted**; complete only at 100/100; new files only; the seven
released artifacts SHA-256 verified before and after and must remain
byte-identical; no re-weighting of the pre-registered panel. Estimated cost
roughly $0.60.

## 7. Signature

Nothing in sections 1-4 may be revised after the first E5 rating call.
