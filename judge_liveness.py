#!/usr/bin/env python3
"""Judge-side liveness check for CrossVal-100.

The paper asserts gate liveness (a scoring component must not be degenerate).
This applies the same test to the judges: for each judge x dimension x arm it
reports the number of distinct integer scores, the variance, and flags any
cell that is constant. A judge that emits one value is not measuring.

Also reports, per judge, whether two dimensions are identical across all 100
items (a judge copying one score into several fields).

Usage:
  python judge_liveness.py --ratings data/crossval/eval_out/ratings.json \
      --key data/crossval/eval_out/blinded_key.json
"""
import argparse, json, statistics as st

DIMS = ("novelty","feasibility","clarity","significance","excitement","overall")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ratings", required=True); ap.add_argument("--key", required=True)
    a = ap.parse_args()
    blob = json.load(open(a.ratings)); per = blob.get("per_item", blob)
    key = json.load(open(a.key))
    judges = sorted({j for v in per.values() for j in v})

    print(f"{'judge':<26}{'dim':<13}{'arm':<5}{'n':>4}{'distinct':>9}{'var':>8}  values")
    flags = []
    for j in judges:
        for dim in DIMS:
            for arm in ("gen","pub"):
                vals = [per[b][j][dim] for b in per
                        if j in per[b] and key[b].startswith("gen") == (arm=="gen")]
                if not vals: continue
                d = sorted(set(vals)); v = st.pvariance(vals)
                mark = "  <-- CONSTANT" if len(d) == 1 else ""
                if len(d) == 1: flags.append((j, dim, arm, d[0], len(vals)))
                print(f"{j:<26}{dim:<13}{arm:<5}{len(vals):>4}{len(d):>9}{v:>8.3f}  {d}{mark}")
        # identical-dimension check
        for i, d1 in enumerate(DIMS):
            for d2 in DIMS[i+1:]:
                a1 = [per[b][j][d1] for b in sorted(per) if j in per[b]]
                a2 = [per[b][j][d2] for b in sorted(per) if j in per[b]]
                if a1 and a1 == a2:
                    print(f"  !! {j}: '{d1}' and '{d2}' identical on all {len(a1)} items")
                    flags.append((j, f"{d1}=={d2}", "both", None, len(a1)))
    print()
    if flags:
        print(f"LIVENESS FLAGS: {len(flags)}")
        for f in flags: print("  ", f)
    else:
        print("No degenerate judge/dimension cells found.")

if __name__ == "__main__":
    main()
