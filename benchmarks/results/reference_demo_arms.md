# Arms: v1 vs v2 vs baseline (stand-in model: placeholder text, structure only)

> Stand-in model run. Every idea is placeholder text, so these numbers only show that each arm runs end to end and that v2's extra stages (strategist, review, revision, diversity order) cost about 10 more LLM calls per topic. They say nothing about idea quality. Re-run with a real provider key, and add `--pairwise v1 v2`, to get the comparison that matters.

_Generated 2026-10-10 22:07 UTC_

| set | topic | n | distinct | diversity | completeness | quality | best | score | falsifiable | baseline | agents_ok | llm_calls | elapsed_s |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| v1 | few-shot learning for medical NLP | 11 | 1.0 | 0.452 | 1.0 | 0.607 | 0.68 | 0.765 | 0.0 | 0.0 | 12 | 75 | 2.3 |
| v2 | few-shot learning for medical NLP | 10 | 1.0 | 0.477 | 1.0 | 0.605 | 0.67 | 0.771 | 0.0 | 0.0 | 12 | 85 | 2.2 |
| baseline | few-shot learning for medical NLP | 12 | 0.167 | 0.196 | 1.0 | 0.555 | 0.576 | 0.479 | 0.0 | 0.0 | 1 | 24 | 0.1 |
| v1 | graph neural networks for drug repurposing | 8 | 1.0 | 0.494 | 1.0 | 0.608 | 0.709 | 0.776 | 0.0 | 0.0 | 12 | 75 | 2.1 |
| v2 | graph neural networks for drug repurposing | 8 | 1.0 | 0.511 | 1.0 | 0.607 | 0.709 | 0.779 | 0.125 | 0.125 | 12 | 85 | 2.2 |
| baseline | graph neural networks for drug repurposing | 12 | 0.25 | 0.189 | 1.0 | 0.553 | 0.562 | 0.498 | 0.0 | 0.0 | 1 | 24 | 0.1 |
| v1 | energy-efficient transformer inference | 14 | 1.0 | 0.432 | 1.0 | 0.565 | 0.635 | 0.749 | 0.0 | 0.0 | 12 | 75 | 2.1 |
| v2 | energy-efficient transformer inference | 14 | 1.0 | 0.436 | 1.0 | 0.568 | 0.649 | 0.751 | 0.0 | 0.0 | 12 | 85 | 2.2 |
| baseline | energy-efficient transformer inference | 12 | 0.25 | 0.205 | 1.0 | 0.555 | 0.572 | 0.503 | 0.0 | 0.0 | 1 | 24 | 0.0 |

Metrics: distinct = share surviving near-duplicate folding; diversity = mean pairwise lexical distance; completeness = share with all six fields; quality/best = heuristic judge composite; score = mean of distinct, diversity, completeness, quality; falsifiable = share stating what would refute them; baseline = share naming a baseline to beat. See the module docstring for the head-to-head protocol.
