# Appendix: judge-panel robustness checks (E0-E5)

*Draft for pasting into the paper. No `.tex` file was created or modified —
none exists in this repository. Body text below is 391 words; the table and
its note are additional.*

*Supersedes all earlier drafts, including the withdrawn "provider family"
version. Pre-registrations: `docs/prereg_crossprovider.md`,
`docs/prereg_crossprovider_followup.md`, `docs/prereg_moonshot_e3.md`,
`docs/prereg_moonshot_e4.md`, `docs/prereg_generation_e5.md`.*

---

## Judge-panel robustness checks

The panel of Section 5 is three Moonshot models, so its agreement cannot be
distinguished from shared-provider idiosyncrasy. We pre-registered and ran
seven further judges over the same 100 blinded items, the same frozen rubric
and the same blinding key: five xAI models, one DeepSeek model, and one
Moonshot model outside the panel. All returned 100/100 parseable ratings with
no substituted defaults, and all are live on every judge x dimension x arm
cell under the 0.04 variance floor that `moonshot-v1-32k` fails on three. The
released ratings, benchmark and blinding key are byte-identical after every
run, and no added judge re-weights the pre-registered panel.

Every judge outside the panel places the generated arm below the published
arm on feasibility, and on most other dimensions. This is not a provider
effect: a Moonshot model outside the panel (`kimi-k3`) behaves like the
non-Moonshot judges, negative on all six dimensions with rank correlation
0.077 against the panel mean, against 0.43-0.64 for panel members.

What predicts the sign is **model generation**. Across four xAI generations,
holding provider and panel membership constant, the feasibility margin falls
monotonically from -0.26 to -1.40 (Spearman -1.00), and rank agreement with
the panel falls monotonically alongside it, from 0.26 to 0.01. The pre-
registered blind test — that the later of two unmeasured generations would be
the more severe — held.

The panel's positive margins therefore appear to reflect the age of the
models available when it was assembled, not its composition. The implication
is that an LLM-judged comparison of this kind has a shelf life: re-run with
later judges, the direction of five of six results reverses.

Two limits are worth stating. The generation gradient is measured inside one
provider; that Moonshot behaves likewise is an inference, not a measurement,
because no older non-panel Moonshot model remains reachable. And vendor
generation numbers are marketing labels, not a measured capability scale.

Separately, and bearing on reproducibility: only one of the three released
panel judges (`kimi-k2.6`) is still callable on our account. The released
ratings cannot now be regenerated. The provider's error does not distinguish
retirement from account entitlement, and we do not claim to know which.

| Judge | Family | In panel | Feasibility Δ | Rank ρ |
|---|---|---|---|---|
| `moonshot-v1-32k` | Moonshot | yes | +0.16 | 0.426 |
| `kimi-k2.6` | Moonshot | yes | −0.22 | 0.644 |
| `kimi-k2.5` | Moonshot | yes | −0.36 | 0.599 |
| `grok-4.20-…-reasoning` | xAI | no | −0.26 | 0.261 |
| `deepseek-chat` † | DeepSeek | no | −0.74 | 0.174 |
| `grok-4.3` | xAI | no | −1.02 | 0.092 |
| `grok-4.5` | xAI | no | −1.18 | 0.068 |
| `kimi-k3` | Moonshot | no | −1.26 | 0.077 |
| `grok-4.20-…-non-reasoning` | xAI | no | −1.34 | 0.184 |
| `grok-4.6` | xAI | no | −1.40 | 0.008 |

Δ is the generated-minus-published feasibility margin on the 1-5 scale,
item-level, n = 50 per arm. ρ is the mean Spearman correlation across the six
dimensions against the released panel mean, leave-one-out for panel members.
† Deliberate violation of the generator-exclusion precondition, reported as a
negative control; never pooled into any panel. Toggling reasoning on one base
model (`grok-4.20`) moves Δ by 1.08, 3.6x the δ = 0.30 used for the
non-inferiority tests.
