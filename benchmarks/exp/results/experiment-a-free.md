# Experiment A, free variant (2026-12-27)

- A0f is the app's current free setup: Qwen3.5 4B writes 2 titles per gap, giving the round-2 titles.
- A1f is the mixed setup: Qwen3.5 9B leads. It judges the 4 Qwen 4B drafts and the 4 Jais 3 drafts for each gap, then writes the final 2 titles.
- Both arms used the same 33 gaps and the same source checks. One blind Opponent batch graded both: batch5-input.json, with verdicts in batch5-judge.json.

| Arm | Total | Precise /15 | Novel /25 | Creative /15 | Title points /55 | Seconds per gap (4-core CPU) |
|---|---|---|---|---|---|---|
| A0f (Qwen 4B alone) | 75.6 | 12.75 | 19.98 | 10.53 | 43.26 | about 8 |
| A1f (9B leads, 4B + Jais draft) | 79.5 | 13.22 | 22.90 | 10.98 | **47.10** | about 50 (24.1 to lead, 17.8 for Jais drafts, 7.8 for Qwen drafts) |

**Result: PASS on the free pass rule.** Title points rose by 3.84, which clears the 2.0 bar, and the extra time is about 42 s per gap, under the 90 s limit. Most of the gain is in Novel (+2.9).
Cost: $0, because all models run locally.
Limits: one judge and one run. Claude as the leader is still untested, because the key was refused. Accurate is the same in both arms, since they share the same gaps.
