# Use IdeaGraph inside Claude, Cursor and other AI apps (MCP)

IdeaGraph runs as an MCP server, so you can ask for ideas, novelty checks and
research gaps from the AI app you already use, without opening the web app.

## Tools

| Tool | What it does | Needs an AI key? |
|---|---|---|
| `generate_ideas` | Runs the idea swarm (Quick, Balanced or Deep) on a topic. Each top idea comes back with a Known / Adjacent / New label against real papers, the closest paper, and ways to carry it out | Yes for real ideas; without one it runs the stand-in model and says `"demo": true` |
| `check_novelty` | Searches arXiv, Semantic Scholar, OpenAlex, Crossref and PubMed and labels one idea Known, Adjacent, New or Unchecked. Cites only papers the search returned | No (a key lets the AI refine the label with one short call) |
| `sharpen_idea` | Checks one idea; when it is Known or Adjacent, rewrites it so it is clearly different from its closest paper, searches and labels the rewrite again, and says whether it moved away from the literature | Yes |
| `search_papers` | The same five-database paper search on its own | No |
| `find_gaps` | The app's gap finder: gaps that authors state in real papers (quoted word for word), findings that contradict each other, and method-by-domain combinations not reported in the papers read, each with its papers, its status and any later paper that may address it | No (with `use_model: true` and a key, each stated gap also gets titles, each with its closest papers. `Not compared` means the papers were found but not read against the title; set `IDEAGRAPH_TITLE_CHECK=on` to have the model read them) |
| `sample_size` | Protocol Studio's sample-size engine: survey, cohort, two-arm or cluster trial, before-after; yes/no or numeric outcome; returns the number with its formula, inputs, steps and textbook source | No |
| `verify_references` | Checks every DOI in a text against OpenAlex: real record or not, and retracted or not | No |
| `creative_move` | One creativity method on a topic: SCAMPER, an option matrix, or reviving an idea the field dropped | Yes for real ideas |

Each gap from `find_gaps` has `kind` (`stated`, `contradiction` or `empty_cell`),
`statement`, `question`, `score`, `sources`, `caveat`, `status` (`open`, or
`background` when the paper itself may fill part of it), `less_certain`,
`later_work` (a later paper to read first, or null), `later_work_checked`,
`cited_by`, `titles`, and `ai_reader_reason` when a model explained its choice.

"Unchecked" means no paper database answered (offline or blocked). It never means new.

## Set it up

You need the IdeaGraph folder and its Python environment (the same one
`run_local.bat` / `run_local.sh` uses). Put your AI key in `.env` as for the
web app; for Claude also set `ANTHROPIC_BASE_URL=https://api.anthropic.com`.

**Claude Code** (in this folder): the repo's `.mcp.json` registers the server.
Start Claude Code here and approve the `ideagraph` server when asked. The
skills in `.claude/skills/` (`/ideate`, `/novelty-check`, `/gap-mine`,
`/creative-ops`) call these tools.

**Claude Desktop**: Settings → Developer → Edit config, then add (Windows paths shown):

```json
{
  "mcpServers": {
    "ideagraph": {
      "command": "D:\\Claude\\IdeaGraph\\.venv\\Scripts\\python.exe",
      "args": ["D:\\Claude\\IdeaGraph\\mcp_server.py"]
    }
  }
}
```

Use the python inside the IdeaGraph environment, so the packages are found.
Restart Claude Desktop; the tools appear under the connector icon.

**Cursor / VS Code**: add the same `command` and `args` as an MCP server of type `stdio`.

Check it works without any client:

```
python mcp_server.py --list-tools
```

## Notes

- Paper searches are cached for 7 days (`data/cache/literature`), so asking
  twice costs nothing.
- `generate_ideas` with `effort: "balanced"` or `"deep"` makes many AI calls on
  your key (Balanced costs about $1.30 a topic on Sonnet 4.6 in our
  benchmarks). Quick is the cheap default.
- Plan limits of the web app do not apply here: the server runs on your own
  machine with your own key.
