---
name: novelty-check
description: Label a research or product idea Known, Adjacent or New against real literature, citing only papers a search returned. Use for /novelty-check or before an idea is shown as new.
---

# /novelty-check

Decide how new one idea is, and show the evidence.

## Input
An idea with at least a title and a one-paragraph method. Optional: topic, field, year cut-off.

## Steps
1. **Write 2–3 queries.** One from the title, one from the core mechanism
   ("X applied to Y via Z"), one from the claimed outcome. Drop filler words.
2. **Search real sources.** First choice: the `check_novelty` tool of the
   IdeaGraph MCP server (`mcp__ideagraph__check_novelty`, registered in
   `.mcp.json`). It searches arXiv, Semantic Scholar, OpenAlex, Crossref and
   PubMed in one call and returns a first label. Run `search_papers` for the
   other 1–2 queries. Also use any literature connector the session has
   (PubMed, alphaXiv, Consensus) for a second opinion, and web search last.
   Without the MCP server, call `literature.LiteratureTool().search_with_status()`
   from Python. Record which sources answered and which were down.
3. **Compare.** For the 5 closest hits, say in one line each what they share
   with the idea and what they lack. Use the abstract, not the title alone.
4. **Label.**
   - **Known**: a hit does the same thing on the same problem (similarity ≥ 0.70,
     or a human-readable match on mechanism + problem).
   - **Adjacent**: hits share the mechanism or the problem but not both
     (0.50–0.70), or the idea is a clear combination of two cited works.
   - **New**: nothing close in the top results of at least one answering source.
   - **Unchecked**: no source answered. Never report "New" in that case.
5. **Write the card line.** One plain sentence: "New: no paper found that uses
   X for Y; closest is [P1], which does X for Z."

## Output (JSON)
```json
{"label": "Known|Adjacent|New|Unchecked",
 "why": "one sentence",
 "closest": [{"title": "...", "year": 2025, "url": "...", "source": "openalex", "overlap": "..."}],
 "sources_answered": ["arxiv", "openalex"], "sources_down": {"semantic_scholar": "timeout"},
 "queries": ["..."], "checked_on": "YYYY-MM-DD"}
```

## Rules
- Cite only papers returned by a search in this run, with their real URL. No
  reference from memory.
- "New" means "not found in these sources today", and the card says so.
- A Known label is useful, not a failure: link the paper so the user can build on it.
- Known or Adjacent and the user wants a way forward: run `/sharpen` (MCP `sharpen_idea`).
