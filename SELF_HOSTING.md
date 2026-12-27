# Self-hosting IdeaGraph

You can run your own copy of IdeaGraph for free. You bring the AI: either your own key for a hosted provider, or a model running on your own machine. Your copy has no run limits and no locked features.

## 1. Start it

```bash
./run_local.sh            # macOS / Linux
run_local.bat             # Windows
```

The launcher creates `.env` from `.env.example` the first time. Add `--demo` to try it with a stand-in model before you set anything up.

To start it by hand instead:

```bash
pip install -r requirements.txt
cp .env.example .env
IDEAGRAPH_SINGLE_USER=1 streamlit run app.py --server.address 127.0.0.1
```

On Windows, put `IDEAGRAPH_SINGLE_USER=1` in `.env` instead of in front of the command.

`IDEAGRAPH_SINGLE_USER=1` means only you use this copy: you can choose the AI model, code the AI writes may run on this computer, and you stay signed in. Leave it out on a server that other people can reach.

## 2. Turn off plan limits

Add this line to `.env`:

```bash
IDEAGRAPH_ENFORCE_PLANS=0
```

Every feature is then unlocked and runs are unlimited for every account. Without it, plans still apply, but the first account you create (user 1, the admin) is exempt.

## 3. Choose your AI

### Option A: your own provider key

Set the provider and its key in `.env`. For example:

```bash
IDEAGRAPH_PROVIDER=deepseek
IDEAGRAPH_MODEL=deepseek-chat
DEEPSEEK_API_KEY=sk-...
```

`.env.example` lists every supported provider: DeepSeek, OpenAI, Groq, Gemini, Azure, Anthropic, Kimi and xAI. You pay the provider directly for what you use.

For Claude, set `IDEAGRAPH_PROVIDER=anthropic`, `ANTHROPIC_API_KEY`, and `ANTHROPIC_BASE_URL=https://api.anthropic.com`. Pick the model with `IDEAGRAPH_MODEL` or the Claude model menu in the sidebar: `claude-fable-5-1` (Fable 5.1, the most capable, $10/$50 per million tokens), `claude-fable-5`, `claude-opus-4-7`, `claude-sonnet-4-6` (the default, about a third of Fable's price) or `claude-haiku-4-5`. Fable always thinks before it answers, so calls take longer and cost more; `IDEAGRAPH_CLAUDE_EFFORT` (`low`, `medium` by default, `high`, `xhigh`, `max`) sets how hard it thinks.

### Option B: a local model (no key, no cost per run)

Run any OpenAI-compatible model server on your machine. With [Ollama](https://ollama.com):

```bash
OLLAMA_CONTEXT_LENGTH=16384 ollama serve
ollama pull qwen3.5:9b    # in a second terminal
```

On a computer with less than 24 GB of graphics memory, Ollama reads only about 4,000 tokens at a time unless you set the context length, and IdeaGraph's longer prompts would be cut. If you use the Ollama app instead of `ollama serve`, set the context length with the slider in its settings.

Then set in `.env`:

```bash
IDEAGRAPH_PROVIDER=local
IDEAGRAPH_MODEL=qwen3.5:9b
# LOCAL_LLM_BASE_URL=http://localhost:11434/v1   # Ollama's default
```

For LM Studio, set `LOCAL_LLM_BASE_URL=http://localhost:1234/v1` and use the model name it shows. llama.cpp's `llama-server` works the same way. Small local models give rougher ideas than large hosted ones, so try a few.

| Model | Download | Good for |
|---|---|---|
| `qwen3.5:9b` | 6.6 GB | The suggested model |
| `qwen3.5:4b` | 3.3 GB | Computers with 8 GB of memory |
| `hf.co/IFM/Jais-3-7B-GGUF:Q4_K_M` | 5.6 GB | Arabic and English. Not yet tested with IdeaGraph. Needs a recent build of llama.cpp; its makers also list it for Ollama |

All three have the Apache 2.0 license.

What changes with a local model:

- Every run is free, but slower. The swarm runs two agents at a time and waits longer for each one.
- IdeaGraph asks the model not to think first when it needs data or a short answer. If your server doesn't support that, it still works, only slower.
- The gap finder's AI reader is off. In our test on 36 topics a small Qwen (4B) chose no better than the free order, and usually took one to five minutes per topic on a 4-core machine without a graphics card. With a larger model, try `IDEAGRAPH_GAP_JUDGE=on`.

## 4. Check the setup

```bash
python preflight.py
```

This tells you whether your key is set, or whether your local server is reachable and has the model you chose.

## Images and video

Visual abstracts and Veo clips use separate image providers (FLUX, Imagen, Gemini or Grok) and need their own keys. Everything else works without them.

## Optional: several local models together (mixed mode)

Smaller local models can draft titles, and your main model then judges the drafts and writes the final titles. List the drafting models, each as `model@address`:

```
IDEAGRAPH_DRAFT_MODELS=qwen@http://127.0.0.1:8080/v1,jais@http://127.0.0.1:8081/v1
```

In a blind test on 33 gaps (December 2026), Qwen3.5 9B leading drafts from Qwen3.5 4B and Jais 3 3.7B raised the title score from 43.3 to 47.1 out of 55. It took about 42 seconds longer per gap on a 4-core CPU. Mixed mode is off unless this variable is set. For Arabic topics, Jais 3 wrote natural Arabic far more often than Qwen 4B (17 of 18 titles against 4 of 17). See `benchmarks/exp/results/`.
