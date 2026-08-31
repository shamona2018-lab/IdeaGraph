> ## ⚠ CORRECTION — DO NOT USE THIS DRAFT AS IT STANDS (2026-08-31)
>
> **The central claim below is withdrawn.** This draft states that the sign of
> the comparison "tracks the judging family". E3 (`docs/prereg_moonshot_e3.md`)
> falsified that: `kimi-k3`, a **Moonshot** model, behaves like the
> non-Moonshot judges on every pre-registered criterion — negative on all six
> dimensions, rank rho 0.077 against the panel mean, versus 0.426-0.644 for
> panel members. Family does not predict the sign.
>
> What survives is narrower: the judges that give positive margins are exactly
> the three that were **in the released panel**. Whether that reflects panel
> selection or model generation is an open confound — E4 was designed to
> resolve it and is **not runnable** (`docs/prereg_moonshot_e4.md` section 5a);
> E5 tests it a different way.
>
> A full rewrite covering E0-E3, E4-not-runnable, E5 and the reproducibility
> finding replaces this file once E5 completes. **Do not paste this version
> into the paper.**

# Appendix: cross-provider judge checks

*Draft for pasting into the paper. No `.tex` file was created or modified —
none exists in this repository. Body text below is 387 words; the table and
its note are additional.*

*Supersedes the E0-only draft. Covers E0 (`xai/grok-4.6`), E1 (generator-family
violation control) and E2 (reasoning toggle). Pre-registrations:
`docs/prereg_crossprovider.md`, `docs/prereg_crossprovider_followup.md`.*

---

## Cross-provider judge checks

The panel of Section 5 is three Moonshot models, so its internal agreement
cannot be distinguished from shared-provider idiosyncrasy. We pre-registered
and ran four further judges over the same 100 blinded items, the same frozen
rubric and the same blinding key: three xAI models, and — as a deliberate,
separately reported violation of the generator-exclusion precondition — one
DeepSeek model. All four returned 100/100 parseable ratings with no
substituted defaults, and all four are live on every judge x dimension x arm
cell under the 0.04 variance floor that `moonshot-v1-32k` fails on three. The
released ratings, benchmark and blinding key are byte-identical after every
run, and none of these judges re-weights the pre-registered panel.

The sign of the comparison tracks the judging family. The three Moonshot
judges give positive margins on five of six dimensions. Every non-Moonshot
judge gives a negative feasibility margin, and negative margins on most other
dimensions. The DeepSeek judge is the sharpest case: it sits in the
generator's own family, so contamination should if anything favour the
generated arm, and it nonetheless places generated below published on all six
dimensions. We pre-registered the opposite prediction, and it failed.

Rank agreement separates the panel from every outsider. Each panel member
correlates with the mean of the other two at Spearman 0.43-0.64; all four
outside judges fall between 0.01 and 0.26.

The margin is unstable under judge configuration alone. One xAI base model,
with reasoning enabled and disabled and nothing else changed, gives
feasibility margins of -0.26 and -1.34: a 1.08-point difference, 3.6 times
the delta = 0.30 used for the non-inferiority tests.

We do not claim these judges are better calibrated, and one judge per family
cannot establish which panel is correct. The DeepSeek run is not a
self-preference test: `deepseek-chat` is an alias that now resolves to a later
model than the one that produced the items, and the generator's model string
is not recorded in the release at all. The near-zero rank agreement of
`grok-4.6` is specific to that model. What the checks establish is narrower:
the direction of the non-feasibility results in Section 5 does not survive a
change of judging family, and the panel's reported reliability is
substantially provider-specific.

| Judge | Family | Feasibility Δ | Mean rank ρ | Live |
|---|---|---|---|---|
| `moonshot-v1-32k` | Moonshot | +0.16 | 0.426 | no (3 cells) |
| `kimi-k2.6` | Moonshot | −0.22 | 0.644 | yes |
| `kimi-k2.5` | Moonshot | −0.36 | 0.599 | yes |
| `grok-4.20-…-reasoning` | xAI | −0.26 | 0.261 | yes |
| `deepseek-chat` † | DeepSeek | −0.74 | 0.174 | yes |
| `grok-4.20-…-non-reasoning` | xAI | −1.34 | 0.184 | yes |
| `grok-4.6` | xAI | −1.40 | 0.008 | yes |

Δ is the generated-minus-published feasibility margin on the 1-5 scale,
item-level, n = 50 per arm. ρ is the mean Spearman correlation across the six
dimensions against the released panel mean, computed leave-one-out for panel
members. † Deliberate precondition violation, reported as a negative control;
never pooled into any panel and never used to re-weight a reported number.
