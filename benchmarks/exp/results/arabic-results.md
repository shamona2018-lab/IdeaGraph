# Jais 3 vs Qwen 4B on Arabic titles (free, blind, 2026-12-27)

- Topics, as typed in Arabic: العمل عن بعد ورفاهية الموظفين ، تملح المياه الجوفية في الخزانات الساحلية ، إعادة إعمار المساكن بعد الحرب (the round-2 gaps for topics 3, 6 and 8).
- Both models wrote titles with the app's own translated-title prompt. The models were Jais 3 3.7B Q4_K_M (IFM/Jais-3-3.7B-GGUF) and Qwen3.5 4B Q4, both run on llama.cpp on a 4-core CPU.
- The judge was agent 8 (Opponent), working blind on the shuffled batch arabic-batch.json, with its verdicts in arabic-judge.json. The id map is kept outside the shared folder.

| Model | Titles | Natural Arabic (arabic_ok) | Precise share | Fills the gap | On topic |
|---|---|---|---|---|---|
| Jais 3 3.7B | 18 | **17 (94%)** | 0.87 | **17** | 17 |
| Qwen3.5 4B | 17 | 4 (24%) | 0.90 | 11 | 17 |

Speed: Jais took 17.8 s per gap for 4 English drafts, and Qwen 7.8 s.

Verdict against the rule written beforehand: Jais "counts as better for Arabic" only if both natural Arabic and Precise match or beat Qwen. Natural Arabic is far higher for Jais, but Precise is 0.03 lower (about one field over 18 titles). So under the strict rule, Jais does **not** pass. In practice Jais's Arabic is much better, and its titles more often fill the gap. This was 3 topics and one judge.
