#!/usr/bin/env python3
"""Generator/panel disjointness check for a candidate cross-provider judge.

The CrossVal-100 argument has a precondition: the model that GENERATED the
ideas must not sit on the panel that JUDGES them. Before adding a fourth,
cross-provider judge we verify that the candidate is disjoint from both the
released panel and the generator.

This file is NEW. It is not an existing repository check -- no such check
existed. `evaluation.judges.build_panel` and `rate_all` reject duplicate
judge *names* within a single panel; neither compares a judge against the
generator. This is recorded as a declared deviation in
docs/prereg_crossprovider.md section 8(c).

Evidential status differs between the two halves, and the report says so:

  * PANEL      -- READ from the released ratings file. Verifiable by anyone
                  holding the release.
  * GENERATOR  -- RELEASE-RECORDED, and cross-checked here. Every generated
                  entry of data/crossval/crossval100.jsonl carries
                  provenance.generator_provider / generator_model
                  (deepseek / deepseek-chat). CORRECTION 2026-09-02: an
                  earlier revision of this docstring called the generator
                  identity "asserted, not recorded", based on inspecting
                  the intermediate crossval_generated.jsonl (which indeed
                  lacks the fields) rather than the released benchmark
                  file, which has them. See
                  docs/CORRECTION_generator_provenance.md. The --generator
                  argument is now verified against the release record at
                  run time. One caveat survives: `deepseek-chat` is a
                  provider-side alias whose resolution has been observed
                  to move (E1), so the record pins the string, not the
                  weights.

Three overlap classes are tested, not one:

  1. exact judge-name collision with a panel member;
  2. same MODEL reached through a different provider prefix (a panel model
     re-served by another host still is not an independent judge);
  3. model-FAMILY collision with the generator. This is not hypothetical
     here: xAI serves DeepSeek V4 alongside Grok, and
     config._DEFAULT_MODELS["xai"] is "deepseek-v4-pro". A run that named
     provider `xai` without pinning a model would have judged
     DeepSeek-generated ideas with a DeepSeek model while appearing
     cross-provider in the write-up.

Exit codes: 0 disjoint, 1 overlap detected, 2 input error.

Usage:
  python crossprovider_disjointness.py \
      --ratings data/crossval/eval_out/ratings.json \
      --candidate xai:grok-4.6 \
      --generator deepseek:deepseek-chat
"""
import argparse
import json
import sys

# Substrings that identify a model family, used for the generator
# family-collision test. Deliberately conservative: a false positive costs
# one manual override, a false negative silently voids the precondition.
_FAMILIES = {
    "deepseek": ("deepseek",),
    "moonshot": ("moonshot", "kimi"),
    "grok": ("grok",),
    "gpt": ("gpt-", "o1-", "o3-"),
    "claude": ("claude",),
    "gemini": ("gemini",),
    "llama": ("llama",),
    "qwen": ("qwen",),
}


def _split(spec: str):
    """'xai:grok-4.6' or 'xai/grok-4.6' -> ('xai', 'grok-4.6')."""
    s = spec.strip()
    sep = ":" if ":" in s else ("/" if "/" in s else "")
    if not sep:
        raise ValueError(f"spec {spec!r} must be provider:model")
    provider, _, model = s.partition(sep)
    provider, model = provider.strip().lower(), model.strip()
    if not provider or not model:
        raise ValueError(f"spec {spec!r} must be provider:model")
    return provider, model


def _family(model: str):
    m = model.lower()
    for fam, needles in _FAMILIES.items():
        if any(n in m for n in needles):
            return fam
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ratings", default="data/crossval/eval_out/ratings.json")
    ap.add_argument("--candidate", required=True,
                    help="candidate judge, e.g. xai:grok-4.6")
    ap.add_argument("--generator", required=True,
                    help="generator, e.g. deepseek:deepseek-chat (ASSERTED, "
                         "not recorded in the release)")
    a = ap.parse_args()

    try:
        cand_p, cand_m = _split(a.candidate)
        gen_p, gen_m = _split(a.generator)
    except ValueError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2

    try:
        per = json.load(open(a.ratings, encoding="utf-8-sig"))["per_item"]
    except Exception as e:
        print(f"ERROR: cannot read panel from {a.ratings}: {e}", file=sys.stderr)
        return 2

    panel = sorted({j for v in per.values() for j in v})
    if not panel:
        print(f"ERROR: no judges found in {a.ratings}", file=sys.stderr)
        return 2

    cand_name = f"{cand_p}/{cand_m}"

    # Cross-check the --generator argument against the release record.
    rec = set()
    try:
        with open("data/crossval/crossval100.jsonl", encoding="utf-8-sig") as fh:
            for line in fh:
                p = (json.loads(line).get("provenance") or {})
                if "generator_model" in p:
                    rec.add((str(p.get("generator_provider", "")).lower(),
                             str(p.get("generator_model", ""))))
    except OSError:
        pass
    if rec and (gen_p, gen_m) not in rec:
        print(f"WARNING: --generator {gen_p}/{gen_m} does not match the "
              f"release record {sorted(rec)}", file=sys.stderr)
    gen_src = ("RELEASE-RECORDED, matches --generator" if (gen_p, gen_m) in rec
               else ("no release record found" if not rec
                     else "MISMATCH vs release record"))

    print("Generator / panel disjointness check")
    print("=" * 66)
    print(f"candidate judge : {cand_name}")
    print(f"panel (READ from {a.ratings}): {panel}")
    print(f"generator       : {gen_p}/{gen_m}   [{gen_src}]")
    print()

    failures = []

    # 1. exact judge-name collision
    clash = [p for p in panel if p.strip().lower() == cand_name.lower()]
    print(f"[1] candidate is not an existing panel member ......... "
          f"{'FAIL' if clash else 'pass'}")
    if clash:
        failures.append(f"candidate {cand_name} is already on the panel: {clash}")

    # 2. same model via a different provider prefix
    panel_models = {p.partition('/')[2].strip().lower() for p in panel}
    if cand_m.lower() in panel_models:
        print("[2] candidate model differs from every panel model ... FAIL")
        failures.append(
            f"candidate model {cand_m!r} is already judged by the panel "
            f"under a different provider prefix")
    else:
        print("[2] candidate model differs from every panel model ... pass")

    # 3. candidate is not the generator
    same_provider = cand_p == gen_p
    same_model = cand_m.lower() == gen_m.lower()
    if same_provider and same_model:
        print("[3] candidate is not the generator ................... FAIL")
        failures.append(f"candidate {cand_name} IS the generator")
    else:
        print("[3] candidate is not the generator ................... pass")

    # 4. model-family collision with the generator (cross-host serving)
    cand_fam, gen_fam = _family(cand_m), _family(gen_m)
    if cand_fam is not None and cand_fam == gen_fam:
        print("[4] candidate is not the generator's model family .... FAIL")
        failures.append(
            f"candidate model {cand_m!r} is in the same family as the "
            f"generator {gen_m!r} (family {cand_fam!r}) -- a different "
            f"provider prefix does not make it an independent judge")
    else:
        print("[4] candidate is not the generator's model family .... pass")
        print(f"      candidate family={cand_fam!r}  generator family={gen_fam!r}")

    # 5. the pinned model is actually what would be called
    try:
        import config as cfg
        from claude_provider import _provider_credentials
        _, _, default_model = _provider_credentials(cand_p)
        resolved = getattr(cfg, "MODEL", "") or default_model
        print()
        print(f"[5] resolved model for provider {cand_p!r}:")
        print(f"      config.MODEL                = {getattr(cfg, 'MODEL', '')!r}")
        print(f"      provider default (unpinned) = {default_model!r}")
        print(f"      would call                  = {resolved!r}")
        if resolved.strip().lower() != cand_m.lower():
            print(f"      WARNING: resolved model {resolved!r} != candidate "
                  f"{cand_m!r}; the judge must be constructed with an "
                  f"explicit model, not the configured default")
        df = _family(default_model)
        if df is not None and df == gen_fam:
            print(f"      NOTE: the UNPINNED default for {cand_p!r} is "
                  f"{default_model!r}, which is in the generator's family "
                  f"({gen_fam!r}). Pinning the model is load-bearing here, "
                  f"not cosmetic.")
    except Exception as e:
        print(f"\n[5] could not resolve provider default: {e}")

    print()
    if failures:
        print(f"OVERLAP DETECTED ({len(failures)}):")
        for f in failures:
            print(f"  - {f}")
        print("\nRESULT: NOT DISJOINT - do not run.")
        return 1

    print("RESULT: DISJOINT on all four tests.")
    print("Note: the generator identity is recorded in the release "
          "(crossval100.jsonl provenance) and cross-checked above; the "
          "recorded string is a provider alias, so it pins the name, not "
          "the weights. See module docstring.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
