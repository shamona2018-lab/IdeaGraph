# Novelty agents

One file per agent in the swarm that `novelty_agents.py` runs. The file *is*
the agent: the front matter says where it sits in a round, and the body is
its system prompt. Edit a file to change how an agent thinks; no code change
is needed.

| Agent | Stage | What it does |
|---|---|---|
| Explorer | scout | maps the topic into angles, one off-path idea per angle, revives losing seeds |
| Gap Miner | scout | claims → contradictions / empty cells / stale threads in the papers → ideas |
| Analogist | scout | far-domain analogy and TRIZ contradiction (reuses `analogy_ideation`, `contradiction_ideation`) |
| Contrarian | attack | strongest objection, kill experiment, severity, for every idea |
| Novelty Judge | judge | Known / Adjacent / New against real papers, novelty and surprise |
| Feasibility Judge | judge | feasibility, risk, data needs, cost; places the idea on the map |
| UX Critic | judge | plays a first-time user: plain one-liner, jargon, clarity |
| Method Designer | design | three different method routes for each top idea |
| Synthesizer | synthesize | crosses winners with losing ideas (reuses `genetic_ideation.crossover`) |

Front matter keys: `name`, `title`, `emoji`, `stage`, `description`, `prior`
(one line the agent holds that the others do not), optional `weight` (its
share of the judge panel), `engine` (existing operators it drives),
`max_tokens`, `temperature`.

Shared rule: never invent a reference. Only papers the literature tool
returned in this run may be cited.
