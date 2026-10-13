# Arms: v1 vs v2 vs v3 vs baseline (stand-in model: placeholder text, structure only)

> Stand-in model run. Every idea is placeholder text, so these numbers only show that each arm runs end to end and what v3's extra stages cost: about 19 more LLM calls per topic than v2 (obvious-idea fence, top-4 tournament, one generation of evolution; nearest-paper evidence is free). They say nothing about idea quality. Re-run with a real provider key: `python -m benchmarks.novelty_bench --arms v2,v3 --pairwise v2 v3 --topics ...`.

_Generated 2026-10-13 22:02 UTC_

| set | topic | n | distinct | diversity | completeness | quality | best | score | falsifiable | baseline | agents_ok | llm_calls | elapsed_s |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| v1 | few-shot learning for medical NLP | 11 | 1.0 | 0.402 | 1.0 | 0.61 | 0.67 | 0.753 | 0.0 | 0.0 | 12 | 75 | 2.3 |
| v2 | few-shot learning for medical NLP | 12 | 1.0 | 0.448 | 1.0 | 0.601 | 0.67 | 0.762 | 0.0 | 0.0 | 12 | 85 | 2.2 |
| v3 | few-shot learning for medical NLP | 9 | 1.0 | 0.5 | 1.0 | 0.605 | 0.67 | 0.776 | 0.0 | 0.0 | 12 | 104 | 3.2 |
| baseline | few-shot learning for medical NLP | 12 | 0.25 | 0.192 | 1.0 | 0.555 | 0.576 | 0.499 | 0.0 | 0.0 | 1 | 24 | 0.0 |
| v1 | graph neural networks for drug repurposing | 7 | 1.0 | 0.543 | 1.0 | 0.582 | 0.695 | 0.781 | 0.0 | 0.0 | 12 | 75 | 2.1 |
| v2 | graph neural networks for drug repurposing | 9 | 1.0 | 0.485 | 1.0 | 0.615 | 0.695 | 0.775 | 0.0 | 0.0 | 12 | 85 | 2.1 |
| v3 | graph neural networks for drug repurposing | 6 | 1.0 | 0.524 | 1.0 | 0.611 | 0.695 | 0.784 | 0.0 | 0.0 | 12 | 104 | 3.2 |
| baseline | graph neural networks for drug repurposing | 12 | 0.25 | 0.19 | 1.0 | 0.553 | 0.562 | 0.498 | 0.0 | 0.0 | 1 | 24 | 0.1 |
| v1 | energy-efficient transformer inference | 14 | 1.0 | 0.439 | 1.0 | 0.568 | 0.648 | 0.752 | 0.0 | 0.0 | 12 | 75 | 2.1 |
| v2 | energy-efficient transformer inference | 15 | 1.0 | 0.418 | 1.0 | 0.566 | 0.649 | 0.746 | 0.0 | 0.0 | 12 | 85 | 2.1 |
| v3 | energy-efficient transformer inference | 13 | 1.0 | 0.485 | 1.0 | 0.564 | 0.635 | 0.762 | 0.0 | 0.0 | 12 | 104 | 2.2 |
| baseline | energy-efficient transformer inference | 12 | 0.333 | 0.212 | 1.0 | 0.557 | 0.572 | 0.526 | 0.0 | 0.0 | 1 | 24 | 0.0 |

Metrics: distinct = share surviving near-duplicate folding; diversity = mean pairwise lexical distance; completeness = share with all six fields; quality/best = heuristic judge composite; score = mean of distinct, diversity, completeness, quality; falsifiable = share stating what would refute them; baseline = share naming a baseline to beat. See the module docstring for the head-to-head protocol.
