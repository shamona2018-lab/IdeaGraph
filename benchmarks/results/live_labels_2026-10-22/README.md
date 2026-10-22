# Live novelty labels for the top 4 v2 ideas per topic (2026-10-22)

The sandbox cannot reach arXiv, Semantic Scholar, OpenAlex or Crossref, so the app's own
`novelty_check` returns Unchecked there. This check used the Consensus search connector
(semantic search over Semantic Scholar, OpenAlex and PubMed; 10 results per query) on the
same 16 ideas, one query per idea, and the label was assigned by reading the results
against the idea's mechanism: **Known** = the mechanism and setting are already published;
**Adjacent** = the mechanism exists nearby, the idea adds a setting, a design or a twist;
**New** = no close paper, the nearest differs in mechanism. This is a reading of search
results, not the app's lexical rule (`idea_cards.lexical_label`), which labels on title
overlap and would call more of these New.

| topic | rank | idea (short) | label | closest paper |
|---|---|---|---|---|
| early wildfire detection | 1 | Non-detections as signal: aliasing-aware Bayesian ignition-time reconstruction (VIIRS/MODIS) | Adjacent | Haley et al. 2018, Data likelihood of active fires satellite detection and applications to ignition estimation |
| early wildfire detection | 2 | Phenological burn-window prodrome detection for Indigenous fire managers, N. Australian savanna | Adjacent | McKemey et al. 2020, Indigenous knowledge and seasonal calendar inform adaptive savanna burning |
| early wildfire detection | 3 | Percolation-based vegetation connectivity fragmentation for early detection, biome-blocked CV | Adjacent | Duane et al. 2021, Forest connectivity percolation thresholds for fire spread |
| early wildfire detection | 4 | Missing-self spectral detection (NK-cell inhibitory logic): fire as the absence of expected signal | Adjacent | Mercatini et al. 2026, Unsupervised wildfire detection with an autoencoder trained on fire-free MTG-FCI imagery |
| few-shot medical NLP | 1 | Causal-graph scaffolding vs in-context examples for medical counterfactual reasoning, pre-registered | Adjacent | Mumtaz et al. 2026, Grounding healthcare LLMs in a causal knowledge graph (four grounding conditions) |
| few-shot medical NLP | 2 | Joint biosignal-language codebook via contrastive grounding of physiological tokens with clinical text | Known | Schirrmeister et al. 2025, EEG-CLIP; Pham et al. 2024, D-BETA (ECG-text); Avramidis et al. 2025, BioCodec |
| few-shot medical NLP | 3 | Ontological curriculum ordering confers no adaptation-speed advantage over random (null result, 7B) | Adjacent | Zhang et al. 2022, Progressive meta-learning with curriculum |
| few-shot medical NLP | 4 | Factorial support-set selection benchmark testing adversarial dissimilarity | Adjacent | Li et al. 2022, S3AAL support set selection for medical few-shot relation extraction |
| GNN drug repurposing | 1 | GNN repurposing models fail to beat degree-matched random-walk baselines (pre-registered equivalence) | New | Wei et al. 2025, KG-bench (benchmark, no degree-matched null) |
| GNN drug repurposing | 2 | Hyperedge-disjoint evaluation for clinical co-prescription hypergraph models | Adjacent | Abbasi et al. 2024, Drug repurposing using hypergraph embedding; Cui et al. 2026, TraNce |
| GNN drug repurposing | 3 | Temporally gated prescription co-occurrence embeddings as complementary node features | Adjacent | Zhang et al. 2024, Drug recommendation via heterogeneous graph representation learning in EHR networks |
| GNN drug repurposing | 4 | Censored-edge dynamic GNN: survival-analysis debiasing of interaction timestamps | New | MacLean 2021 (degree and literature bias, no survival treatment); Abo-Dahab et al. 2026 (strict temporal split) |
| SLM tutoring | 1 | Error-topology tutoring: SLMs trained on FMEA-structured misconception fault trees (AP Calculus) | Adjacent | Liu et al. 2026, Misconception acquisition dynamics in LLMs; Ross et al. 2025, MISTAKE |
| SLM tutoring | 2 | Productive struggle vs knowledge gap via multimodal biosignal dynamics, foundational dataset | Adjacent | Kong et al. 2025, Real-time cognitive and emotional state tracking in ITS; Alqahtani et al. 2021 |
| SLM tutoring | 3 | Dialectical micro-tutor ensembles with adversarial framing conflicts | Known | Sadhu et al. 2025, Hierarchical pedagogical oversight (adversarial multi-agent tutoring); Masłowski et al. 2026, Heterogeneous debate engine |
| SLM tutoring | 4 | Holographic student vectors: local 512-d activation steering matches server-side personalization | Known | Lee et al. 2026, Tutor-persona steering vectors via preference optimization; Zhao et al. 2025, SteerX |

Totals: Known 3, Adjacent 11, New 2 of 16. Verified-new share 12.5%; not-already-known share 81%.

What this says about the engine: v2's top ideas are mostly real recombinations one step from
the literature (Adjacent), which is what the blind judges also saw ("novel framing, incremental
mechanism"). The two New ideas are both pre-registered null or debiasing designs, which the judge
praised across rounds. The three Known ideas are all 2025-2026 work the model could not have seen,
so a live search on the card would have caught them; this is the strongest argument for running
the paper check live on a connected machine.
