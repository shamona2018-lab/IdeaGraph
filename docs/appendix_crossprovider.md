# Appendix: cross-provider judge check

*Draft for pasting into the paper. No `.tex` file was created or modified —
none exists in this repository. Body text below is 385 words; the table is
additional.*

---

## Cross-provider judge check

The panel of Section 5 comprises three Moonshot models, so panel agreement
cannot be separated from shared-provider idiosyncrasy. We pre-registered and
ran one additional judge from a disjoint provider, xAI `grok-4.6`, at
temperature 0, over the same 100 blinded items, the same frozen rubric, and
the same blinding key (seed 42). Disjointness from the generator and from
the existing panel was verified before any rating. All 100 items returned
parseable ratings; no call failed and no default was substituted. The
released 300 ratings, the benchmark and the blinding key are byte-identical
after the run. This check is reported *alongside* the pre-registered panel
and does not re-weight it.

The cross-provider judge is live everywhere. All twelve judge x dimension x
arm cells take at least two distinct values, at minimum variance 0.180 —
well above the 0.04 near-degeneracy floor that `moonshot-v1-32k` violates on
three cells. Liveness is therefore a property of the judge, not of the
rubric.

The feasibility result reproduces in sign and amplifies in magnitude:
`grok-4.6` places the generated arm 1.40 points below the published arm,
against -0.14 for the released panel. The pre-registered severity ordering
holds, the degenerate judge remaining least severe.

The other five results do not reproduce. Under `grok-4.6` the generated arm
scores *below* the published arm on every dimension, including the five on
which the panel reports positive margins. We pre-registered that
reproduction required a positive margin on at least four of those five; the
observed count is zero. Mean ICC(2,1) over four judges is 0.106
[0.081, 0.129] against 0.232 [0.199, 0.265] for the released panel, and the
two live Moonshot judges agree with one another (pooled quadratic-weighted
kappa 0.74) far more than either agrees with `grok-4.6` (0.23 and 0.21).

We do not claim the cross-provider judge is better calibrated; it is
markedly more severe overall (mean score 2.61 against 3.15-4.35). One
additional judge cannot establish which panel is right. What the check
establishes is narrower, and negative: the direction of the non-feasibility
results is not stable under a change of judge provider, and the panel's
reported reliability is substantially provider-specific.

| Dimension | Panel Δ (3 judges) | `grok-4.6` Δ | Grok var (gen) | Grok var (pub) |
|---|---|---|---|---|
| novelty | +0.36 | **-0.48** | 0.262 | 0.242 |
| feasibility | -0.14 | **-1.40** | 0.448 | 0.376 |
| clarity | +1.17 | **-0.30** | 0.682 | 0.180 |
| significance | +0.44 | **-0.30** | 0.246 | 0.232 |
| excitement | +0.57 | **-0.46** | 0.410 | 0.350 |
| overall | +0.57 | **-0.58** | 0.398 | 0.236 |

Δ is the generated-minus-published margin on the 1-5 scale, item-level,
n = 50 per arm. No Grok cell is degenerate or near-degenerate.
