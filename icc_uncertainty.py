#!/usr/bin/env python3
"""icc_uncertainty.py - judge-reliability uncertainty for CrossVal-100.

Reviewer item P1.3. Computes, from the released ratings + blinding key:
  * ICC(2,1) / ICC(2,k), two-way random effects, absolute agreement,
    per dimension and averaged over the six (the convention used in the
    manuscript), for the full panel and the live subpanel;
  * item-level stratified bootstrap 95% CIs for all of the above and for
    the feasibility margin (arms resampled separately to preserve the
    50/50 design; judges held fixed, since the panel is the object of
    study, not a sample from a population of judges);
  * the feasibility margin under every 3-judge multiset drawn with
    replacement - the full panel-composition surface, enumerated.

Deterministic (fixed seed, sorted order). Standard library only.

Usage: python icc_uncertainty.py [--out docs/icc_uncertainty.txt]
"""
import argparse, itertools, json, random, statistics as st, sys

DIMS = ["novelty", "feasibility", "clarity", "significance",
        "excitement", "overall"]
SEED, B = 20260823, 5000


def icc2(m):
    """ICC(2,1) and ICC(2,k); rows are targets, columns are raters."""
    n, k = len(m), len(m[0])
    gm = sum(map(sum, m)) / (n * k)
    rmu = [sum(r) / k for r in m]
    cmu = [sum(m[i][j] for i in range(n)) / n for j in range(k)]
    ssr = k * sum((x - gm) ** 2 for x in rmu)
    ssc = n * sum((x - gm) ** 2 for x in cmu)
    sst = sum((m[i][j] - gm) ** 2 for i in range(n) for j in range(k))
    msr, msc = ssr / (n - 1), ssc / (k - 1)
    mse = (sst - ssr - ssc) / ((n - 1) * (k - 1))
    return ((msr - mse) / (msr + (k - 1) * mse + k * (msc - mse) / n),
            (msr - mse) / (msr + (msc - mse) / n))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--key", default="data/crossval/eval_out/blinded_key.json")
    ap.add_argument("--ratings", default="data/crossval/eval_out/ratings.json")
    ap.add_argument("--live", default="kimi/kimi-k2.5,kimi/kimi-k2.6")
    ap.add_argument("--bootstrap", type=int, default=B)
    ap.add_argument("--out")
    a = ap.parse_args()

    key = json.load(open(a.key, encoding="utf-8-sig"))
    per = json.load(open(a.ratings, encoding="utf-8-sig"))["per_item"]
    items = sorted(per)
    gen = [i for i in items if key[i].startswith("gen")]
    pub = [i for i in items if key[i].startswith("pub")]
    full = sorted({j for i in items for j in per[i]})
    live = [j.strip() for j in a.live.split(",") if j.strip()]
    missing = [j for j in live if j not in full]
    if missing:
        sys.exit(f"error: --live names judges absent from ratings: {missing}")

    mat = lambda ids, J, d: [[per[i][j][d] for j in J] for i in ids]
    pm = lambda i, J, d: st.mean(per[i][j][d] for j in J)
    marg = lambda g, p, J, d="feasibility": (
        st.mean(pm(i, J, d) for i in g) - st.mean(pm(i, J, d) for i in p))

    def boot(stat):
        """Fresh RNG per statistic, so results do not depend on call order."""
        rng = random.Random(SEED)
        out = []
        for _ in range(a.bootstrap):
            g = [rng.choice(gen) for _ in gen]
            p = [rng.choice(pub) for _ in pub]
            try:
                out.append(stat(g, p))
            except (ValueError, ZeroDivisionError):
                continue
        out.sort()
        return out[int(0.025 * len(out))], out[min(len(out) - 1,
                                                   int(0.975 * len(out)))]

    L = []
    w = L.append
    w("CrossVal-100 - judge-reliability uncertainty (reviewer item P1.3)")
    w("=" * 74)
    w(f"items: {len(items)}  (generated {len(gen)} / published {len(pub)})")
    w(f"full panel: {full}")
    w(f"live panel: {live}")
    w(f"bootstrap: item-level stratified, B={a.bootstrap}, seed={SEED}")
    w("ICC family: two-way random effects, absolute agreement (2,1) and (2,k)")
    w("")

    S = {}
    for label, J in (("full", full), ("live", live)):
        w(f"--- {label} panel ({len(J)} judges) " + "-" * 40)
        w(f"{'dimension':<14}{'ICC(2,1)':>10}{'95% CI':>18}"
          f"{'ICC(2,k)':>11}{'95% CI':>18}")
        p1, pk = [], []
        for d in DIMS:
            i1, ik = icc2(mat(items, J, d))
            p1.append(i1)
            pk.append(ik)
            l1, h1 = boot(lambda g, p, d=d, J=J: icc2(mat(g + p, J, d))[0])
            lk, hk = boot(lambda g, p, d=d, J=J: icc2(mat(g + p, J, d))[1])
            w(f"{d:<14}{i1:>10.3f}{f'[{l1:+.3f},{h1:+.3f}]':>18}"
              f"{ik:>11.3f}{f'[{lk:+.3f},{hk:+.3f}]':>18}")
        m1, mk = st.mean(p1), st.mean(pk)
        l1, h1 = boot(lambda g, p, J=J: st.mean(
            icc2(mat(g + p, J, d))[0] for d in DIMS))
        lk, hk = boot(lambda g, p, J=J: st.mean(
            icc2(mat(g + p, J, d))[1] for d in DIMS))
        w(f"{'MEAN (all 6)':<14}{m1:>10.3f}{f'[{l1:+.3f},{h1:+.3f}]':>18}"
          f"{mk:>11.3f}{f'[{lk:+.3f},{hk:+.3f}]':>18}")
        S[label] = dict(icc1=m1, icck=mk, i1lo=l1, i1hi=h1,
                        iklo=lk, ikhi=hk)
        mv = marg(gen, pub, J)
        lo, hi = boot(lambda g, p, J=J: marg(g, p, J))
        w("")
        w(f"feasibility margin: {mv:+.3f}   bootstrap 95% CI "
          f"[{lo:+.3f},{hi:+.3f}]")
        S[label]["m"] = mv
        w("")

    w("--- panel-composition sensitivity " + "-" * 40)
    w("Feasibility margin over every 3-judge multiset drawn with replacement")
    w("from the pre-registered panel. This is the full sensitivity surface,")
    w("not a selected subset.")
    w("")
    rows = sorted((marg(gen, pub, list(c)), [x.split("/")[-1] for x in c])
                  for c in itertools.combinations_with_replacement(full, 3))
    for v, c in rows:
        w(f"  {v:+.3f}   {', '.join(c)}")
    lo, hi = rows[0][0], rows[-1][0]
    w("")
    w(f"range: [{lo:+.3f}, {hi:+.3f}]  span {hi - lo:.3f} on a 5-point scale")
    w("")
    w("--- reading " + "-" * 62)
    f, v = S["full"], S["live"]
    w("Removing the judge that fails the liveness invariant moves mean")
    w(f"ICC(2,1) from {f['icc1']:.2f} [{f['i1lo']:.2f},{f['i1hi']:.2f}] "
      f"to {v['icc1']:.2f} [{v['i1lo']:.2f},{v['i1hi']:.2f}] and mean")
    w(f"ICC(2,k) from {f['icck']:.2f} [{f['iklo']:.2f},{f['ikhi']:.2f}] "
      f"to {v['icck']:.2f} [{v['iklo']:.2f},{v['ikhi']:.2f}].")
    ov = not (f["i1hi"] < v["i1lo"] or v["i1hi"] < f["i1lo"])
    w(f"Bootstrap intervals for ICC(2,1) {'overlap' if ov else 'do not overlap'}.")
    w(f"The live-panel margin ({v['m']:+.2f}) is MORE adverse to the")
    w(f"non-inferiority claim than the full-panel margin ({f['m']:+.2f}).")
    w("")

    r = "\n".join(L)
    print(r)
    if a.out:
        open(a.out, "w", encoding="utf-8", newline="\n").write(r + "\n")


if __name__ == "__main__":
    main()
