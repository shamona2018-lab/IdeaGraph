#!/usr/bin/env python3
"""
check_released_outputs.py - does the released report match the released data?

CrossVal-100 asserts invariants about its instrument. This asserts one about
its release: every number in a shipped output file must be recomputable from
the shipped inputs. A stale output file is the release-level form of the same
failure the paper studies - a component that reports numbers while measuring
nothing current.

Recomputes, using the standard library only, every cell of
`eval_out/report.md` from `eval_out/ratings.json` + `eval_out/blinded_key.json`
+ the benchmark JSONL, replicating the released harness exactly:

  unit score   (s - 1) / 4                        [judges.unit_scores]
  Nov-A/Feas-A mean over items of the unit score  [run_eval.cmd_analyze]
  NFT          mean of harmonic(nov, feas)        [metrics.nft, metrics.nft_idea]
  NI table     item-level Welch on judge-averaged scores  [tost.noninferiority_test]

and fails loudly on any divergence.

Also checks: ratings completeness against the declared panel, blinding-key
coverage, and text-encoding of shipped docs (UTF-16 output files break
`open(..., encoding='utf-8')` for anyone reproducing on Linux).

Usage:
  python check_released_outputs.py                      # default repo layout
  python check_released_outputs.py --report data/crossval/eval_out/report.md

Exit codes: 0 all consistent, 1 divergence found, 2 input error.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import statistics as st
import sys
from typing import Dict, List, Sequence, Tuple

DIMENSIONS = ["novelty", "feasibility", "clarity",
              "significance", "excitement", "overall"]


# ---------------------------------------------------------------- Student t
def _betacf(a: float, b: float, x: float) -> float:
    """Continued fraction for the incomplete beta function (Lentz)."""
    tiny = 1e-300
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 - qab * x / qap
    if abs(d) < tiny:
        d = tiny
    d = 1.0 / d
    h = d
    for m in range(1, 300):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < tiny:
            d = tiny
        c = 1.0 + aa / c
        if abs(c) < tiny:
            c = tiny
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < tiny:
            d = tiny
        c = 1.0 + aa / c
        if abs(c) < tiny:
            c = tiny
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 3e-16:
            break
    return h


def betainc(a: float, b: float, x: float) -> float:
    """Regularized incomplete beta I_x(a, b)."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    lbeta = (math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
             + a * math.log(x) + b * math.log1p(-x))
    if x < (a + 1.0) / (a + b + 2.0):
        return math.exp(lbeta) * _betacf(a, b, x) / a
    return 1.0 - math.exp(lbeta) * _betacf(b, a, 1.0 - x) / b


def t_cdf(t: float, df: float) -> float:
    """CDF of Student's t with df degrees of freedom."""
    x = df / (df + t * t)
    p = 0.5 * betainc(df / 2.0, 0.5, x)
    return p if t <= 0 else 1.0 - p


def welch(test: Sequence[float], ref: Sequence[float]
          ) -> Tuple[float, float, float, float]:
    """Returns (diff, se, df, t_for_noninferiority) with H1: diff > -delta."""
    n1, n2 = len(test), len(ref)
    m1, m2 = st.mean(test), st.mean(ref)
    v1, v2 = st.variance(test), st.variance(ref)
    se = math.sqrt(v1 / n1 + v2 / n2)
    df = ((v1 / n1 + v2 / n2) ** 2
          / ((v1 / n1) ** 2 / (n1 - 1) + (v2 / n2) ** 2 / (n2 - 1)))
    return m1 - m2, se, df, m1 - m2


def ni_pvalue(diff: float, se: float, df: float, delta: float) -> float:
    """One-sided p for H0: diff <= -delta against H1: diff > -delta."""
    t = (diff + delta) / se
    return 1.0 - t_cdf(t, df)


# ------------------------------------------------------------------ helpers
def load_json(path: str):
    with open(path, encoding="utf-8-sig") as fh:
        return json.load(fh)


def nft_idea(nov: float, feas: float) -> float:
    return 0.0 if nov + feas == 0 else 2.0 * nov * feas / (nov + feas)


def parse_report(text: str) -> Dict:
    """Pull the machine-comparable cells out of the markdown report."""
    out: Dict = {"aggregate": {}, "ni": {}, "entries": None,
                 "judges": None, "delta": None, "div_pair": None}
    m = re.search(r"entries:\s*(\d+)\s*\(generated=(\d+),\s*published=(\d+)\)", text)
    if m:
        out["entries"] = tuple(int(g) for g in m.groups())
    m = re.search(r"judges:\s*\[(.*?)\]", text)
    if m:
        out["judges"] = sorted(re.findall(r"'([^']+)'", m.group(1)))
    m = re.search(r"delta=([0-9.]+)", text)
    if m:
        out["delta"] = float(m.group(1))
    for grp in ("generated", "published"):
        m = re.search(rf"\|\s*{grp}\s*\|\s*([\d.]+)\s*\|\s*([\d.]+)\s*\|\s*([\d.]+)\s*\|", text)
        if m:
            out["aggregate"][grp] = tuple(float(g) for g in m.groups())
    for dim in DIMENSIONS:
        m = re.search(rf"\|\s*{dim}\s*\|\s*([\d.]+)\s*\|\s*([\d.]+)\s*\|"
                      rf"\s*([+-][\d.]+)\s*\|\s*([\d.]+)\s*\|\s*(YES|no)\s*\|", text)
        if m:
            out["ni"][dim] = (float(m.group(1)), float(m.group(2)),
                              float(m.group(3)), float(m.group(4)), m.group(5))
    m = re.search(r"Div-Pair \(generated pool\):\s*([\d.]+)", text)
    if m:
        out["div_pair"] = float(m.group(1))
    return out


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    base = "data/crossval/eval_out"
    ap.add_argument("--ratings", default=f"{base}/ratings.json")
    ap.add_argument("--key", default=f"{base}/blinded_key.json")
    ap.add_argument("--report", default=f"{base}/report.md")
    ap.add_argument("--delta", type=float, default=0.3)
    ap.add_argument("--alpha", type=float, default=0.05)
    ap.add_argument("--docs", default="docs", help="directory to encoding-check")
    ap.add_argument("--tolerance", type=float, default=0.005,
                    help="max absolute difference tolerated per printed cell")
    args = ap.parse_args(argv)

    try:
        raw = load_json(args.ratings)
        key = load_json(args.key)
        with open(args.report, encoding="utf-8-sig") as fh:
            report_text = fh.read()
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    per_item = raw["per_item"]
    declared_skips = raw.get("skipped", [])
    items = sorted(per_item)
    judges = sorted({j for i in items for j in per_item[i]})
    gen = [i for i in items if key.get(i, "").startswith("gen")]
    pub = [i for i in items if key.get(i, "").startswith("pub")]

    failures: List[str] = []
    notes: List[str] = []

    print("CrossVal-100 - released-output consistency check")
    print("=" * 70)
    print(f"ratings : {args.ratings}")
    print(f"report  : {args.report}")
    print(f"items {len(items)}  generated {len(gen)}  published {len(pub)}  "
          f"judges {len(judges)}")
    print()

    # -- completeness ------------------------------------------------------
    holes = [f"{i}:{j}" for i in items for j in judges if j not in per_item[i]]
    undeclared = [h for h in holes if h not in declared_skips]
    if undeclared:
        failures.append(f"panel incomplete, undeclared holes: {undeclared[:5]}")
    uncovered = [i for i in items if i not in key]
    if uncovered:
        failures.append(f"blinding key does not cover: {uncovered[:5]}")
    incomplete = [i for i in items if any(j not in per_item[i] for j in judges)]
    if incomplete:
        notes.append(f"{len(incomplete)} item(s) lack a rating from every panel "
                     f"judge and are excluded from recomputation: {incomplete[:5]}")
        items = [i for i in items if i not in incomplete]
        gen = [i for i in gen if i not in incomplete]
        pub = [i for i in pub if i not in incomplete]

    if not gen or not pub:
        print("error: could not split arms from blinding key", file=sys.stderr)
        return 2

    # -- recompute ---------------------------------------------------------
    def mean_scores(i: str) -> Dict[str, float]:
        return {d: st.mean(per_item[i][j][d] for j in judges) for d in DIMENSIONS}

    def unit(i: str) -> Dict[str, float]:
        return {d: (s - 1.0) / 4.0 for d, s in mean_scores(i).items()}

    agg = {}
    for grp, ids in (("generated", gen), ("published", pub)):
        u = [unit(i) for i in ids]
        agg[grp] = (st.mean(x["novelty"] for x in u),
                    st.mean(x["feasibility"] for x in u),
                    st.mean(nft_idea(x["novelty"], x["feasibility"]) for x in u))

    ni = {}
    for dim in DIMENSIONS:
        g = [mean_scores(i)[dim] for i in gen]
        p = [mean_scores(i)[dim] for i in pub]
        diff, se, df, _ = welch(g, p)
        pv = ni_pvalue(diff, se, df, args.delta)
        ni[dim] = (st.mean(g), st.mean(p), diff, pv, "YES" if pv < args.alpha else "no")

    got = parse_report(report_text)

    # -- compare -----------------------------------------------------------
    if got["entries"] and got["entries"] != (len(items), len(gen), len(pub)):
        failures.append(f"header entry counts: report {got['entries']} "
                        f"vs data {(len(items), len(gen), len(pub))}")
    if got["judges"] and got["judges"] != judges:
        failures.append(f"judge list: report {got['judges']} vs data {judges}")
    if got["delta"] is not None and abs(got["delta"] - args.delta) > 1e-9:
        notes.append(f"report delta {got['delta']} != --delta {args.delta}")

    print("Aggregate scores (unit scale)")
    print(f"{'group':<12}{'field':<9}{'report':>9}{'recomputed':>13}{'':>4}")
    for grp in ("generated", "published"):
        if grp not in got["aggregate"]:
            failures.append(f"aggregate row missing from report: {grp}")
            continue
        for idx, field in enumerate(("Nov-A", "Feas-A", "NFT")):
            r, c = got["aggregate"][grp][idx], agg[grp][idx]
            ok = abs(r - c) <= args.tolerance
            print(f"{grp:<12}{field:<9}{r:>9.3f}{c:>13.3f}{'  ok' if ok else '  MISMATCH':>4}")
            if not ok:
                failures.append(f"{grp} {field}: report {r:.3f} vs recomputed {c:.3f}")
    print()

    print("Non-inferiority table (1-5 scale)")
    print(f"{'dimension':<14}{'report diff':>12}{'recomputed':>12}"
          f"{'report p':>10}{'recomp p':>10}{'':>4}")
    for dim in DIMENSIONS:
        if dim not in got["ni"]:
            failures.append(f"NI row missing from report: {dim}")
            continue
        r_g, r_p, r_d, r_pv, r_ni = got["ni"][dim]
        c_g, c_p, c_d, c_pv, c_ni = ni[dim]
        bad = []
        if abs(r_g - c_g) > args.tolerance:
            bad.append(f"gen mean {r_g:.2f}/{c_g:.2f}")
        if abs(r_p - c_p) > args.tolerance:
            bad.append(f"pub mean {r_p:.2f}/{c_p:.2f}")
        if abs(r_d - c_d) > args.tolerance:
            bad.append(f"diff {r_d:+.2f}/{c_d:+.2f}")
        if abs(r_pv - c_pv) > 0.001:
            bad.append(f"p {r_pv:.4f}/{c_pv:.4f}")
        if r_ni != c_ni:
            bad.append(f"verdict {r_ni}/{c_ni}")
        print(f"{dim:<14}{r_d:>+12.2f}{c_d:>+12.2f}{r_pv:>10.4f}{c_pv:>10.4f}"
              f"{'  ok' if not bad else '  MISMATCH':>4}")
        if bad:
            failures.append(f"{dim}: " + "; ".join(bad))
    print()

    if got["div_pair"] is not None:
        notes.append(f"Div-Pair {got['div_pair']:.3f} in report is "
                     f"embedding-dependent and is NOT verified here; it must be "
                     f"regenerated with a pinned embedder (reviewer item P0.9)")

    # -- encoding ----------------------------------------------------------
    if os.path.isdir(args.docs):
        for name in sorted(os.listdir(args.docs)):
            path = os.path.join(args.docs, name)
            if not os.path.isfile(path):
                continue
            with open(path, "rb") as fh:
                head = fh.read(4)
            if head[:2] in (b"\xff\xfe", b"\xfe\xff"):
                notes.append(f"{path} is UTF-16; rewrite as UTF-8 "
                             f"(PowerShell: Out-File -Encoding utf8) or it will "
                             f"break utf-8 readers on reproduction")

    # -- verdict -----------------------------------------------------------
    for n in notes:
        print(f"NOTE: {n}")
    if notes:
        print()
    if failures:
        print("FAIL - released report does not match released data")
        for f in failures:
            print(f"  - {f}")
        print()
        print("Regenerate with:")
        print("  python -m evaluation.run_eval analyze \\")
        print("      data/crossval/crossval100.jsonl \\")
        print(f"      {args.key} {args.ratings} \\")
        print(f"      --delta {args.delta} --alpha {args.alpha} --out {args.report}")
        return 1

    print("PASS - every cell of the released report recomputes from the "
          "released ratings.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
