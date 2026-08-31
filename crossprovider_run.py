#!/usr/bin/env python3
"""Run the pre-registered cross-provider judge over CrossVal-100 v3.

Judges all 100 blinded items with a single additional judge from a provider
disjoint from both the released panel and the generator. Writes a NEW ratings
file plus a provenance sidecar; never touches the released artifacts.

Pre-registration: docs/prereg_crossprovider.md. Everything operational here
is fixed by that document and must not be changed mid-run.

Why this file exists rather than `evaluation.run_eval judge --panel xai:grok-4.6`:
`evaluation.judges.build_panel` assigns max_tokens=300 to every model whose
name does not start with kimi-k2/k2. grok-4.6 is a reasoning model that spends
output budget on hidden reasoning before emitting content, so 300 yields empty
responses. Editing judges.py would modify a released file, so the Judge is
constructed here directly with max_tokens=4000 -- the same budget the released
run gave kimi-k2.5 and kimi-k2.6. See prereg section 1.1 and 8(d).

The rubric, system prompt, user prompt, parser and retry loop are NOT
reimplemented: Judge.rate() from evaluation/judges.py is called unchanged, so
scoring semantics are identical to the released run. Token usage is captured
by a transparent recording proxy around the client, which forwards .call()
untouched.

Usage:
  python crossprovider_run.py --ping        # synthetic connectivity check only
  python crossprovider_run.py               # full 100-item run (resumable)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone

# Pre-registered constants. Do not change these after the first rating call.
MODEL = "grok-4.6"
PROVIDER = "xai"
JUDGE_NAME = f"{PROVIDER}/{MODEL}"
MAX_TOKENS = 4000
TEMPERATURE = 0.0
RETRIES = 1

BLINDED = "data/crossval/eval_out/blinded.json"
OUT_RATINGS = "data/crossval/eval_out/ratings_grok.json"
OUT_META = "data/crossval/eval_out/ratings_grok_meta.json"

TZ = timezone(timedelta(hours=3))  # Turkey Standard Time, as in the release


def _now() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


class RecordingClient:
    """Transparent proxy: forwards .call() to the real client unchanged and
    records the response metadata. Adds no behaviour of its own -- the judge
    sees exactly what it would see without this wrapper."""

    def __init__(self, inner):
        self._inner = inner
        self.log = []

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def call(self, **kwargs):
        t0 = time.time()
        resp = self._inner.call(**kwargs)
        self.log.append({
            "at": _now(),
            "elapsed_s": round(time.time() - t0, 2),
            "success": bool(getattr(resp, "success", False)),
            "model": getattr(resp, "model", None),
            "input_tokens": getattr(resp, "input_tokens", None),
            "output_tokens": getattr(resp, "output_tokens", None),
            "cost_usd": getattr(resp, "cost_usd", None),
            "error": getattr(resp, "error", None),
            "max_tokens_requested": kwargs.get("max_tokens"),
            "text_prefix": (getattr(resp, "text", "") or "")[:80],
        })
        return resp


def _sha256(path: str) -> str:
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def main() -> int:
    global PROVIDER, MODEL, JUDGE_NAME, MAX_TOKENS
    ap = argparse.ArgumentParser()
    ap.add_argument("--ping", action="store_true",
                    help="synthetic connectivity check only; rates no real item")
    ap.add_argument("--blinded", default=BLINDED)
    ap.add_argument("--out", default=OUT_RATINGS)
    ap.add_argument("--meta", default=OUT_META)
    # Follow-up experiments E1/E2 (docs/prereg_crossprovider_followup.md) reuse
    # this runner with different judges. Defaults are the E0 values, so a bare
    # `python crossprovider_run.py` still reproduces E0 exactly.
    ap.add_argument("--provider", default=PROVIDER)
    ap.add_argument("--model", default=MODEL)
    ap.add_argument("--max-tokens", type=int, default=MAX_TOKENS)
    # E3 Amendment 1 (docs/prereg_moonshot_e3.md section 8a): kimi-k3 rejects
    # temperature 0.0, and _coerce_temperature only matches the literal prefix
    # kimi-k2. This overrides the coercion on the client INSTANCE so that
    # claude_provider.py stays byte-identical. Recorded in the sidecar.
    ap.add_argument("--force-temperature", type=float, default=None)
    a = ap.parse_args()

    PROVIDER, MODEL, MAX_TOKENS = a.provider, a.model, a.max_tokens
    JUDGE_NAME = f"{PROVIDER}/{MODEL}"

    from claude_provider import OpenAICompatClient, _provider_credentials
    from evaluation.judges import Judge, _PING_ITEM
    from evaluation import EvaluationError

    api_key, base_url, _default = _provider_credentials(PROVIDER)
    if not api_key or not base_url:
        print(f"ERROR: no credentials for provider {PROVIDER!r}", file=sys.stderr)
        return 2

    inner = OpenAICompatClient(api_key=api_key, model=MODEL,
                               base_url=base_url, provider_name=PROVIDER)
    if a.force_temperature is not None:
        inner._coerce_temperature = lambda t, _v=a.force_temperature: _v
    client = RecordingClient(inner)
    judge = Judge(name=JUDGE_NAME, client=client, max_tokens=MAX_TOKENS)

    print(f"judge      : {JUDGE_NAME}")
    print(f"base_url   : {base_url}")
    print(f"max_tokens : {MAX_TOKENS}   temperature requested: {TEMPERATURE}")
    print(f"effective temperature: {inner._coerce_temperature(TEMPERATURE)}")
    print()

    if a.ping:
        print("synthetic ping (rates no benchmark item)...")
        try:
            scores = judge.rate(dict(_PING_ITEM), retries=RETRIES)
            print("  scores:", scores)
            print("  usage :", json.dumps(client.log[-1], ensure_ascii=False))
            print("PING OK")
            return 0
        except EvaluationError as e:
            print(f"PING FAILED: {e}")
            print("  attempts:", json.dumps(client.log, indent=2, ensure_ascii=False))
            return 1

    view = json.load(open(a.blinded, encoding="utf-8-sig"))
    blinded_sha = _sha256(a.blinded)
    print(f"blinded view: {len(view)} items  sha256={blinded_sha[:16]}...")

    # Resume: every completed rating is persisted immediately, mirroring
    # evaluation.run_eval.cmd_judge's checkpointing.
    per_item = {}
    meta = {}
    if os.path.exists(a.out):
        per_item = json.load(open(a.out, encoding="utf-8")).get("per_item", {})
        print(f"resuming: {sum(len(v) for v in per_item.values())} ratings on disk")
    if os.path.exists(a.meta):
        meta = json.load(open(a.meta, encoding="utf-8"))

    calls = meta.get("calls", [])
    errors = meta.get("errors", [])
    started = meta.get("run_started_at") or _now()

    def _persist(final=False):
        json.dump({"per_item": per_item, "skipped": []},
                  open(a.out, "w", encoding="utf-8"),
                  ensure_ascii=False, indent=2)
        json.dump({
            "judge_name": JUDGE_NAME,
            "provider": PROVIDER,
            "resolved_model": MODEL,
            "base_url": base_url,
            "temperature_requested": TEMPERATURE,
            "temperature_effective": inner._coerce_temperature(TEMPERATURE),
            "max_tokens": MAX_TOKENS,
            "retries": RETRIES,
            "retry_policy": "budget doubles per attempt, capped at 16000 "
                            "(evaluation/judges.py Judge.rate, unchanged)",
            "prereg": "docs/prereg_crossprovider.md",
            "blinded_view": a.blinded,
            "blinded_view_sha256": blinded_sha,
            "run_started_at": started,
            "run_finished_at": _now() if final else None,
            "n_items": len(view),
            "n_rated": sum(len(v) for v in per_item.values()),
            "n_errors": len(errors),
            "errors": errors,
            "calls": calls,
        }, open(a.meta, "w", encoding="utf-8"), ensure_ascii=False, indent=2)

    total = len(view)
    for i, item in enumerate(view, 1):
        bid = str(item.get("blind_id") or "")
        if not bid:
            print("ERROR: blinded item missing blind_id", file=sys.stderr)
            return 2
        if per_item.get(bid, {}).get(JUDGE_NAME):
            continue
        n0 = len(client.log)
        try:
            scores = judge.rate(item, retries=RETRIES)
            per_item.setdefault(bid, {})[JUDGE_NAME] = scores
            status = "ok"
        except EvaluationError as e:
            # Pre-registered error policy: log it, never substitute a default.
            errors.append({"blind_id": bid, "at": _now(), "error": str(e)})
            status = "ERROR"
            print(f"  [{i}/{total}] {bid}: ERROR {e}")
        for rec in client.log[n0:]:
            rec["blind_id"] = bid
            calls.append(rec)
        if status == "ok":
            u = client.log[-1]
            print(f"  [{i}/{total}] {bid}: {scores}  "
                  f"({u['elapsed_s']}s, in={u['input_tokens']}, "
                  f"out={u['output_tokens']})")
        _persist()

    _persist(final=True)
    rated = sum(len(v) for v in per_item.values())
    spent = sum((c.get("cost_usd") or 0) for c in calls)
    print()
    print(f"rated {rated}/{total}   errors: {len(errors)}   "
          f"calls: {len(calls)}   est cost: ${spent:.4f}")
    print(f"wrote {a.out}")
    print(f"wrote {a.meta}")
    return 0 if rated == total else 1


if __name__ == "__main__":
    sys.exit(main())
