# Model and API provenance - CrossVal-100 v3 judging run

Values below are read from the released code, not from memory:
config.py (KIMI_BASE_URL, default model), judges.py (temperature, max_tokens,
retry policy), claude_provider.py (_coerce_temperature, _provider_credentials).

## Judge panel (exact model strings sent to the API)

| Role | Model ID | Temperature | max_tokens | Notes |
|---|---|---|---|---|
| Judge 1 | moonshot-v1-32k | 0.0 | 300 | deterministic; fails the liveness invariant (Sec 5.2) |
| Judge 2 | kimi-k2.5 | 1.0 (coerced) | 4000 | live; non-deterministic |
| Judge 3 | kimi-k2.6 | 1.0 (coerced) | 4000 | live; non-deterministic |

- Provider: Moonshot AI (Kimi), OpenAI-compatible chat-completions API
- Base URL: https://api.moonshot.ai/v1 (config.py KIMI_BASE_URL default;
  the .cn endpoint was NOT used)
- Panel spec as passed to run_eval: "kimi:moonshot-v1-32k,kimi:kimi-k2.5,kimi:kimi-k2.6"
- Temperature: requested 0.0 for all judges. The provider client coerces
  kimi-k2* reasoning models to 1.0, which those models require
  (claude_provider.OpenAICompatClient._coerce_temperature). Two of three
  judges are therefore non-deterministic; disclosed in Sec 6.4 and Limitations.
- max_tokens: 4000 for kimi-k2* judges, 300 otherwise (judges.py). On retry,
  the budget doubles per attempt to a 16000 ceiling.
- API seed: not set; the provider does not expose a seed parameter.
- Blinding seed: 42 (item order and blind-id assignment, not sampling).

## Judging run
- Calls: 300 (100 items x 3 judges), 300 completed, 0 skipped
- Dates: 2026-08-22, approximately 00:01-00:11 Turkey Standard Time (UTC+3).
  Bounded by file mtimes: eval_out/blinded.json written 00:01:11 (blinding
  complete, judging begins) and eval_out/ratings.json written 00:11:14
  (ratings complete). Release files packaged at 00:11:14 the same night.
  Recovered from filesystem timestamps; no separate run log was kept.
- Retries or re-runs: none recorded; ratings.json reports 300/300 with an
  empty skip list.

## Generator
- Dates: on or before 2026-08-22 00:01 Turkey Standard Time (UTC+3), the mtime
  of data/crossval/crossval_generated.jsonl. Exact generation start not recorded.