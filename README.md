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
- **🐝 Novelty Swarm** — one click runs 12 specialised idea agents in parallel (analogy, heretic, TRIZ contradiction, inversion, extremum, future-back, failure antibody, counterfactual literature, underserved cohort, null result, composable primitive, stakeholder Pareto), a judge agent scores every idea, near-duplicates fold, the best ideas from different agents are cross-bred, and you get one ranked list with a plain-language *why this is new* per idea. Round 2+ re-allocates budget to the agents that scored best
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
streamlit run app.py                 # → http://localhost:8510

# OR run a one-shot pipeline from CLI:
python main.py --topic "few-shot learning for medical NLP" --budget 0.10 --iterations 3
```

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
IDEAGRAPH_PROVIDER=deepseek          # or any of: openai groq gemini azure anthropic kimi xai
IDEAGRAPH_MODEL=deepseek-chat
DEEPSEEK_API_KEY=sk-...              # provider-specific key
```

## Subscription tiers (optional)

If you want to ship this as a SaaS, set up Stripe (test mode first):

1. Create 3 recurring products at [dashboard.stripe.com/test/products](https://dashboard.stripe.com/test/products): Pro $15/mo, Team $49/mo, Enterprise $299/mo
2. Paste the resulting `price_…` IDs into `.env` (`STRIPE_PRICE_PRO`, etc.)
3. Set `STRIPE_SECRET_KEY=sk_test_...` and `APP_BASE_URL=http://localhost:8510`
4. Restart Streamlit → **Admin → 💳 Billing** confirms connection

The return-flow polling model means no public webhook URL is required for localhost development.

## Try it with no API key (stand-in LLM)

```bash
python -m tools.stub_llm --port 8099            # local OpenAI-compatible stand-in
IDEAGRAPH_PROVIDER=kimi KIMI_BASE_URL=http://127.0.0.1:8099/v1 KIMI_API_KEY=sk-local-stub \
  streamlit run app.py
```

The stand-in answers every prompt with schema-valid placeholder JSON (every string is tagged
`[stub]`), so the pipeline, the Novelty Lab skills and the Novelty Swarm run end to end offline.
Use it for UI work, demos and CI; the ideas it returns are not research.

You do not even need the command line for a first look: the **🐝 Novelty Swarm** panel detects
when no provider is connected and offers **Demo mode**, which starts the same stand-in model
inside the app. The run is labelled as a demo everywhere it appears.

## Publish online

```bash
python preflight.py --production     # readiness check: provider key, public URL, admin, secrets, DB
docker build -t ideagraph:latest .   # slim non-root image with healthcheck
docker run --env-file .env -p 8510:8510 ideagraph:latest
```

Before going public, make sure `preflight.py --production` reports READY. It checks that a real
LLM key is set, that `APP_BASE_URL` is your https domain (share links and Stripe return URLs
depend on it), that `ADMIN_USER_IDS` names your account, and that no token or `.env` file is
committed. `--network` additionally probes arXiv, Semantic Scholar and OpenAlex, which the
prior-art report needs. CI (`.github/workflows/ci.yml`) runs the same preflight plus the test
suite on every push.

Hosting that works without changes: any Docker host. Two manifests are included:

- **Fly.io** — `fly.toml`: `fly launch --no-deploy --copy-config`, `fly secrets import < .env`,
  `fly volumes create ideagraph_data --size 1`, `fly deploy`.
- **Render** — `render.yaml`: New → Blueprint → pick the repo, fill the secret env vars, deploy.

Railway, a VPS with `docker-compose.yml`, or Streamlit Community Cloud (runs `app.py` directly;
put the `.env` values into its Secrets panel) also work. Whichever host you pick, set
`APP_BASE_URL` to the https URL it gives you.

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
