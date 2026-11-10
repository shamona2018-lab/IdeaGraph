# IdeaGraph skills

Two kinds of skill live in this repo.

1. **Claude Code skills** in `.claude/skills/` (installed: a Claude session
   started in this folder can run them). They call the IdeaGraph MCP server
   (`mcp_server.py`, registered in `.mcp.json`; see `docs/MCP.md`).
2. **Agent prompts** in `skills/agents/`: the system prompts of the app's
   named novelty agents (`novelty_agents.py` reads them).

| Skill | What it does | Tools it calls | Agent role it backs |
|---|---|---|---|
| `/ideate` | The whole method: gaps, ideas, creative moves, novelty check, top 5 | all five | Synthesizer |
| `/novelty-check` | Label an idea Known / Adjacent / New against real papers, with sources | `check_novelty`, `search_papers` | Novelty Judge |
| `/gap-mine` | Gaps from claims that contradict each other and from empty cells in the idea map | `find_gaps`, `search_papers` | Gap Miner |
| `/creative-ops` | Apply one named creativity operator (analogy, TRIZ, SCAMPER, constraint inversion, option matrix, revive a failed idea) | `creative_move` | Explorer, Analogist, Contrarian |

Rule shared by all of them: never invent a reference. A paper may be cited
only if a search tool returned it in this session.
