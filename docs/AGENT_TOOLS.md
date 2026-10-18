# Tools the swarm's agents use

The Novelty Swarm's agents are Python code calling an LLM. They cannot use the
Claude.ai connectors (MCP servers) or skills that a Claude chat session has;
anything they use has to be wired into the app. This page lists what is wired
in, and what could be added.

## Wired in

| Tool | Used by | Needs | Cost |
|---|---|---|---|
| Anthropic web search (`web_search_20250305`, server side) | Literature scout: one request per run finds 2025-2026 papers on the topic | `IDEAGRAPH_PROVIDER=anthropic` and a key. Runs on Anthropic's servers, so it works even where arXiv is blocked | About $0.04 per run (Claude Haiku 4.5 reads the results, $0.01 per search, 2 searches at most) |
| arXiv, Semantic Scholar, OpenAlex (`prior_art.py`) | Literature scout fallback for other providers; prior-art check (Deep preset); scoop watch | Network access to those hosts. Free | Free |
| Offline paper index (`paper_index.py`) | Evidence: nearest papers for each idea, no calls | Nothing. Every paper the scout or a prior-art check finds is added | Free |
| Novelty-review rubric (from the `novelty-review` skill) | Reviewer agent: verdict, nearest competitor, threats with fixes | Built into the prompt | One call per reviewed idea |

What the scout's papers do: the fence agent is told they exist (an idea that
only extends one is "obvious"), the scouts are told to go beyond them, every
idea's "beyond obvious" distance counts them, the grounding agent can name one
as the baseline to beat, and they join the offline index.

## Could be added (needs an account or key you control)

| Connector | What it would add | How to wire it |
|---|---|---|
| alphaXiv | Full-text and embedding search over arXiv, better than title search for "has this been done" | The Messages API MCP connector (`mcp_servers` with the server URL and your token, plus an `mcp_toolset` tool, beta `mcp-client-2025-11-20`) on the scout call |
| Exa or Parallel Search | Web search with page contents, an alternative to Anthropic web search for non-Anthropic providers | Same MCP connector, or their REST API in `_lit_from_web` |
| Patlytics / Solve Intelligence | Patent prior art, for applied topics where the nearest work is a patent | Same MCP connector on the prior-art step |

None of these is needed for the app to work. They are worth adding when a
hosted deployment has budget for a second search provider.
