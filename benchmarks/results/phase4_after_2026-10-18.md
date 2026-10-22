# Phase 4 after (2026-10-18)

5-persona run, stand-in model (`python -m benchmarks.persona_run`). Needs met: **23/25**
(Phase 0: 9/25, Phase 1 and 2: 14/25). Jargon words per screen: 25–57 → 0–3. Topic boxes on the
first screen: 2 → 1.

| persona | topic boxes | buttons on first screen | actions | ideas | needs met | jargon words |
|---|---|---|---|---|---|---|
| PhD student, machine learning | 1 | 17 | 2 | 10 | 4/5 | 1 |
| Professor planning a grant | 1 | 17 | 2 | 8 | 4/5 | 1 |
| Startup founder, non-technical | 1 | 17 | 2 | 8 | 5/5 | 2 |
| Product manager in a small team | 1 | 17 | 2 | 10 | 5/5 | 0 |
| Arabic-speaking university student | 1 | 17 | 2 | 22 | 5/5 | 3 |

| check | phd | prof | founder | pm | ar_student |
|---|---|---|---|---|---|
| one_topic_box | ✅ | ✅ | ✅* | ✅* | ✅* |
| ideas_shown | ✅* | ✅* | ✅* | ✅* | ✅* |
| why_new_shown | ✅* | ✅ | ✅ | ✅ | ✅ |
| why_new_one_line | ✅ | ✅ | ✅* | ✅ | ✅ |
| sources_on_card | ❌* | ❌* | ❌ | ❌ | ❌ |
| method_routes | ✅* | ✅* | ✅ | ✅ | ✅ |
| share_each_idea | ✅ | ✅ | ✅* | ✅* | ✅ |
| export_one_click | ✅* | ✅* | ✅ | ✅* | ✅ |
| low_jargon | ✅ | ✅ | ✅* | ✅ | ✅* |
| arabic_ui | ✅ | ✅ | ✅ | ✅ | ✅* |
| guided_mode | ✅ | ✅ | ✅ | ✅* | ✅* |
| power_mode | ✅ | ✅* | ✅ | ✅ | ✅ |
| no_errors | ✅ | ✅ | ✅ | ✅ | ✅ |

`*` = this persona cannot do without it.

The two misses are `sources_on_card` for the PhD student and the professor: this sandbox can't reach
the paper APIs, so labels read Unchecked. Phase 4 screenshot: `phase4-arabic-phone.png`.
