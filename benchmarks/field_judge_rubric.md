# Frozen judge rubric for benchmarks/field_score.py (fixed 2026-12-27; do not edit between rounds)

The judge is not a builder. It sees each item once, without knowing which round or setup produced it.

## Gaps (one verdict per gap id)
- states_gap: true if the sentence, as written, says that something is unknown, unstudied, unresolved or needed
  in research (an open question). False for a finding, a method description, advice to practitioners, the paper's
  own aim, or a sentence the reader cannot understand.
- on_topic: true if the gap is about the test topic (not a neighbouring field reached by a shared word).

## Titles (one verdict per title text)
- problem: names a specific research problem or outcome (not just the topic words).
- method: names how it will be studied (a design, technique, model, analysis or experiment).
- data: names the data, population, site, sample, dataset, instrument or setting.
- on_topic: about the test topic.
- fills_gap: would, if carried out, address the stated gap it was written for.
Each is true/false. Be literal: a vague word ("data", "a method", "settings") does not count.
