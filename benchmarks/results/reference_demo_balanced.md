# Novelty benchmark (stand-in model: placeholder text, structure only)

_Generated 2026-10-10 18:45 UTC_

| set | topic | n | distinct | diversity | completeness | quality | best | score | agents_ok | llm_calls | elapsed_s |
|---|---|---|---|---|---|---|---|---|---|---|---|
| swarm | few-shot learning for medical NLP | 5 | 0.8 | 0.516 | 1.0 | 0.501 | 0.618 | 0.704 | 12 | 75 | 2.3 |
| single-agent baseline | few-shot learning for medical NLP | 12 | 0.083 | 0.0 | 1.0 | 0.49 | 0.499 | 0.393 | 1 | 24 | 0.1 |
| swarm | graph neural networks for drug repurposing | 3 | 1.0 | 0.554 | 1.0 | 0.5 | 0.602 | 0.764 | 12 | 73 | 2.1 |
| single-agent baseline | graph neural networks for drug repurposing | 12 | 0.083 | 0.0 | 1.0 | 0.491 | 0.499 | 0.394 | 1 | 24 | 0.1 |
| swarm | energy-efficient transformer inference | 7 | 0.857 | 0.492 | 1.0 | 0.499 | 0.589 | 0.712 | 12 | 75 | 2.1 |
| single-agent baseline | energy-efficient transformer inference | 12 | 0.083 | 0.0 | 1.0 | 0.492 | 0.499 | 0.394 | 1 | 24 | 0.1 |

Metrics: distinct = share surviving near-duplicate folding; diversity = mean pairwise lexical distance; completeness = share with all six fields; quality/best = heuristic judge composite; score = mean of distinct, diversity, completeness, quality. See the module docstring for the head-to-head protocol.
