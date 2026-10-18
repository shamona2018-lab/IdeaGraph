# Tools the swarm's agents use

The Novelty Swarm's agents are Python code calling an LLM. They cannot use the
Claude.ai connectors (MCP servers) or skills that a Claude chat session has;
anything they use has to be wired into the app. This page lists what is wired
in, and what could be added.

## Wired in

| Tool | Used by | Needs | Cost |
|---|---|---|---|
| **Literature tool** (`literature.py`): arXiv, Semantic Scholar, OpenAlex and Crossref searched in parallel, deduplicated, cached on disk for 7 days | Scouts (each looks up its own angle before writing), the adversarial critic and the novelty reviewer (they get the papers as [P1], [P2] … and must cite one instead of naming work from memory; the reviewer may ask for one more search), the reviser and grounding agent (the baseline to beat is a real paper when one fits), and every top idea's "Nearest real papers" list | Network access to those hosts. Free, no key. When all four are unreachable a run spends at most 3 Anthropic web searches, then answers from the offline index, and every paper says how it was found | Free. No extra AI call unless the reviewer asks for a second search; web fallback about $0.02 a search |
| Anthropic web search (`web_search_20250305`, server side) | Literature scout: one request per run finds 2025-2026 papers on the topic | `IDEAGRAPH_PROVIDER=anthropic` and a key. Runs on Anthropic's servers, so it works even where arXiv is blocked | About $0.04 per run (Claude Haiku 4.5 reads the results, $0.01 per search, 2 searches at most) |
| arXiv, Semantic Scholar, OpenAlex, Crossref (`prior_art.py`) | Literature scout fallback for other providers; prior-art check (Deep preset); scoop watch | Network access to those hosts. Free | Free |
| Offline paper index (`paper_index.py`) | Evidence: nearest papers for each idea, no calls | Nothing. Every paper the scout or a prior-art check finds is added | Free |
| Novelty-review rubric (from the `novelty-review` skill) | Reviewer agent: verdict, nearest competitor, threats with fixes | Built into the prompt | One call per reviewed idea |

What the scout's papers do: the fence agent is told they exist (an idea that
only extends one is "obvious"), the scouts are told to go beyond them, every
idea's "beyond obvious" distance counts them, the grounding agent can name one
as the baseline to beat, and they join the offline index.

### How an agent calls it

`literature.call_with_literature()` is plain JSON, so it works with every
provider. The agent's prompt ends with the papers found for its seed query:

```
[P1] Self-RAG: Learning to Retrieve, Generate, and Critique through Self-Reflection (2023, arXiv cs.CL)
     We introduce Self-Reflective Retrieval-Augmented Generation …
[P2] …
If none of them is close enough and you need another search first, reply with ONLY
{"search": "<a precise keyword query>"} (once); otherwise answer now.
```

A `{"search": …}` reply runs that search and asks again with the new papers
first. In the answer, `[P2]` is resolved to the paper (title, year, link)
and the text shown to people names the paper instead of the marker. The
run's "Searches the agents ran" panel lists every query, who asked, and
whether it was answered live, from the cache, by web search or offline.

## Could be added (needs an account or key you control)

| Connector | What it would add | How to wire it |
|---|---|---|
| Parallel Search, SciSpace (no sign-in needed) | Web or paper search with page contents as a second opinion when the free APIs miss a paper | Same MCP connector on the reviewer call; both are authless MCP servers |
| alphaXiv | Full-text and embedding search over arXiv, better than title search for "has this been done" | The Messages API MCP connector (`mcp_servers` with the server URL and your token, plus an `mcp_toolset` tool, beta `mcp-client-2025-11-20`) on the scout call |
| Exa or Parallel Search | Web search with page contents, an alternative to Anthropic web search for non-Anthropic providers | Same MCP connector, or their REST API in `_lit_from_web` |
| Patlytics / Solve Intelligence | Patent prior art, for applied topics where the nearest work is a patent | Same MCP connector on the prior-art step |

None of these is needed for the app to work. They are worth adding when a
hosted deployment has budget for a second search provider.
