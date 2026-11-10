---
name: gap-mine
description: Find research or product gaps from real papers by building a small claim graph, spotting claims that contradict each other, and listing empty cells in the idea map. Use for /gap-mine or when a topic needs gaps before ideas.
---

# /gap-mine

Turn a topic and its papers into a short list of gaps, each backed by sources.

## Input
A topic, and either a list of papers (title, abstract, year, url) or permission
to search for 20–40 of them with the literature tool.

## Steps
1. **Collect papers.** Call `find_gaps` on the IdeaGraph MCP server
   (`mcp__ideagraph__find_gaps`) for a first pass: it searches five paper
   databases and returns contradiction and empty-cell gaps with their papers.
   Then widen with `search_papers` (2–3 more queries) or a literature connector.
   Prefer recent (last 5 years) plus the 5 most cited. Keep the source and URL
   of each.
2. **Extract claims.** For each abstract, 1–3 claims in the form
   *subject → effect → object, under condition* (e.g. "data augmentation →
   improves → F1, in low-resource clinical NER"). Keep the paper id on each.
3. **Link claims.** Group claims about the same subject and object. Mark each
   pair as *agrees*, *contradicts* (opposite effect, or same effect with
   opposite sign), or *conditions differ*.
4. **Find gaps of three kinds.**
   - **Contradiction gap:** two papers disagree. The gap is the experiment that
     would settle it, usually by varying the condition that differs.
   - **Empty cell:** in the idea map (method family × risk × data needs ×
     domain), a cell no paper covers while its neighbours are busy.
   - **Stale thread:** a claim last tested years ago whose enabling conditions
     have changed (new data, cheaper compute, new tools). Say what changed.
5. **Rank** by how many papers the gap touches, how recent they are, and how
   cheap the deciding experiment is.

## Output (JSON list)
```json
[{"kind": "contradiction|empty_cell|stale_thread",
  "gap": "one plain sentence",
  "evidence": [{"claim": "...", "paper": "P3", "url": "..."}, {"claim": "...", "paper": "P7", "url": "..."}],
  "deciding_experiment": "one sentence",
  "map_cell": {"method_family": "...", "risk": "low|mid|high", "data_needs": "none|public|new", "domain": "..."}}]
```

## Rules
- Every contradiction cites both sides. A gap with no paper behind it is labelled
  "hypothesised", never presented as found.
- Use only papers from the input or from a search in this run.
- Plain language first: the gap sentence must make sense to a first-year student.
