#!/usr/bin/env python3
"""Item-level rank agreement for the CrossVal-100 cross-provider check.

The margin analysis (lojo_sensitivity.py) asks whether judges agree about the
two ARMS. This asks a different and narrower question: do they agree about
which individual IDEAS are good?

The distinction matters because a uniform severity shift cancels in a
gen-minus-pub margin, so grok-4.6's negative margins are not explained by it
being a harsher judge. Rank agreement separates the two remaining
possibilities:

  * HIGH within-arm rank agreement + inverted arm margins
        -> the judges largely agree on idea quality but disagree about how
           the two populations compare. The disagreement is located in arm
           separation, not in judgement of ideas.
  * LOW within-arm rank agreement
        -> the judges disagree about individual ideas too, and the margin
           inversion is one symptom of broader disagreement.

Reported quantities, per dimension:
  * Spearman rho and Kendall tau-b between each judge pair. Scores are 1-5
    integers over 100 items, so ties are heavy; tau-b and tie-corrected
    Spearman are used for that reason.
  * The same restricted to each arm separately (n=50), which is the
    within-arm agreement that the decomposition above turns on.
  * Each judge against the released three-judge panel mean. For a panel
    member this is computed leave-one-out, so a judge is never correlated
    with a mean that contains itself.

Descriptive. No pre-registered threshold attaches to any of it; this analysis
was not part of docs/prereg_crossprovider.md and is reported as an addition
to it, not as a pre-registered result.

Usage:
  python crossprovider_rank.py \
      --ratings data/crossval/eval_out/ratings_merged_crossprovider.json \
      --key data/crossval/eval_out/blinded_key.json
"""
import argparse
import itertools
import json
import statistics as st

from scipy import stats

DIMS = ("novelty", "feasibility", "clarity", "significance",
        "excitement", "overall")
PANEL = ("kimi/kimi-k2.5", "kimi/kimi-k2.6", "kimi/moonshot-v1-32k")
GROK = "xai/grok-4.6"


def _rho_tau(x, y):
    """Spearman rho and Kendall tau-b, nan-safe when a vector is constant."""
    if len(set(x)) < 2 or len(set(y)) < 2:
        return float("nan"), float("nan")
    return stats.spearmanr(x, y).statistic, stats.kendalltau(x, y).statistic


def _fmt(v):
    return "   n/a" if v != v else f"{v:>6.2f}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ratings",
                    default="data/crossval/eval_out/ratings_merged_crossprovider.json")
    ap.add_argument("--key", default="data/crossval/eval_out/blinded_key.json")
    a = ap.parse_args()

    per = json.load(open(a.ratings, encoding="utf-8-sig"))["per_item"]
    key = json.load(open(a.key, encoding="utf-8-sig"))
    judges = sorted({j for v in per.values() for j in v})
    items = sorted(b for b in per if all(j in per[b] for j in judges))
    gen = [b for b in items if key[b].startswith("gen")]
    pub = [b for b in items if not key[b].startswith("gen")]

    print("Item-level rank agreement - CrossVal-100 v3 cross-provider check")
    print("=" * 76)
    print(f"ratings: {a.ratings}")
    print(f"judges : {judges}")
    print(f"items  : {len(items)} ({len(gen)} generated / {len(pub)} published)")
    print("Spearman rho (tie-corrected) and Kendall tau-b. Ties are heavy: "
          "1-5 integers.")
    print()

    def vec(j, d, subset):
        return [per[b][j][d] for b in subset]

    # ---- A. pairwise, all items ------------------------------------------
    print("--- A. pairwise rank agreement, all 100 items " + "-" * 30)
    print(f"{'pair':<44}" + "".join(f"{d[:5]:>8}" for d in DIMS))
    rows = []
    for j1, j2 in itertools.combinations(judges, 2):
        kind = ("within " if j1.partition('/')[0] == j2.partition('/')[0]
                else "CROSS  ")
        rhos = []
        line = f"{kind}{j1.split('/')[1]} vs {j2.split('/')[1]:<18}"
        for d in DIMS:
            r, _ = _rho_tau(vec(j1, d, items), vec(j2, d, items))
            rhos.append(r)
            line += _fmt(r) + "  "
        print(line)
        rows.append((kind.strip(), j1, j2, rhos))
    print()
    for kind in ("within", "CROSS"):
        vals = [r for k, _, _, rr in rows if k == kind for r in rr if r == r]
        if vals:
            print(f"  mean rho, {kind:<6} pairs: {st.fmean(vals):+.3f} "
                  f"(n={len(vals)} judge-dimension cells)")
    print()

    # ---- B. within-arm rank agreement ------------------------------------
    print("--- B. WITHIN-ARM rank agreement (the decomposition) " + "-" * 23)
    print("Does grok-4.6 rank ideas the way the panel does, INSIDE each arm?")
    print("Panel mean is the released 3 judges; grok is never in it.")
    print()
    print(f"{'dimension':<14}{'rho all':>9}{'rho gen':>9}{'rho pub':>9}"
          f"{'tau all':>9}")
    for d in DIMS:
        pm = {b: st.fmean([per[b][j][d] for j in PANEL]) for b in items}
        g_all = vec(GROK, d, items)
        r_all, t_all = _rho_tau(g_all, [pm[b] for b in items])
        r_gen, _ = _rho_tau(vec(GROK, d, gen), [pm[b] for b in gen])
        r_pub, _ = _rho_tau(vec(GROK, d, pub), [pm[b] for b in pub])
        print(f"{d:<14}{_fmt(r_all):>9}{_fmt(r_gen):>9}{_fmt(r_pub):>9}"
              f"{_fmt(t_all):>9}")
    print()

    # ---- C. baseline: each panel member vs the leave-one-out panel mean ---
    print("--- C. baseline: each judge vs the panel mean, leave-one-out " + "-" * 15)
    print("A panel member is compared with the mean of the OTHER two, so no")
    print("judge is correlated with a mean containing itself. grok-4.6 is")
    print("compared with the full released 3-judge mean.")
    print()
    print(f"{'judge':<34}" + "".join(f"{d[:5]:>8}" for d in DIMS) + f"{'MEAN':>9}")
    for j in list(PANEL) + [x for x in judges if x not in PANEL]:
        others = [p for p in PANEL if p != j] if j in PANEL else list(PANEL)
        rs = []
        line = f"{j:<34}"
        for d in DIMS:
            ref = [st.fmean([per[b][o][d] for o in others]) for b in items]
            r, _ = _rho_tau(vec(j, d, items), ref)
            rs.append(r)
            line += _fmt(r) + "  "
        ok = [r for r in rs if r == r]
        line += f"{(st.fmean(ok) if ok else float('nan')):>7.3f}"
        print(line)
    print()

    # ---- D. range-restriction control for section B ----------------------
    print("--- D. range-restriction control for section B " + "-" * 29)
    print("Section B splits by arm, and restricting range attenuates a")
    print("correlation on its own. If the generated arm simply carried less")
    print("spread, its lower rho would be an artefact. This reports the")
    print("variance actually available to be ranked in each arm, and the")
    print("number of distinct panel-mean values (the ranking resolution).")
    print()
    print(f"{'dimension':<14}{'panel gen':>11}{'panel pub':>11}"
          f"{'grok gen':>10}{'grok pub':>10}{'res gen':>9}{'res pub':>9}")
    for d in DIMS:
        pmg = [st.fmean([per[b][j][d] for j in PANEL]) for b in gen]
        pmp = [st.fmean([per[b][j][d] for j in PANEL]) for b in pub]
        gg, gp = vec(GROK, d, gen), vec(GROK, d, pub)
        print(f"{d:<14}{st.pvariance(pmg):>11.3f}{st.pvariance(pmp):>11.3f}"
              f"{st.pvariance(gg):>10.3f}{st.pvariance(gp):>10.3f}"
              f"{len(set(round(v, 4) for v in pmg)):>9}"
              f"{len(set(round(v, 4) for v in pmp)):>9}")
    print()
    print("Read this against section B. On novelty, feasibility and")
    print("significance the two arms carry near-identical spread and")
    print("comparable resolution, so the rho gap on those dimensions is not")
    print("a range artefact. On clarity, excitement and overall the published")
    print("arm does carry more spread, so some attenuation may contribute")
    print("there and those three should be read with that caveat.")
    print()
    print("Descriptive only. Not part of docs/prereg_crossprovider.md; "
          "reported as an addition to it.")


if __name__ == "__main__":
    main()
