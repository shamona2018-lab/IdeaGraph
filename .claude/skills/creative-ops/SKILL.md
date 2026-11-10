---
name: creative-ops
description: Apply one named creativity operator (cross-domain analogy, TRIZ contradiction, SCAMPER, constraint inversion, option matrix, revive a failed idea) to a topic or idea and return distinct, concrete ideas. Use for /creative-ops or when the swarm needs a specific creative move.
---

# /creative-ops

Run one creative move on purpose, so ideas differ by construction instead of by luck.

## Input
`operator`, a topic or a parent idea, and `n` (default 3). Optional: the ideas
already in the map, so new ones land somewhere else.

## Operators
| Operator | The move | Must state |
|---|---|---|
| `analogy` | Borrow a mechanism that works in a far domain | the source domain, the mechanism, why it transfers |
| `triz` | Name two things the field trades off and get both | the contradiction, the TRIZ principle used, how both improve |
| `scamper` | Substitute, Combine, Adapt, Modify, Put to other use, Eliminate, Reverse | which letter, what was changed |
| `constraint_inversion` | Take a constraint everyone accepts and flip it (make it free, or make it the goal) | the constraint, what becomes possible |
| `option_matrix` | Cross 2 design axes into a grid and fill the unusual cells | the two axes, the chosen cell, why it is unusual |
| `revive` | Pick an idea that failed or stalled and say what has changed since | the old work (a real paper only), why it failed, what changed, the new attempt |

`scamper`, `option_matrix` and `revive` run in the app's engine through the
IdeaGraph MCP server (`mcp__ideagraph__creative_move`, with `move` set to the
operator); use it so the ideas carry the same fields the app's lineage
learning reads. Apply the other operators by following the table.

The app already has analogy, TRIZ (contradiction), heretic, inversion,
extremum, future-back and others in `novelty_swarm.SKILLS`; this skill adds
SCAMPER, constraint inversion, option matrix and revive, and gives every
operator the same output shape.

## Output (JSON list, one per idea)
```json
[{"title": "...", "operator": "scamper", "move": "Reverse: ...",
  "idea": "two plain sentences", "why_new": "one line",
  "parents": ["title of parent idea, if any"],
  "map_cell": {"method_family": "...", "risk": "low|mid|high", "data_needs": "none|public|new", "domain": "..."}}]
```

## Rules
- The `n` ideas must land in different map cells when the map is given.
- `revive` cites the old work only if a search returned it (`search_papers`); otherwise it says
  "no source found" and is not used.
- Each idea carries its operator and parents so lineage learning can credit them.
