# Round six: tools for the agents, IdeaGraph inside other AI apps, one-click start

The goal asked for the highest level in idea generation, swarm agents with
novelty skills, installed skills and MCP, and an app anyone can use. "First in
the domain" and "millions of users" can't be checked from a sandbox, so this
round turns the goal into five upgrades that can, and stops when they ship.

Five paid rounds already showed that more swarm machinery does not beat the
v2 line-up, so this round adds no new swarm layer. It gives the existing
agents a better tool, puts the engine where many more people already work,
and removes the blank-box problem for first-time visitors. No API money was
spent.

## What changed

| Upgrade | Why | Where |
|---|---|---|
| **PubMed as a fifth paper source** for every agent, the novelty labels and the prior-art check | arXiv, Semantic Scholar, OpenAlex and Crossref cover medicine only partly, so a medical or biology idea could read "New" while PubMed holds the paper. Free, no key; NCBI_API_KEY optional | `tools/pubmed.py`, `prior_art._from_pubmed`, `literature.DEFAULT_SOURCES` |
| **IdeaGraph as an MCP server** with five tools: `generate_ideas`, `check_novelty`, `search_papers`, `find_gaps`, `creative_move` | People can use the engine inside Claude Desktop, Claude Code, Cursor or VS Code without opening the web app. This is the widest distribution channel open without hosting | `mcp_server.py`, `.mcp.json`, `docs/MCP.md` |
| **Skills installed** for Claude sessions: `/ideate` (new, the whole method end to end), `/novelty-check`, `/gap-mine`, `/creative-ops` | The drafts under `skills/` were text no code ran. They now live in `.claude/skills/` and call the MCP tools, so a session in this folder runs the same agents and rules as the app | `.claude/skills/*/SKILL.md` |
| **One-click start** on the landing page: three example topics and "🎲 Surprise me" under the topic box | A blank box is where first-time visitors stall. One click now starts sign-up with that topic and the ideas begin right after | `landing.STARTER_TOPICS`, `starter_topics()`, `surprise_topic()` |

## Before and after

| Measure | Before | After | How checked |
|---|---|---|---|
| Paper databases the agents search | 4 | 5 (adds PubMed, about 37M biomedical records) | `tests/test_literature_tool.py` with recorded PubMed records |
| Places people can use the engine | the web app | the web app plus any MCP app (Claude Desktop, Claude Code, Cursor, VS Code) | official MCP Python client (`mcp` 2.3.0) over stdio: handshake, 5 tools listed, `generate_ideas` and `check_novelty` called |
| Novelty skills a Claude session can run | 0 (3 unwired drafts) | 4 | `tests/test_mcp_server.py::test_skill_is_installed_with_front_matter` |
| Clicks for a visitor with no topic to start | must type a topic | 1 | `tests/test_landing_starters.py` (AppTest) |
| 5-persona usability (stand-in model) | 23/25 | 23/25 | `python -m benchmarks.persona_run`, run on main and on this branch |
| Tests | 2471 | 2503 pass | `pytest` |

The persona score did not move, as expected: the two misses are
`sources_on_card` for the PhD student and the professor, and they come from
this sandbox blocking every paper API (cards honestly read Unchecked). Both
of those personas have biomedical topics, so PubMed is the source most likely
to fill their cards on a connected machine. Jargon counts vary by one or two
words between runs because the stand-in model's text varies.

## What is still not proven

- **PubMed live.** The sandbox can't reach NCBI; the adapter is tested against
  records in PubMed's documented formats built from the real top three results
  for one query. First live check: `python mcp_server.py --list-tools`, then
  ask Claude Desktop "check novelty of: GNN drug repurposing for rare diseases"
  on a connected PC, or run `python -m benchmarks.engine_baseline --relabel` (free).
- **Idea quality.** Nothing here changes the ideas themselves; the quality
  levers left are the paid ones listed in round five.

## Next

1. On the owner's PC: connect the MCP server to Claude Desktop (steps in
   `docs/MCP.md`) and run one real `/ideate`. Free with demo mode; real ideas
   use the key in `.env`.
2. List IdeaGraph in public MCP directories once it is hosted, so people find it
   from their AI app.
3. The quality-bar v2 benchmark from round five (about $6, needs the owner's word).
