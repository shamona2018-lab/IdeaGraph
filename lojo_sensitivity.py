#!/usr/bin/env python3
"""Leave-one-judge-out (LOJO) sensitivity for CrossVal-100.

Recomputes every per-dimension margin under the full panel, each two-judge
subpanel, and each single judge, from the released ratings.

Statistics follow the paper's Appendix E exactly:
  - unit of analysis: the item; each item's score = mean over the judges in
    the (sub)panel; n=50 per arm.
  - one-sided Welch non-inferiority at margin delta: H0: mu_g - mu_p <= -delta,
    t = (dbar + delta)/SE, Welch-Satterthwaite df, p = P(T_df >= t).
  - the CI printed is the TWO-SIDED 95% Welch interval (descriptive), as in
    Table 4 of the paper. NOTE: evaluation/tost.py's NonInferiorityResult
    returns a (1-2*alpha)=90% interval instead; do not mix the two.
  - d = pooled-SD Cohen's d.

Usage:
  python lojo_sensitivity.py --ratings eval_out/ratings.json \
      --key eval_out/blinded_key.json [--delta 0.3] [--alpha 0.05]
Items missing a rating from any judge in the (sub)panel are dropped from that
(sub)panel's analysis and reported.
"""
import argparse, itertools, json, math, sys
from scipy import stats

DIMS = ("novelty","feasibility","clarity","significance","excitement","overall")

def welch_row(g, p, delta, alpha):
    n1, n2 = len(g), len(p)
    m1, m2 = sum(g)/n1, sum(p)/n2
    v1 = sum((x-m1)**2 for x in g)/(n1-1)
    v2 = sum((x-m2)**2 for x in p)/(n2-1)
    se = math.sqrt(v1/n1 + v2/n2)
    df = (v1/n1+v2/n2)**2 / ((v1/n1)**2/(n1-1) + (v2/n2)**2/(n2-1))
    diff = m1-m2
    tcrit = stats.t.ppf(0.975, df)             # two-sided 95% (descriptive)
    sp = math.sqrt(((n1-1)*v1+(n2-1)*v2)/(n1+n2-2))
    t = (diff+delta)/se
    p1 = float(stats.t.sf(t, df))
    return dict(gen=m1, pub=m2, diff=diff, lo=diff-tcrit*se, hi=diff+tcrit*se,
                d=diff/sp, df=df, p=p1, ni=p1 < alpha, n1=n1, n2=n2)

def analyze(ratings, key, panel, delta, alpha):
    out = {}
    for dim in DIMS:
        g, p, dropped = [], [], 0
        for bid, per in ratings.items():
            vals = [per[j][dim] for j in panel if j in per]
            if len(vals) != len(panel):
                dropped += 1; continue
            (g if key[bid].startswith("gen") else p).append(sum(vals)/len(vals))
        out[dim] = welch_row(g, p, delta, alpha); out[dim]["dropped"] = dropped
    return out

def show(tag, rows):
    print(f"\n== {tag} ==")
    print(f"{'dim':<13}{'gen':>6}{'pub':>6}{'diff':>7}   {'95% CI':<16}{'d':>7}{'df':>7}{'p1s':>8}  NI@delta  n(g/p) drop")
    for dim in DIMS:
        r = rows[dim]
        print(f"{dim:<13}{r['gen']:>6.2f}{r['pub']:>6.2f}{r['diff']:>+7.2f}   "
              f"[{r['lo']:+.2f},{r['hi']:+.2f}] {r['d']:>+7.2f}{r['df']:>7.1f}{r['p']:>8.4f}"
              f"  {'YES' if r['ni'] else 'no ':<7}{r['n1']}/{r['n2']}  {r['dropped']}")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ratings", required=True)
    ap.add_argument("--key", required=True)
    ap.add_argument("--delta", type=float, default=0.3)
    ap.add_argument("--alpha", type=float, default=0.05)
    a = ap.parse_args()
    blob = json.load(open(a.ratings))
    ratings = blob.get("per_item", blob)
    key = json.load(open(a.key))
    judges = sorted({j for per in ratings.values() for j in per})
    print(f"judges: {judges}\nitems: {len(ratings)}  delta={a.delta}  alpha={a.alpha}")
    show("FULL PANEL " + str(judges), analyze(ratings, key, judges, a.delta, a.alpha))
    for drop in judges:
        sub = [j for j in judges if j != drop]
        show(f"LOJO: drop {drop}", analyze(ratings, key, sub, a.delta, a.alpha))
    for solo in judges:
        show(f"SINGLE: {solo}", analyze(ratings, key, [solo], a.delta, a.alpha))

if __name__ == "__main__":
    main()
