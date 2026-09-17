# Pre-registration — E6, topic-stripped re-judge (closing the §5.4 channel for the added judges)

**Status:** pre-registered, not yet run. Written before any E6 judging call.
**Date written:** 2026-08-31
**Predecessors:** E0-E5 complete; E4 not runnable.

---

## 0. What E6 closes, and what it cannot

The paper's §5.4 finds the judge payload's TOPIC line separates the arms
(length rho 4.53, omega 0.60, zero shared topic strings, 88% single-threshold
arm accuracy, one generated item whose topic label is its withheld title).
Every E0-E5 rating inherited that leak, because all used the frozen
`blinded.json` verbatim — recorded as a defect of those runs in the author
checklist's terms ("if run with the TOPIC line removed it also closes the
§5.4 leak"; it was not).

E6 re-judges all 100 items with the topic channel closed, for every judge
still callable. It therefore makes the **appendix replication** leak-free on
that channel. It cannot repair the released panel's own ratings: two of the
three panel judges are no longer callable, so the primary analysis stays
leak-exposed and is not re-interpreted. E6 also does **not** address tuple
field-length parity (§5.3); the normalization re-judge remains the next
release's item.

## 1. The payload change — one field, prompt function verbatim

The frozen `data/crossval/eval_out/blinded.json` is read, the `topic` key is
**deleted from every item**, and the result is written to a NEW file,
`data/crossval/eval_out/blinded_notopic.json`. Everything else — the seven
tuple fields, the blind ids, the item order — is byte-identical.

`_judge_user_prompt` is still imported and used **verbatim**. With the field
absent it renders the constant line `TOPIC: (unspecified)` for every item, so
the line carries zero arm information while the prompt template, rubric,
parser and retry policy remain exactly the released ones. The blinding key
applies unchanged (blind ids are untouched), so every E6 rating pairs 1:1
with its E0-E5 counterpart.

Before any rating: assert all 100 derived items lack `topic`, all other
fields match the frozen view exactly, and the rendered prompt's first line is
identical across all 100 items. Record SHA-256 of the derived view in every
sidecar. The seven released artifacts are verified byte-identical before and
after, as always.

## 2. Judges and configurations — proven configs, frozen here

All eight callable judges, each at the exact configuration that produced its
with-topic run (E2 showed configuration moves margins; nothing may differ
between a judge's two runs except the payload):

| judge | max_tokens | temperature (effective) | with-topic reference |
|---|---|---|---|
| `xai/grok-4.6` | 4000 | 0.0 | E0 |
| `xai/grok-4.20-0309-reasoning` | 4000 | 0.0 | E2 |
| `xai/grok-4.20-0309-non-reasoning` | 4000 | 0.0 | E2 |
| `xai/grok-4.3` | 4000 | 0.0 | E5 |
| `xai/grok-4.5` | 4000 | 0.0 | E5 |
| `kimi/kimi-k3` | 4000 | 1.0 (forced, per E3 Amdt 1) | E3 |
| `deepseek/deepseek-chat` | 300 | 0.0 | E1 (violation control; stays labelled) |
| `kimi/kimi-k2.6` | 4000 | 1.0 (coerced) | **released panel run, 2026-08-22** |

`kimi-k2.6` is the one released panel judge still callable. Its pairing is
the only direct measurement of the topic channel on a panel member, and it is
**confounded with nine days of possible model drift** behind an unchanged
model string; it is therefore descriptive (U5), never a verdict input.
`deepseek-chat` remains a disjointness-violation control and is never pooled.

Error policy, retry policy, complete-or-partial reporting: unchanged from
E0-E5. New files only: `ratings_nt_<judge>.json` plus sidecars.

## 3. Criteria, fixed before any result

With-topic feasibility margins, for reference: grok-4.6 −1.40, 4.20-r −0.26,
4.20-nr −1.34, 4.3 −1.02, 4.5 −1.18, kimi-k3 −1.26, deepseek −0.74,
kimi-k2.6 (released) −0.22. All eight negative.

- **U1 (primary).** The feasibility margin remains strictly negative for at
  least **7 of the 8** judges under the topic-stripped payload.
- **U2 (leak-magnitude bound).** Per-judge paired shift
  `ΔM = M_notopic − M_topic` on feasibility. Pre-committed reading: if every
  |ΔM| ≤ 0.30 (the paper's δ), the topic channel did not materially drive the
  added-judge feasibility verdicts and the appendix may say so; any judge
  with |ΔM| > 0.30 is reported as materially topic-sensitive and its
  with-topic number is flagged.
- **U3.** The xAI generation gradient survives: Spearman(generation index,
  topic-stripped feasibility margin) over the four rungs ≤ **−0.80**.
- **U4.** Liveness, `judge_liveness.py` unchanged plus the 0.04 floor, every
  judge. Descriptive.
- **U5.** `kimi-k2.6` released-vs-E6 paired comparison, all six dimensions.
  Descriptive only (drift confound above).

**Verdict rule, fixed now:**

- **LEAK-ROBUST REPLICATION** — U1 and U3 both hold.
- **PARTIALLY LEAK-DRIVEN** — exactly one holds.
- **LEAK-DRIVEN** — neither holds; the E0-E5 added-judge results were
  substantially a topic artifact, and that is reported plainly, including in
  the appendix, whose current numbers would then not stand.

Either direction of U2 is informative and neither is a failure of the
experiment: an unchanged margin bounds the leak's effect for that judge; a
large shift measures it.

## 4. Cost and order

Roughly $1.90 (~800 calls). Order: build and verify the derived view; run
the eight judges (interleaved/parallel is fine — each writes its own files);
verify frozen artifacts; evaluate U1-U5; fold into the appendix in one
rewrite, replacing the with-topic numbers or annotating them, per §3.

## 5. Signature

Nothing in sections 1-3 may be revised after the first E6 rating call.
