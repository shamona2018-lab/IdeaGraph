# IdeaGraph idea engine: map, competitors, ranked plan

Step 1 of the "best-in-class idea engine" goal. No code was changed. Read against `main` at `dd29dd8` plus open draft PR #21 (literature tool). Date: 2026-10-18.

## 1. The pipeline today

IdeaGraph has two engines. Most users only meet the second one.

| Stage | Classic pipeline (`pipeline.py`, `pipeline_v2.py`) | Novelty Swarm (`novelty_swarm.py`, the default) |
|---|---|---|
| Input | Topic box (`app.py` ~2080), optional seed papers | Same box; landing page "first idea" button (PR #20) runs the Quick preset |
| Context | Knowledge DAG of papers (`agents/knowledge_architect.py`) | Strategist splits the topic into angles; PR #21 adds live papers (arXiv, Semantic Scholar, OpenAlex, Crossref, 7-day cache) handed to agents as [P1], [P2] |
| Generation | `IdeationAgent` fills a 7×3 MAP-Elites grid (`models/archive.py`: 7 method types × 3 novelty levels) | 12 operator agents in parallel: analogy, heretic, inversion, extremum, future-back, failure antibody, TRIZ contradiction, counterfactual literature, underserved cohort, null result, composable primitive, stakeholder Pareto. Cross-breeds of top ideas |
| Scoring | `ExecutionCritic` probe + Pareto replacement per cell | One LLM judge (novelty, feasibility, impact, clarity, rigor), optional critic, review and revision of top 3, optional fence / tournament / evolution (off in Balanced since benchmarks #19, #20) |
| Selection | Best idea per grid cell | Composite score, dedupe, diversity-aware ordering (MMR) |
| Novelty check | `prior_art.py`: top hits from 3 sources, verdict bands (published / close / related / distinct), off by default in Balanced | Same, plus offline nearest-paper evidence (`paper_index.py`) |
| Learning | `CrossRunMemory` | `swarm_ledger.py`: per-agent track record and 👍/👎 votes steer the next run's budget |
| Output | Ranked list, grid view, exports (MD, HTML, PDF, LaTeX, BibTeX, Notion), share link with dated prior-art report, experiments and paper drafts | Ranked cards with a "why novel" paragraph, same exports and share |

**What already covers the goal:** a QD grid (classic path only), TRIZ and analogy operators, an adversarial critic, a tournament, operator-level learning, prior-art verdicts, share and export, simulated personas (`simulated_users.py`), a blind benchmark (`benchmarks/novelty_bench.py`).

**What is missing:** the default engine returns a list, not a map. No claim or contradiction graph from real papers. No method routes per idea. Novelty labels are not run before display by default. Judging is one model with one taste. Lineage learns per agent, not per operator and parent, and does not count saves or shares. English only. No guided vs power mode. Real-model Quick run is about 94 s, above the 60 s target.

## 2. The five strongest competitors

| Tool | Who it serves | What it does better than us today |
|---|---|---|
| **Google Co-Scientist / Gemini for Science** (public May 2026) | Researchers | Hours of multi-agent generate, debate and evolve with heavy compute; strong brand and lab validations |
| **Elicit** | Researchers | Huge paper index, sentence-level citations, systematic-review extraction tables. Users trust its references |
| **ChatGPT Deep Research** (and Manus, Kimi as agent products) | Everyone | Already in people's hands, no sign-up, long cited web reports, any language including Arabic |
| **Consensus / Undermind** | Researchers, students | Answer "has this been done?" fast; Consensus shows how papers agree or disagree on a claim, which is close to our gap-mining idea |
| **Miro AI / Whimsical / mind-map tools** | Founders, product teams, students | Visual canvas, real-time collaboration, templates, instant mind maps, mobile apps |

Where we can win: none of them returns a *map of distinct options* with each idea labelled Known / Adjacent / New against real papers, plus method routes and a first experiment. That combination is the product.

## 3. Ranked upgrades

Score = (impact × novelty) / effort, each 1–5. Effort 1 ≈ a day, 5 ≈ two weeks.

| # | Upgrade | I | N | E | Score | Builds on |
|---|---|---|---|---|---|---|
| 1 | **Method routes**: 3 routes per top idea with trade-offs, data needed, main risk, first experiment (Method Designer agent) | 4 | 3 | 1 | 12.0 | new call on top-k only |
| 2 | **Plain card**: one-line "why this is new", plain language first, details on demand, one-click save / export / share card | 4 | 2 | 1 | 8.0 | `sharing.py`, `export.py` |
| 3 | **Known / Adjacent / New before display**, with sources, "Unchecked" when offline, never an invented reference (only papers the tool returned) | 5 | 3 | 2 | 7.5 | `prior_art.py`, PR #21 `literature.py` |
| 4 | **Idea map (QD archive in the swarm)**: axes method family × risk × data needs, domain by clustering; scouts aimed at empty cells; losing ideas kept as seeds | 5 | 4 | 3 | 6.7 | `models/archive.py` |
| 5 | **Gap mining**: extract claims from fetched abstracts, find contradicting pairs and empty cells, feed a Gap Miner agent; every gap cites both sides | 5 | 5 | 4 | 6.3 | PR #21 papers |
| 6 | **Judge panel with different priors** (novelty-seeker, feasibility skeptic, domain expert, outsider); reward surprise and disagreement, not the average | 3 | 4 | 2 | 6.0 | position-balanced judge (#20) |
| 7 | **Lineage learning**: record operator and parents for each idea; saves, shares and exports count as "kept"; calibrate operator budgets on that | 3 | 4 | 2 | 6.0 | `swarm_ledger.py` |
| 8 | **Faster first idea**: stream cards as they land, cheap model for scouts; target first card < 20 s, map < 60 s | 5 | 2 | 2 | 5.0 | Quick preset |
| 9 | **New operators**: SCAMPER, constraint inversion, option matrix, "revive a failed idea with what changed since" (uses paper dates) | 3 | 3 | 2 | 4.5 | skill registry |
| 10 | **Agent skill files** for the 9 roles (Explorer, Gap Miner, Analogist, Contrarian, Novelty Judge, Feasibility Judge, Method Designer, Synthesizer, UX Critic), plus repo skills `/novelty-check`, `/gap-mine`, `/creative-ops` | 3 | 2 | 2 | 3.0 | mostly maps onto existing agents |
| 11 | **Arabic + English, guided vs power mode**: RTL layout, translated landing, run flow and cards; ideas generated in the user's language | 4 | 2 | 3 | 2.7 | `app.py` strings |

Not proposed: rebuilding the swarm orchestration again. Benchmarks #19 and #20 showed the plain v2 swarm beat heavier versions. The map (#4), gap mining (#5) and judge panel (#6) are the new hypotheses, and each ships as a benchmark arm against v2 before it becomes a default.

## 4. Phases and measurement

- **Phase 0, baseline (free):** add four metrics to `novelty_bench`: verified novelty rate (share labelled New with a checked source), archive coverage (filled cells / cells), time to first idea, and a 5-persona usability run (PhD student, professor, founder, product manager, high-school student; Arabic for one). Record today's numbers in demo mode.
- **Phase 1, quick wins:** upgrades 1, 2, 3, 8.
- **Phase 2, the map:** 4, 6, 7, 9, each as a benchmark arm.
- **Phase 3, gap mining:** 5.
- **Phase 4, reach:** 11, 10, UX Critic run on every release.
- Each phase: its own PR, tests green, a short "what changed and why" note, before/after numbers.
- **Final report:** what is best-in-class, what still lags, next three upgrades.

## 5. What needs your word

- **Money:** a real-model before/after benchmark costs about $15–25 per round on your Claude key (past rounds were $17). Demo-mode metrics are free. I will ask before each paid run, and you would need to re-post a key (the old one should be revoked).
- **PR #21** (literature tool) is the base for upgrades 3 and 5. Default: I build on it; merging it first keeps the stack simple.
- **Limits:** the cloud sandbox blocks arXiv, Semantic Scholar and OpenAlex, so live checks are tested with recorded responses here and run live on your PC. "Number one" and "millions of users" are not things a test can show; the four metrics above are what I will report.
