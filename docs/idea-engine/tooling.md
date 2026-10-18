# Step 5 tooling inventory

Checked 2026-10-18. Two kinds of tools matter, and they're easy to mix up:
- **App runtime tools** are what the swarm agents inside IdeaGraph can call when a user runs it (Python code in the repo).
- **Build-time tools** are what Claude sessions working on the repo can use (skills and MCP connectors on your account).

## App runtime (what the agents have)

| Need | What exists | Gap |
|---|---|---|
| Literature search | `prior_art.py` + `tools/arxiv.py`, `semantic_scholar.py`, `openalex.py` (main). PR #21 adds `literature.py` (`LiteratureTool`: 4 sources incl. Crossref, 7-day cache, agents cite [P1]…, no invented refs) | Merge PR #21. PubMed and bioRxiv aren't covered (matters for the medical topics) |
| Web search | Anthropic web search via `claude_provider.py` (used by the literature scout; billed per search, capped at 3 per run as a fallback) | Only works with the Claude provider |
| Offline evidence | `paper_index.py` (50 seed papers + cached hits) | Too small to be relevant (1% relevant in the baseline); keep as a last fallback only |
| Repo / code tools | Experiment code generation and sandbox (`agents/code_generator.py`, `sandbox.py`) in the classic pipeline | Not needed by the swarm |
| Browser testing | Streamlit AppTest (used by tests and `benchmarks/persona_run.py`). Playwright + Chromium are installed in the cloud sandbox | No phone-width screenshot test yet (Phase 1) |
| UI design | Streamlit + custom CSS in `app.py` | No design system or RTL support (Phase 4) |

The Claude API can also reach remote MCP servers directly (the MCP connector in the Messages API), so the app could later call a hosted literature MCP. The ones that need no sign-in are **PubMed** and **bioRxiv**. That would add biomedical coverage without writing new adapters; it's worth trying after PR #21.

## Build-time (Claude sessions on this project)

**Your enabled skills:** novelty, novelty-review, deep-researcher, paper-submission-check, arabic-thesis-docx, bilingual-exam-paper, docx-measured-index, skill-creator, pdf, docx, xlsx, pptx, docs, google-workspace, morning, import-memory.
- `novelty-review` and `novelty` already hold a supervisor-panel novelty rubric; the swarm's reviewer uses the same rubric.
- `deep-researcher` covers web research for competitor work.

**Your connectors:** Google Drive (connected, off in this chat), Notion (sign-in not finished), Kiwi.com, lastminute.com, Turkish Airlines (travel, not relevant).

**Missing for this work (none installed):**

| Connector | Why it helps | Sign-in |
|---|---|---|
| PubMed | Biomedical literature for novelty checks on medical topics | none |
| bioRxiv / medRxiv | Recent preprints in biology and medicine | none |
| alphaXiv | Full-text arXiv search and similarity search | needs an account |
| Consensus | Shows where papers agree or disagree on a claim (useful for gap mining) | needs an account; may be paid |

All of these are free to connect except possibly Consensus. Nothing was installed.

## Skills written (drafts, not wired)

In the repo under `skills/`:
- `novelty-check/SKILL.md`: label an idea Known / Adjacent / New / Unchecked with real sources only.
- `gap-mine/SKILL.md`: claim graph → contradiction gaps, empty map cells, stale threads, each with both sides cited.
- `creative-ops/SKILL.md`: one shared output shape for the operators, adding SCAMPER, constraint inversion, option matrix and "revive a failed idea".

Phase 4 turns them into the swarm agents' prompts and into `.claude/skills/` for Claude sessions.
