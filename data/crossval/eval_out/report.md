# Evaluation report

- entries: 100 (generated=50, published=50)
- judges: ['kimi/moonshot-v1-32k', 'kimi/kimi-k2.5', 'kimi/kimi-k2.6']
- non-inferiority margin delta=0.3, alpha=0.05

## Aggregate scores (unit scale 0-1)

| group | Nov-A | Feas-A | NFT |
|---|---|---|---|
| generated | 0.633 | 0.688 | 0.651 |
| published | 0.543 | 0.723 | 0.611 |

## Non-inferiority (generated vs published, delta=0.3)

| dimension | gen mean | pub mean | diff | p (one-sided) | NI? |
|---|---|---|---|---|---|
| novelty | 3.53 | 3.17 | +0.36 | 0.0000 | YES |
| feasibility | 3.75 | 3.89 | -0.14 | 0.0564 | no |
| clarity | 4.69 | 3.53 | +1.17 | 0.0000 | YES |
| significance | 3.70 | 3.26 | +0.44 | 0.0000 | YES |
| excitement | 3.71 | 3.14 | +0.57 | 0.0000 | YES |
| overall | 3.79 | 3.22 | +0.57 | 0.0000 | YES |

## Div-Pair (generated pool): 0.683
