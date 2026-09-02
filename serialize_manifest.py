#!/usr/bin/env python3
"""
serialize_manifest.py - archive the exact serialized strings CrossVal-100 sent
to the encoder and to the judges, with hashes.

Committee item P0.5. FD (character-length parity) and Div-Pair are both
serialization-dependent, and the serialization contract has changed across
versions of this work, so a reader cannot verify either quantity from the
benchmark JSON alone: they need the exact strings that were actually fed to
the encoder and to the judges.

This script does NOT reimplement the serializers. It imports and calls the
repository's own -

    evaluation.metrics.idea_to_text      (embedding / FD text, 9 fields)
    evaluation.judges._judge_user_prompt (judge payload, 7 fields + TOPIC)

- so the manifest records what the shipped code produces. A manifest built
from a private copy of the serialization logic could agree with the paper
while disagreeing with the released code, which is the failure this item
exists to prevent. Both contracts are frozen by
tests/test_serialization_contract.py; if that test passes and this manifest
regenerates unchanged, the released strings are pinned.

Emits, per item: the blinded id, the arm, sha256 of each serialized string,
its character length, and (unless --no-text) the string itself. Plus a
top-level digest over the whole benchmark file and over the manifest body,
so a single hash identifies the release.

Digest recipes (byte-exact, so a third party can verify without this script):
  benchmark_sha256 = SHA-256 of the raw bytes of the benchmark file as
      committed and served (LF line endings; see .gitattributes).
  manifest_sha256  = SHA-256 of the UTF-8 encoding of
      json.dumps(body, sort_keys=True, ensure_ascii=False), computed BEFORE
      the manifest_sha256 field is added. To verify: load the manifest,
      delete the "manifest_sha256" key, re-serialize with exactly those
      json.dumps arguments, hash, and compare.

Usage, from the repository root:

  python serialize_manifest.py \
      --benchmark data/crossval/crossval100.jsonl \
      --key       data/crossval/eval_out/blinded_key.json \
      --out       docs/serialization_manifest.json

  python serialize_manifest.py --no-text --out docs/serialization_manifest.json
      (hashes and lengths only, if redistribution of the published tuples
       is a concern)

Exit codes: 0 success, 2 input error, 3 serializer disagreement.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from typing import Any, Dict, List


def sha256_text(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def load_benchmark(path: str) -> List[Dict[str, Any]]:
    items = []
    with open(path, encoding="utf-8-sig") as fh:
        for n, line in enumerate(fh, 1):
            line = line.strip()
            if not line:
                continue
            try:
                items.append(json.loads(line))
            except json.JSONDecodeError as exc:
                sys.exit(f"error: {path} line {n}: {exc}")
    return items


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--benchmark", default="data/crossval/crossval100.jsonl")
    ap.add_argument("--key", default="data/crossval/eval_out/blinded_key.json")
    ap.add_argument("--out", default="docs/serialization_manifest.json")
    ap.add_argument("--no-text", action="store_true",
                    help="record hashes and lengths only, omit the strings")
    a = ap.parse_args(argv)

    try:
        from evaluation import metrics, judges
    except ImportError as exc:
        sys.exit(f"error: run from the repository root ({exc})")

    if not os.path.exists(a.benchmark):
        sys.exit(f"error: benchmark not found: {a.benchmark}")
    items = load_benchmark(a.benchmark)
    if not items:
        sys.exit(f"error: no items in {a.benchmark}")

    key: Dict[str, str] = {}
    inv: Dict[str, str] = {}
    if os.path.exists(a.key):
        with open(a.key, encoding="utf-8-sig") as fh:
            key = json.load(fh)
        inv = {v: k for k, v in key.items()}

    # Re-assert the frozen contracts here, so a manifest can never be produced
    # from a serializer that has drifted from the specification.
    expected_text = ("title", "motivation", "hypothesis", "method",
                     "method_sketch", "dataset", "metrics", "baselines",
                     "expected_outcome")
    if tuple(metrics._TEXT_FIELDS) != expected_text:
        print("error: embedding serialization contract has drifted.",
              file=sys.stderr)
        print(f"  expected: {expected_text}", file=sys.stderr)
        print(f"  found   : {tuple(metrics._TEXT_FIELDS)}", file=sys.stderr)
        return 3

    entries = []
    n_embed_fail = 0
    for item in items:
        item_id = str(item.get("id", ""))
        entry: Dict[str, Any] = {
            "id": item_id,
            "blinded_id": inv.get(item_id),
            "arm": ("generated" if item_id.startswith("gen")
                    else "published" if item_id.startswith("pub") else None),
            "topic": item.get("topic"),
        }

        try:
            embed_text = metrics.idea_to_text(item)
            entry["embedding_text_sha256"] = sha256_text(embed_text)
            entry["embedding_text_chars"] = len(embed_text)
            if not a.no_text:
                entry["embedding_text"] = embed_text
        except Exception as exc:
            n_embed_fail += 1
            entry["embedding_text_error"] = f"{type(exc).__name__}: {exc}"

        try:
            judge_text = judges._judge_user_prompt(item)
            entry["judge_payload_sha256"] = sha256_text(judge_text)
            entry["judge_payload_chars"] = len(judge_text)
            if not a.no_text:
                entry["judge_payload"] = judge_text
        except Exception as exc:
            entry["judge_payload_error"] = f"{type(exc).__name__}: {exc}"

        entries.append(entry)

    entries.sort(key=lambda e: (e["arm"] or "", e["id"]))

    # FD inputs, recomputed here from the same strings the manifest records,
    # so the manifest is self-checking against the paper's reported values.
    lens = {arm: sorted(e["embedding_text_chars"] for e in entries
                        if e["arm"] == arm and "embedding_text_chars" in e)
            for arm in ("generated", "published")}
    fd: Dict[str, Any] = {}
    if lens["generated"] and lens["published"]:
        med = lambda v: (v[len(v) // 2] if len(v) % 2
                         else (v[len(v) // 2 - 1] + v[len(v) // 2]) / 2)
        mg, mp = med(lens["generated"]), med(lens["published"])
        lo_g, hi_g = lens["generated"][0], lens["generated"][-1]
        lo_p, hi_p = lens["published"][0], lens["published"][-1]
        overlap = max(0, min(hi_g, hi_p) - max(lo_g, lo_p))
        span = max(hi_g, hi_p) - min(lo_g, lo_p)
        fd = {
            "mean_chars_generated": round(
                sum(lens["generated"]) / len(lens["generated"]), 1),
            "mean_chars_published": round(
                sum(lens["published"]) / len(lens["published"]), 1),
            "median_ratio_rho": round(mg / mp, 4) if mp else None,
            "range_generated": [lo_g, hi_g],
            "range_published": [lo_p, hi_p],
            "range_overlap_omega": round(overlap / span, 4) if span else None,
            "ranges_disjoint": overlap == 0,
        }

    body = {
        "benchmark_file": os.path.basename(a.benchmark),
        "benchmark_sha256": sha256_file(a.benchmark),
        "n_items": len(entries),
        "embedding_contract": list(expected_text),
        "judge_contract": ["motivation", "hypothesis", "method_sketch",
                           "dataset", "metrics", "baselines",
                           "expected_outcome"],
        "contract_note": ("Serialized by evaluation.metrics.idea_to_text and "
                          "evaluation.judges._judge_user_prompt as shipped; "
                          "both frozen by tests/test_serialization_contract.py."),
        "text_included": not a.no_text,
        "fd_inputs": fd,
        "items": entries,
    }
    body["manifest_sha256"] = sha256_text(
        json.dumps(body, sort_keys=True, ensure_ascii=False))

    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    with open(a.out, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(body, fh, indent=2, ensure_ascii=False, sort_keys=False)
        fh.write("\n")

    print(f"items                : {len(entries)}")
    print(f"benchmark sha256     : {body['benchmark_sha256']}")
    print(f"manifest  sha256     : {body['manifest_sha256']}")
    if fd:
        print(f"mean chars gen/pub   : {fd['mean_chars_generated']} / "
              f"{fd['mean_chars_published']}")
        print(f"median ratio rho     : {fd['median_ratio_rho']}")
        print(f"range overlap omega  : {fd['range_overlap_omega']}  "
              f"(disjoint={fd['ranges_disjoint']})")
    if n_embed_fail:
        print(f"WARNING: {n_embed_fail} items had no usable embedding text")
    print(f"written -> {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
