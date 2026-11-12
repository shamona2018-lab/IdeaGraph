---
name: sharpen
description: Take an idea a novelty check called Known or Adjacent and rewrite it so it is clearly different from its closest paper, then check it again. Use for /sharpen or after /novelty-check returns Known or Adjacent.
---

# /sharpen

Move one idea away from the paper it sits next to, and prove it moved.

## Input
An idea (title, hypothesis, method) and, if you have it, the closest papers
from `/novelty-check`. Optional: topic.

## Steps
1. **Check first.** Call `mcp__ideagraph__sharpen_idea` (IdeaGraph MCP server,
   `.mcp.json`) with the idea. It searches arXiv, Semantic Scholar, OpenAlex,
   Crossref and PubMed three ways (title, mechanism, hypothesis), labels the
   idea, and when it is Known or Adjacent rewrites it once and checks the
   rewrite the same way. Without the server, use `/novelty-check` and do
   steps 2–4 by hand.
2. **Name what the closest paper already does.** One line: its mechanism,
   problem, data and test. The rewrite must change at least one of those four.
3. **Make the smallest change.** Keep the goal and the topic. Swap the
   mechanism, the population or problem, the kind of data, or add a test the
   paper never ran. Never make the idea vaguer to escape the search: every
   field still names the variable, the data and the expected result.
4. **Check again and keep only a gain.** Search the rewrite (three queries)
   and label it. Keep it only when the label improved (Known → Adjacent →
   New) or, with the same label, the nearest paper is clearly less similar.
   Unchecked after the rewrite is not a gain.

## Output (JSON)
```json
{"kept": true,
 "before": {"label": "Adjacent", "closest_papers": [{"title": "..."}]},
 "after":  {"label": "New", "closest_papers": [{"title": "..."}]},
 "sharpened": {"title": "...", "hypothesis": "...", "mechanism": "...", "method": "...",
               "falsification_criterion": "..."},
 "difference": "one plain sentence on what is now different from the closest paper"}
```

## Rules
- Cite only papers a search returned.
- If nothing answered, say Unchecked and stop: there is nothing to sharpen against.
