# IdeaGraph skills (drafts)

Draft skill files for the idea-engine plan (Step 5). They are text only: no
code reads them yet. Phase 4 of the plan wires them in two ways:

1. as Claude Code skills a developer or a Claude session can run on this repo
   (copy a folder to `.claude/skills/`), and
2. as the system prompts of the swarm agents that share their job, so the
   rules live in one place.

| Skill | What it does | Agent role it backs |
|---|---|---|
| `novelty-check/` | Label an idea Known / Adjacent / New against real papers, with sources | Novelty Judge |
| `gap-mine/` | Find gaps from claims that contradict each other and from empty cells in the idea map | Gap Miner |
| `creative-ops/` | Apply one named creativity operator (analogy, TRIZ, SCAMPER, constraint inversion, option matrix, revive a failed idea) | Explorer, Analogist, Contrarian |

Rule shared by all three: never invent a reference. A paper may be cited only
if a search tool returned it in this session.
