#!/usr/bin/env python3
"""Executable reproduction of CrossVal-100 Tables 3-4 from released ratings.

Recomputes, from ratings.json + blinded_key.json:
  Table 3: unit-scale aggregates (Nov-A, Feas-A, NFT) per arm, u=(s-1)/4,
           NFT = mean over items of harmonic(nov_u, feas_u) (0 if both 0).
  Table 4: per-dimension one-sided Welch non-inferiority at delta (default 0.3):
           gen/pub means (1-5), diff, two-sided 95% Welch CI (descriptive),
           pooled-SD Cohen's d, Welch-Satterthwaite df (per row), one-sided p.

--expect-v12 (alias --expect-v9, --expect-v3-data) asserts the recomputed
values against the constants printed in CrossVal-100 manuscript v12
Tables 3-4, which are computed from the data-v3 ratings (2 decimal places; p<.0001 rows checked as
p < 1e-4; feasibility p checked to 3 dp). Exit code 0 iff all match -- this is
the machine check that the released ratings are the ones behind the paper.

NOTE: the paper's CIs are TWO-SIDED 95% Welch intervals. tost.py's
NonInferiorityResult.ci_low/ci_high is a (1-2*alpha)=90% interval; this script
implements the paper's specification directly.

Items lacking a rating from any panel judge are dropped and reported
(the v3 run is 300/300, so nothing drops there).
"""
import argparse, json, math, sys
from scipy import stats

DIMS = ("novelty","feasibility","clarity","significance","excitement","overall")

EXPECT_V9 = {  # constants as printed in the paper (v3 ratings)
  "table3": {"gen": {"nov": 0.633, "feas": 0.688, "nft": 0.651},
             "pub": {"nov": 0.543, "feas": 0.723, "nft": 0.611}},
  "table4": {
    "novelty":      dict(gen=3.53, pub=3.17, diff=+0.36, lo=+0.24, hi=+0.48, d=+1.18, p_lt=1e-4),
    "feasibility":  dict(gen=3.75, pub=3.89, diff=-0.14, lo=-0.34, hi=+0.06, d=-0.28, p=0.056),
    "clarity":      dict(gen=4.69, pub=3.53, diff=+1.17, lo=+0.99, hi=+1.34, d=+2.61, p_lt=1e-4),
    "significance": dict(gen=3.70, pub=3.26, diff=+0.44, lo=+0.30, hi=+0.58, d=+1.25, p_lt=1e-4),
    "excitement":   dict(gen=3.71, pub=3.14, diff=+0.57, lo=+0.43, hi=+0.71, d=+1.59, p_lt=1e-4),
    "overall":      dict(gen=3.79, pub=3.22, diff=+0.57, lo=+0.44, hi=+0.71, d=+1.71, p_lt=1e-4),
  },
}

def load(ratings_path, key_path):
    blob = json.load(open(ratings_path))
    ratings = blob.get("per_item", blob)
    key = json.load(open(key_path))
    judges = sorted({j for per in ratings.values() for j in per})
    items = {}
    dropped = []
    for bid, per in ratings.items():
        if any(j not in per for j in judges):
            dropped.append(bid); continue
        arm = "gen" if key[bid].startswith("gen") else "pub"
        items[bid] = (arm, {d: sum(per[j][d] for j in judges)/len(judges) for d in DIMS})
    return judges, items, dropped

def table3(items):
    out = {}
    for arm in ("gen","pub"):
        nov = [ (s["novelty"]-1)/4 for a,s in items.values() if a==arm ]
        fea = [ (s["feasibility"]-1)/4 for a,s in items.values() if a==arm ]
        nft = [ 0.0 if (n+f)==0 else 2*n*f/(n+f) for n,f in zip(nov,fea) ]
        out[arm] = {"nov": sum(nov)/len(nov), "feas": sum(fea)/len(fea), "nft": sum(nft)/len(nft)}
    return out

def table4(items, delta, alpha):
    rows = {}
    for dim in DIMS:
        g = [s[dim] for a,s in items.values() if a=="gen"]
        p = [s[dim] for a,s in items.values() if a=="pub"]
        n1,n2 = len(g),len(p); m1,m2 = sum(g)/n1, sum(p)/n2
        v1 = sum((x-m1)**2 for x in g)/(n1-1); v2 = sum((x-m2)**2 for x in p)/(n2-1)
        se = math.sqrt(v1/n1+v2/n2)
        df = (v1/n1+v2/n2)**2/((v1/n1)**2/(n1-1)+(v2/n2)**2/(n2-1))
        diff = m1-m2
        tcrit = stats.t.ppf(0.975, df)
        sp = math.sqrt(((n1-1)*v1+(n2-1)*v2)/(n1+n2-2))
        pval = float(stats.t.sf((diff+delta)/se, df))
        rows[dim] = dict(gen=m1, pub=m2, diff=diff, lo=diff-tcrit*se, hi=diff+tcrit*se,
                         d=diff/sp, df=df, p=pval)
    return rows

def approx(a, b, tol): return abs(a-b) <= tol

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ratings", required=True); ap.add_argument("--key", required=True)
    ap.add_argument("--delta", type=float, default=0.3); ap.add_argument("--alpha", type=float, default=0.05)
    # --expect-v9 is the historical flag name; it asserts the DATA-v3
    # constants, which now appear in MANUSCRIPT v12. --expect-v12 is the
    # same check under the current name. Both are kept so existing
    # instructions keep working.
    ap.add_argument("--expect-v9", action="store_true")
    ap.add_argument("--expect-v12", "--expect-v3-data", action="store_true",
                    dest="expect_v12")
    a = ap.parse_args()
    judges, items, dropped = load(a.ratings, a.key)
    print(f"judges: {judges}\ncomplete items: {len(items)}  dropped(incomplete): {dropped or 'none'}")
    t3 = table3(items)
    print("\nTable 3 (unit scale):")
    for arm in ("gen","pub"):
        print(f"  {arm}: Nov-A {t3[arm]['nov']:.3f}  Feas-A {t3[arm]['feas']:.3f}  NFT {t3[arm]['nft']:.3f}")
    t4 = table4(items, a.delta, a.alpha)
    print(f"\nTable 4 (1-5 scale, delta={a.delta}):")
    print(f"{'dim':<13}{'gen':>6}{'pub':>6}{'diff':>7}   {'95% CI':<16}{'d':>7}{'df':>7}{'p1s':>9}")
    for dim in DIMS:
        r = t4[dim]
        print(f"{dim:<13}{r['gen']:>6.2f}{r['pub']:>6.2f}{r['diff']:>+7.2f}   "
              f"[{r['lo']:+.2f},{r['hi']:+.2f}] {r['d']:>+7.2f}{r['df']:>7.1f}{r['p']:>9.4f}")
    if a.expect_v9 or a.expect_v12:
        fails = []
        for arm in ("gen","pub"):
            for k in ("nov","feas","nft"):
                if not approx(t3[arm][k], EXPECT_V9["table3"][arm][k], 0.0005+1e-9):
                    fails.append(f"table3 {arm}.{k}: got {t3[arm][k]:.3f} expected {EXPECT_V9['table3'][arm][k]:.3f}")
        for dim, e in EXPECT_V9["table4"].items():
            r = t4[dim]
            for k, tol in (("gen",.005),("pub",.005),("diff",.005),("lo",.005),("hi",.005),("d",.005)):
                if not approx(r[k], e[k], tol+1e-9):
                    fails.append(f"table4 {dim}.{k}: got {r[k]:+.3f} expected {e[k]:+.3f}")
            if "p_lt" in e and not r["p"] < e["p_lt"]:
                fails.append(f"table4 {dim}.p: got {r['p']:.5f}, expected < {e['p_lt']}")
            if "p" in e and not approx(r["p"], e["p"], 0.0005+1e-9):
                fails.append(f"table4 {dim}.p: got {r['p']:.4f} expected {e['p']:.3f}")
        if fails:
            print("\nEXPECTATION FAILURES (ratings do NOT reproduce the paper's tables):")
            for f in fails: print("  -", f)
            sys.exit(1)
        print("\nAll Table 3-4 constants reproduced. PASS.")

if __name__ == "__main__":
    main()
