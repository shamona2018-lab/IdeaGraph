#!/usr/bin/env python3
"""Pairwise judge agreement for the CrossVal-100 cross-provider check.

Reports, for every judge pair, on the raw 1-5 integer scores:
  * exact-match rate
  * within-1 rate
  * quadratic-weighted Cohen's kappa
  * mean score level (severity), per judge

The pairs are split into WITHIN-PROVIDER (both judges Moonshot) and
CROSS-PROVIDER (one judge xAI). That split is the point: if within-provider
pairs agree substantially more than cross-provider pairs, the released
panel's apparent reliability is partly shared-provider idiosyncrasy rather
than convergent judgement, which is exactly the limitation the
cross-provider check exists to probe.

Descriptive only. No threshold, no pass/fail -- see
docs/prereg_crossprovider.md section 6.

Usage:
  python crossprovider_agreement.py \
      --ratings data/crossval/eval_out/ratings_merged_crossprovider.json
"""
import argparse
import itertools
import json
import statistics as st

DIMS = ("novelty", "feasibility", "clarity", "significance",
        "excitement", "overall")
SCALE = (1, 2, 3, 4, 5)


def qwk(a, b):
    """Quadratic-weighted Cohen's kappa on a fixed 1-5 scale."""
    n = len(a)
    if n == 0:
        return float("nan")
    idx = {v: i for i, v in enumerate(SCALE)}
    k = len(SCALE)
    O = [[0.0] * k for _ in range(k)]
    for x, y in zip(a, b):
        O[idx[x]][idx[y]] += 1.0
    ha = [0.0] * k
    hb = [0.0] * k
    for x in a:
        ha[idx[x]] += 1.0
    for y in b:
        hb[idx[y]] += 1.0
    W = [[((i - j) ** 2) / ((k - 1) ** 2) for j in range(k)] for i in range(k)]
    E = [[ha[i] * hb[j] / n for j in range(k)] for i in range(k)]
    num = sum(W[i][j] * O[i][j] for i in range(k) for j in range(k))
    den = sum(W[i][j] * E[i][j] for i in range(k) for j in range(k))
    if den == 0:
        # One rater is constant AND the other matches its marginal exactly;
        # kappa is undefined rather than 0.
        return float("nan")
    return 1.0 - num / den


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ratings",
                    default="data/crossval/eval_out/ratings_merged_crossprovider.json")
    ap.add_argument("--focus", default="xai/grok-4.6",
                    help="judge whose cross-provider pairs are highlighted")
    a = ap.parse_args()

    per = json.load(open(a.ratings, encoding="utf-8-sig"))["per_item"]
    judges = sorted({j for v in per.values() for j in v})
    items = sorted(b for b in per if all(j in per[b] for j in judges))

    print("Pairwise judge agreement - CrossVal-100 v3 cross-provider check")
    print("=" * 74)
    print(f"ratings: {a.ratings}")
    print(f"judges : {judges}")
    print(f"items with a complete row: {len(items)}")
    print()

    # Severity: mean score level per judge.
    print("Mean score level per judge (1-5; lower = more severe)")
    print(f"{'judge':<24}" + "".join(f"{d[:6]:>9}" for d in DIMS) + f"{'ALL':>9}")
    for j in judges:
        row = []
        allv = []
        for d in DIMS:
            vals = [per[b][j][d] for b in items]
            row.append(st.fmean(vals))
            allv += vals
        print(f"{j:<24}" + "".join(f"{v:>9.2f}" for v in row)
              + f"{st.fmean(allv):>9.2f}")
    print()

    def provider(j):
        return j.partition("/")[0]

    rows = []
    for j1, j2 in itertools.combinations(judges, 2):
        pooled_a, pooled_b = [], []
        per_dim = {}
        for d in DIMS:
            x = [per[b][j1][d] for b in items]
            y = [per[b][j2][d] for b in items]
            exact = st.fmean([1.0 if p == q else 0.0 for p, q in zip(x, y)])
            w1 = st.fmean([1.0 if abs(p - q) <= 1 else 0.0 for p, q in zip(x, y)])
            per_dim[d] = (exact, w1, qwk(x, y))
            pooled_a += x
            pooled_b += y
        pe = st.fmean([1.0 if p == q else 0.0
                       for p, q in zip(pooled_a, pooled_b)])
        pw = st.fmean([1.0 if abs(p - q) <= 1 else 0.0
                       for p, q in zip(pooled_a, pooled_b)])
        pk = qwk(pooled_a, pooled_b)
        kind = ("within-provider" if provider(j1) == provider(j2)
                else "CROSS-PROVIDER")
        rows.append((kind, j1, j2, per_dim, (pe, pw, pk)))

    for kind in ("within-provider", "CROSS-PROVIDER"):
        print(f"--- {kind} pairs " + "-" * (58 - len(kind)))
        for k, j1, j2, per_dim, pooled in rows:
            if k != kind:
                continue
            print(f"{j1}  vs  {j2}")
            print(f"  {'dimension':<14}{'exact':>9}{'within1':>9}{'QWK':>9}")
            for d in DIMS:
                e, w, kp = per_dim[d]
                kps = "   n/a" if kp != kp else f"{kp:>9.3f}"
                print(f"  {d:<14}{e:>9.2f}{w:>9.2f}{kps}")
            e, w, kp = pooled
            kps = "   n/a" if kp != kp else f"{kp:>9.3f}"
            print(f"  {'POOLED':<14}{e:>9.2f}{w:>9.2f}{kps}")
            print()

    # Headline contrast.
    win = [r[4] for r in rows if r[0] == "within-provider"]
    cro = [r[4] for r in rows if r[0] == "CROSS-PROVIDER"]
    print("=" * 74)
    print("Contrast (pooled over all six dimensions)")
    print(f"{'':<20}{'exact':>10}{'within1':>10}{'QWK':>10}")
    for label, group in (("within-provider", win), ("cross-provider", cro)):
        if not group:
            continue
        ks = [g[2] for g in group if g[2] == g[2]]
        print(f"{label:<20}{st.fmean([g[0] for g in group]):>10.2f}"
              f"{st.fmean([g[1] for g in group]):>10.2f}"
              f"{(st.fmean(ks) if ks else float('nan')):>10.3f}")
    print()
    print("Descriptive only; no pre-registered threshold attaches to these "
          "numbers (prereg section 6).")


if __name__ == "__main__":
    main()
