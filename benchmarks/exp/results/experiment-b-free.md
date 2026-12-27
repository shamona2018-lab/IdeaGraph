# Experiment B, free variant (2026-12-27)

- Setup: Qwen3.5 4B writers and a Qwen3.5 4B critic. Each writer has its own memory, and the writers share a board. The swarm ran 6 cycles on the first gap of each of 5 topics (gaps 2-1, 3-1, 4-1, 6-1 and 9-1). Cost: $0.
- The swarm's own critic scored its board 0.81, 0.97, 1.0, 1.0, 1.0 and 1.0 over the 6 cycles.
- Blind grading (batch6-input.json and batch6-judge.json) mixed 30 titles: 10 from the cycle-1 board, 10 from the cycle-6 board and 10 from the app's current titles (A0f) for the same gaps. The scores below are rescaled to the 55 title points.

| Arm | Precise /15 | Novel /25 | Creative /15 | Title points /55 | Titles that fill the gap |
|---|---|---|---|---|---|
| Cycle 1 board | 12.5 | 15.0 | 4.4 | 31.9 | 7 of 10 |
| Cycle 6 board | 12.0 | 2.5 | 0.0 | **14.5** | 1 of 10 |
| A0f (app today) | 13.0 | 15.0 | 4.6 | 32.6 | 7 of 10 |

**Result: FAIL.** The swarm got worse while its own critic said it was improving. The shared board taught "always name the exact dataset", so by cycle 6 the writers were inventing sources, such as an "ISO 14812" for solar cells, an "IEC 61701" for burnout sensor data and a "China Coastal Aquifer Database (2024–2026)". Their titles also drifted away from the gaps.
Lesson: a learning loop that trusts its own critic chases whatever that critic rewards. Do not add the swarm. Round 5 added a guard that drops titles naming standard codes that neither the gap nor its papers mention.
Limits: 5 gaps, one judge, small models only. The paid Claude version is untested.
