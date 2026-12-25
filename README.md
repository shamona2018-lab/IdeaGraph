# IdeaGraph

**Automated research-ideation pipeline.** Generates research ideas with Quality-Diversity (MAP-Elites) coverage of a 7×3 methodology×novelty archive, then refines them through chat-to-optimize, adversarial debate, and visual paper-style abstracts.

Built around a pluggable LLM provider layer (DeepSeek, OpenAI, Groq, Gemini, Azure, Anthropic, Kimi/Moonshot, xAI Grok) with an OpenAI-compatible dispatcher, Streamlit UI, and FastAPI gateway.

---

## Highlights

- **🧠 7×3 QD archive** — Quality-Diversity ideation across (methodology × novelty) cells; coverage typically 40–60% on a $0.05–$0.10 run
- **🔌 8 LLM providers** — DeepSeek, OpenAI, Groq, Gemini, Azure, Anthropic, Kimi (Moonshot), xAI Grok — switchable at runtime via admin dashboard
- **💬 Chat-with-result** — per-result conversational refinement, persistent across sessions, with click-to-jump idea index
- **🎨 Visual abstracts** — paper-figure-style images via FLUX, Google Imagen, Gemini Flash Image, or Veo 3 video clips
- **🎛️ Interactive QD (iQD)** — freeze / prune cells, directed crossover between any two parent ideas under a user constraint
- **🐝 Novelty Swarm** — one click runs 12 specialised idea agents in parallel (analogy, heretic, TRIZ contradiction, inversion, extremum, future-back, failure antibody, counterfactual literature, underserved cohort, null result, composable primitive, stakeholder Pareto), a judge agent scores every idea, near-duplicates fold, the best ideas from different agents are cross-bred, and you get one ranked list with a plain-language *why this is new* per idea. Round 2+ re-allocates budget to the agents that scored best. In the Balanced and Deep presets a **strategist** first maps the topic into distinct angles (each breaks a settled assumption and borrows from a far field) and spreads the agents across them, a **novelty reviewer** gives the top ideas a supervisor-panel review (proceed / revise / stop, nearest competitor, where the novelty really lives, threats with fixes), a **reviser** rewrites them to answer the threats with a falsification criterion and a baseline to beat (kept only if it scores at least as well), and the final list is ordered for variety
- **🔎 Prior-art report** — per-idea list of the nearest *existing* works from arXiv, Semantic Scholar and OpenAlex, with links, similarity and a verdict band (likely published / closely related / distinct / open)
- **🔮 Bayesian Surprise** — information-theoretic novelty (1 − cos(P, P|H)) as a sort mode, distinct from LLM-judge novelty bias
- **⚔️ Debate Fitness** — σ(τ · margin) from T rounds of Proposer vs Critic dialogue per idea
- **💳 Billing** — Stripe Checkout + Customer Portal + admin tier-override panel (4 tiers: free / pro / team / enterprise)
- **🚦 Concurrency safety** — run-scoped release tokens, admin Active Runs panel for stuck-slot recovery
- **🧪 270+ tests** — unit + integration + adversarial-verification workflows

## Run it on your own machine (recommended first step)

Everything runs locally: the app, the database (SQLite in `data/`), and your keys stay on your
computer. Only the LLM provider you configure is called over the network.

```bash
git clone https://github.com/shamona2018-lab/IdeaGraph.git
cd IdeaGraph
./run_local.sh            # macOS / Linux / WSL: creates .venv, installs, starts http://localhost:8510
./run_local.sh --demo     # no API key yet? run with the built-in stand-in model (placeholder ideas)
```

On **Windows**, double-click `run_local.bat` (or run `run_local.bat --demo`). The first start
installs dependencies and takes a few minutes; later starts take seconds.

Then open `.env` (created from `.env.example` on first run) and set your provider:

```bash
IDEAGRAPH_PROVIDER=deepseek          # or openai, groq, gemini, azure, anthropic, kimi, xai
DEEPSEEK_API_KEY=sk-...
```

Restart the launcher and the app uses real ideas instead of demo ones. You can also change the
provider from inside the app under Admin → LLM Provider.

Requirements: Python 3.10 or newer (3.12 is what CI uses), about 3 GB of disk for the
dependencies (the semantic novelty model pulls in PyTorch), and no GPU.

### Manual quick start

```bash
pip install -r requirements.txt
cp .env.example .env                 # set IDEAGRAPH_PROVIDER and the matching API key
IDEAGRAPH_SINGLE_USER=1 streamlit run app.py --server.address 127.0.0.1    # → http://localhost:8510
# Windows: put IDEAGRAPH_SINGLE_USER=1 in .env, then streamlit run app.py --server.address 127.0.0.1

# OR run a one-shot pipeline from CLI:
python main.py --topic "few-shot learning for medical NLP" --budget 0.10 --iterations 3
```

`IDEAGRAPH_SINGLE_USER=1` means only you use this copy: you can choose the AI model, code the AI writes
may run on this computer, and you stay signed in. Leave it out on a server that other people can reach.

## Use it inside Claude, Cursor or VS Code (MCP)

`python mcp_server.py` runs IdeaGraph as an MCP server with six tools:
`generate_ideas`, `check_novelty`, `sharpen_idea`, `search_papers`, `find_gaps` and
`creative_move`. Claude Code picks it up from `.mcp.json`, and the skills in
`.claude/skills/` (`/ideate`, `/novelty-check`, `/sharpen`, `/gap-mine`, `/creative-ops`)
call it. Setup for Claude Desktop and Cursor: [docs/MCP.md](docs/MCP.md).

## Architecture

```
┌─────────────────────────────────────────────────────────────────────┐
│                        IdeaGraph pipeline                           │
└────────────────────────────────────┬────────────────────────────────┘
                                     ▼
                      ┌──────────────────────────┐
                      │   Multi-source corpus    │◄── arXiv / S2 / DOI
                      └──────────────┬───────────┘
                                     ▼
                      ┌──────────────────────────┐
                      │     DAG knowledge graph  │
                      └──────────────┬───────────┘
                                     ▼
                      ┌──────────────────────────┐
                      │    Ideation agents (LLM) │── ←─┐
                      └──────────────┬───────────┘     │
                                     ▼                 │
                      ┌──────────────────────────┐     │ refine loop
                      │ 7×3 MAP-Elites archive   │ ────┘
                      └──────────────┬───────────┘
                                     ▼
                      ┌──────────────────────────┐
                      │  Probe scoring + sort    │
                      └──────────────┬───────────┘
                                     ▼
                      ┌──────────────────────────┐
                      │       Streamlit UI       │
                      └──────────────────────────┘
```

### Provider dispatcher

`claude_provider.py` exposes `get_claude_client()` which returns:
- `ClaudeClient` (Anthropic native `/v1/messages` with prompt caching) for `provider=anthropic`
- `OpenAICompatClient` pointed at each provider's `base_url` + key for the rest

The dispatcher table at [`claude_provider.py:480`](claude_provider.py) maps each provider to its `(api_key, base_url, default_model)`. Add a new provider by extending that table plus the catalog in [`config.py`](config.py).

## Configuration

See [`.env.example`](.env.example) for the complete list. Minimum viable config:

```bash
IDEAGRAPH_PROVIDER=deepseek          # or any of: openai groq gemini azure anthropic kimi xai local
IDEAGRAPH_MODEL=deepseek-chat
DEEPSEEK_API_KEY=sk-...              # provider-specific key
```

## Self-hosting

Run your own copy with your own AI key, or a free local model, and no plan limits. See [`SELF_HOSTING.md`](SELF_HOSTING.md).

## Subscription tiers (optional)

If you want to ship this as a SaaS, set up Stripe (test mode first):

1. Create 3 recurring products at [dashboard.stripe.com/test/products](https://dashboard.stripe.com/test/products): Pro $15/mo, Team $49/mo, Enterprise $299/mo
2. Paste the resulting `price_…` IDs into `.env` (`STRIPE_PRICE_PRO`, etc.)
3. Set `STRIPE_SECRET_KEY=sk_test_...` and `APP_BASE_URL=http://localhost:8510`
4. Restart Streamlit → **Admin → 💳 Billing** confirms connection

The return-flow polling model means no public webhook URL is required for localhost development.

Team and Enterprise users can create personal API keys under **Manage account → 🔑 API keys** and call the REST API (`uvicorn api:app --port 8502`) with `Authorization: Bearer ig_…`. Each API run counts against their monthly runs, then their extra-run credits, and a key only sees its owner's runs. On a public server, set `API_BEARER_TOKEN` (operator access) or `API_ALLOW_ANONYMOUS=0` so tokenless calls are refused.

## Try it with no API key (stand-in LLM)

```bash
python -m tools.stub_llm --port 8099            # local OpenAI-compatible stand-in
IDEAGRAPH_PROVIDER=kimi KIMI_BASE_URL=http://127.0.0.1:8099/v1 KIMI_API_KEY=sk-local-stub \
  IDEAGRAPH_SINGLE_USER=1 streamlit run app.py --server.address 127.0.0.1
```

The stand-in answers every prompt with schema-valid placeholder JSON (every string is tagged
`[stub]`), so the pipeline, the Novelty Lab skills and the Novelty Swarm run end to end offline.
Use it for UI work, demos and CI; the ideas it returns are not research.

You do not even need the command line for a first look: the **🐝 Novelty Swarm** panel detects
when no provider is connected and offers **Demo mode**, which starts the same stand-in model
inside the app. The run is labelled as a demo everywhere it appears.

## Publish online

**What you (the owner) must supply**

- [ ] An LLM provider key (e.g. `DEEPSEEK_API_KEY`) plus `IDEAGRAPH_PROVIDER` / `IDEAGRAPH_MODEL`
- [ ] A hosting account: Fly.io or Render (both have manifests here); any Docker host works
- [ ] `APP_BASE_URL`: the https URL the host gives you, or your own domain (optional)
- [ ] `ADMIN_USER_IDS`: your user id, after you register your account (usually `1`)
- [ ] Optional: Stripe keys (`STRIPE_SECRET_KEY`, `STRIPE_PUBLIC_KEY`, `STRIPE_WEBHOOK_SECRET`,
      `STRIPE_PRICE_PRO/_TEAM/_ENTERPRISE`) for paid plans

**Deploy steps**

```bash
cp .env.example .env                 # fill in the values above
python preflight.py --production     # must end with READY
docker build -t ideagraph:latest .   # optional local test: slim, non-root, healthcheck
docker run --env-file .env -p 8510:8510 ideagraph:latest
```

- **Fly.io** (`fly.toml`): `fly launch --no-deploy --copy-config`, `fly secrets import < .env`,
  `fly volumes create ideagraph_data --size 1`, `fly deploy`. Then
  `fly secrets set APP_BASE_URL=https://<app>.fly.dev`.
- **Render** (`render.yaml`): push to GitHub, then New → Blueprint → pick the repo, fill the
  secret env vars, deploy. Set `APP_BASE_URL` to the Render URL and redeploy.
- **Railway, Heroku, Cloud Run**: deploy the Dockerfile as is. The image listens on the `$PORT`
  the host injects and falls back to 8510. A VPS can use `docker-compose.yml` (the app and the
  REST API, one process each, sharing one SQLite volume; no other service is needed); Streamlit
  Community Cloud runs `app.py` directly with the `.env` values in its Secrets panel.

`preflight.py --production` checks the provider key, the https `APP_BASE_URL`, the admin ids,
that no token or `.env` is committed or copied into the image (`.dockerignore`), that visitors
cannot see tracebacks, that XSRF protection is on, and that run limits are enabled. `--network`
also probes arXiv, Semantic Scholar and OpenAlex. CI runs preflight and the tests on every push.

**Rate limits.** `run_guard.check_run_allowed` gives each signed-in user (or session) `IDEAGRAPH_RUNS_PER_HOUR` expensive runs
per sliding hour (default 30). `IDEAGRAPH_SWARM_RUNS_PER_HOUR` and
`IDEAGRAPH_PIPELINE_RUNS_PER_HOUR` override it per kind; `0` disables the limit. The REST API
has its own limit on starting runs, per key owner (`RL_USER_LIMIT` / `RL_USER_WINDOW`) or per address without a key
(`RL_IP_LIMIT` / `RL_IP_WINDOW`), and a separate one for status and result
reads (`API_READ_LIMIT`, default 240 a minute). Behind a reverse proxy, set `API_TRUST_PROXY=1` so
the app and the API use the address in `X-Forwarded-For`; without it all visitors behind the proxy share
one address. New accounts are capped at `IDEAGRAPH_SIGNUPS_PER_ADDRESS` an hour (default 50) per address and
`IDEAGRAPH_SIGNUPS_PER_HOUR` (default 1000) for the whole server. Counts live in memory, per process.

**Shared servers.** Only admins (`ADMIN_USER_IDS`) choose the AI provider and model. Experiment code
that the AI writes is not run unless you set `IDEAGRAPH_RUN_CODE=1`; it would run as the server's own
user and could read its keys and database. Shared ideas stay off the public front page unless you set
`IDEAGRAPH_PUBLIC_SHOWCASE=1`.

**Error details.** `.streamlit/config.toml` sets `client.showErrorDetails = "none"`, so visitors
see a plain message, never a traceback. Actions wrapped in `run_guard.error_boundary` add an
incident id and a next step; the full traceback goes to the server log (search it for the id). To debug locally, run
`IDEAGRAPH_DEBUG=1 STREAMLIT_CLIENT_SHOW_ERROR_DETAILS=full streamlit run app.py`. Never set
these on the public deployment.

## Benchmark and head-to-head protocol

"As good as Manus or Kimi" is a claim; `benchmarks/novelty_bench.py` turns it into a measurement
anyone can repeat. It scores *any* set of ideas with the same LLM-free metrics (distinctness,
diversity, completeness, heuristic judge quality) and ranks the sets side by side.

```bash
python -m benchmarks.novelty_bench --topics "few-shot learning for medical NLP"     # swarm vs single-agent baseline
python -m benchmarks.novelty_bench --demo --topics "..."                            # same, no key (stand-in model)
python -m benchmarks.novelty_bench --compare swarm=benchmarks/results/swarm_x.json manus=manus.json kimi=kimi.json
```

For the head-to-head, give the other tool the same topic with the prompt printed in the module
docstring, save its JSON, and run `--compare`. A reference run with the stand-in model is in
`benchmarks/results/reference_demo_balanced.md`; it shows the structure (12 agents, folding,
baseline) and is **not** a quality claim, because the stand-in returns placeholder prose. Run it
with a real provider to get the numbers that matter, and commit them next to it.

To measure the strategist / review / revision upgrade against the swarm as first shipped, run the arms
side by side, and with a real key add the blind pairwise judge (an LLM sees both sets in both orders;
a set wins a topic only if it wins both):

```bash
python -m benchmarks.novelty_bench --arms v1,v2,baseline --topics "T1" "T2" "T3"
python -m benchmarks.novelty_bench --arms v1,v2 --pairwise v1 v2 --topics "T1" "T2" "T3"
```

Besides the score, each row reports `falsifiable` (share of ideas stating what result would refute them)
and `baseline` (share naming a baseline to beat), which is what the reviewer and reviser target.

Every swarm result also carries 👍 / 👎 per idea and a run rating; they are stored in
`idea_feedback` so you can measure usefulness with real users after you publish
(`SELECT feedback, COUNT(*) FROM idea_feedback GROUP BY 1`).

## Tests

```bash
pytest tests/                     # full suite (~3-5 minutes)
pytest tests/test_release_callback.py -q   # one focused file
pytest -k "billing" -q            # by keyword
```

Test counts (as of the most recent build):
- ~270 tests covering: payments, account management, chat persistence, idea sorting,
  Bayesian Surprise, debate fitness, interactive iQD, concurrency reset, release-callback
  drift detection, provider dispatch, Grok image provider, billing, Stripe payments

All LLM and HTTP calls are mocked — the suite never hits real APIs.

## Documentation

- [`INTEGRATION_GUIDE.md`](INTEGRATION_GUIDE.md) — how to integrate IdeaGraph as a library
- [`SECURITY.md`](SECURITY.md) — reporting vulnerabilities, threat model
- [`PDF_GUIDE_GENERATION_PROMPT.md`](PDF_GUIDE_GENERATION_PROMPT.md) — the prompt used to generate the user guide

## License

Add your license file here.

## Acknowledgements

Built on the shoulders of: MAP-Elites (Cully et al.), Quality-Diversity literature, the OpenAI Python SDK, Streamlit, FastAPI, NetworkX, and the wider open LLM ecosystem.
