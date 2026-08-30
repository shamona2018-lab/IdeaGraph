# Master's Thesis Idea Catalogue — Agentic AI & LLMs

**Compiled:** 2026-08-29 · **Scope:** MSc thesis, faculty of computer science
**Method:** two literature sweeps (Aug 2026) + gap extraction, cross-checked against the
closest published prior work for each candidate. Wave 1 (T1–T12) covered ideation, memory,
evaluation, safety and efficiency; wave 2 (T13–T17) covered computer-use agents, agent
protocols, verification, adaptive compute and synthetic training data. The verification log
in §2.13 records the due-diligence pass run on the wave-1 recommendations.

---

## 0. Honesty contract for this document

- Paper details below come from **search-result summaries and abstracts**, not from full
  texts: this environment's egress proxy blocks `arxiv.org` and `export.arxiv.org`, so no
  PDF was read end-to-end. Every citation is a **lead to verify**, not a verified claim.
- Before committing to any idea, run the due-diligence protocol in §4. Gaps close fast;
  several of the ideas below were *already narrowed* by 2026 papers found during this sweep,
  and that is recorded honestly per idea under **Closest prior work / your delta**.
- "Novelty" here means *defensible thesis novelty*: a contribution a committee will accept as
  new, not a claim that nobody has ever thought about the topic.

---

## 1. Where the field actually is (August 2026)

Five shifts define the current research frontier, and each one opens thesis-sized problems:

1. **From "can agents work" to "can we measure agents."** Benchmark auditing found ~32.7%
   solution leakage in prominent agent benchmarks, and a review of 445 benchmark papers
   (2018–2024) found only **16%** used uncertainty estimates or statistical tests. Measurement
   is now a first-class research area, not plumbing.
2. **Multi-agent systems fail structurally, not randomly.** MAST (Cemri et al., NeurIPS 2025)
   annotated 1,600+ traces across 7 frameworks: 14 failure modes, 41–86.7% failure rates,
   split across specification/design (41.8%), inter-agent misalignment (36.9%) and
   verification (21.3%).
3. **Memory is an architectural component with its own benchmark suite** (LoCoMo,
   LongMemEval, MemoryArena, AMA-Bench) — and its own unsolved safety problem: *learned
   forgetting can delete safety-critical information*.
4. **Security defenses are winning against fixed attacks and untested against adaptive ones.**
   CaMeL, FIDES, Progent, RTBAS report near-elimination of AgentDojo attacks — but the attacks
   were fixed *before the defenses existed*. There is still no standardized defense-aware
   adaptive protocol.
5. **Cost and energy are becoming reportable quantities.** Agentic workflows measured at ~4.9×
   the energy of linear ones on identical goals with *zero* retries; failed attempts consumed
   26.9% of agentic energy in one study. EU AI Act full enforcement (Aug 2026) and per-system
   energy KPIs make this a regulated measurement problem, not just an engineering nicety.

**Your local advantage.** This repository (IdeaGraph) is an automated research-ideation
pipeline with a 7×3 MAP-Elites quality-diversity archive, Bayesian-surprise novelty, debate
fitness, an 8-provider LLM layer, and — critically — a real evaluation harness (`evaluation/`)
with canonical metric definitions (RAS, DI, NFT), a blind judge panel, Welch non-inferiority
TOST, Clopper–Pearson CIs and an ICC uncertainty script. Ideas T1, T2, T3 and T8 can reuse
that harness directly, which is worth roughly a semester of build time.

---

## 2. The ideas

Each entry: **Gap → RQ → Approach → Evaluation → Closest prior work / your delta → Risks →
Feasibility.** Feasibility assumes one student, 6 months, modest API budget and one GPU.

### Cluster A — Research ideation & AI-scientist agents
*(highest leverage given this repo)*

---

#### T1. Operators that **expand** the quality–novelty frontier, not just steer along it

**Gap.** Heuresis (arXiv 2606.25198) ran 3,222 scored runs over six search strategies
(greedy, MAP-Elites, Go-Explore, Islands, Curiosity, Omni) across LLM pretraining, on-policy
RL and unlearning, and concluded: current search and QD strategies *steer where ideas land on
the quality/diversity/novelty axes but **do not expand the quality–novelty frontier***. They
name closing that gap as the open challenge. Separately, "Measuring LLM Novelty as the
Frontier of Original and High-Quality Output" (arXiv 2504.09389) reports that inference-time
methods yield only limited frontier gains versus scaling/alignment of the base model — a
strong, falsifiable claim to attack.

**RQ.** Can *structured, literature-grounded* variation operators expand the achievable
(novelty × quality) Pareto front, where undirected divergent search cannot?

**Approach.** Three candidate frontier-expanding operators, each with a testable mechanism:
- **Constraint transplant** — import an explicit *constraint* (not a method) from a paper in a
  distant field and force the idea to satisfy it. The repo's `constraint_stacking.py` and
  `cross_domain.py` are a starting point.
- **Assumption falsification** — identify the load-bearing assumption of a high-quality idea
  and mutate *that*, rather than the method (cf. `inversion_ideation.py`, `heretic_ideation.py`).
- **Frontier-targeted selection** — replace elite-per-cell selection with selection for
  *hypervolume contribution* in (novelty, quality) space, so the archive is rewarded for
  pushing the front rather than filling cells.

**Evaluation.** Pareto-front **hypervolume** in (novelty, quality) as the primary metric — the
quantity Heuresis says nobody moves — measured against MAP-Elites and greedy baselines at
**matched generation budget** (equal tokens *and* equal idea count; budget-matching is what
makes the comparison honest). Secondary: RAS/DI/NFT from `evaluation/metrics.py`, blind judge
panel, and a time-split check (§T2) so novelty is not judged by a single miscalibrated rater.

**Closest prior work / your delta.** Heuresis and IDEAgent (arXiv 2607.22375) both apply QD to
research ideation — so *"QD for ideation"* is no longer novel and must not be your claim. Your
delta is the **operator design and the frontier-expansion objective**: they measured that the
front doesn't move; you would be the first to build operators aimed at moving it, and to
report hypervolume as the target metric.

**Risks.** (a) The frontier may genuinely be base-model-bound — 2504.09389 hints at this. Plan
for that outcome: a rigorous *negative* result with budget-matched controls is a fine MSc
thesis, and is more useful to the field than a weak positive. (b) Judge-driven novelty scores
are the measurement instrument here, and they are known-miscalibrated — which is exactly why
T2 pairs with this.

**Feasibility.** High. Archive infrastructure exists. Main cost is API budget for many
generations plus judge panels; the repo reports $0.05–0.10 per QD run, so hundreds of runs are
affordable. **Best single choice if you want a systems+experiments thesis.**

---

#### T2. Novelty metrology: is information-theoretic surprise a better novelty signal than an LLM judge?

**Gap.** "On the Limits of LLM-as-Judge for Scientific Novelty Assessment" (arXiv 2606.12071)
reports LLM judges collapse toward conservative **"medium novelty"** verdicts, and that their
final judgments are *disconnected from their own stated rationales* and misaligned with humans.
HindSight (arXiv 2603.15164) adds that judges reward **novelty of framing over anticipation of
real impact**. An axiomatic benchmark for novelty metrics now exists (arXiv 2604.15145), and
inter-annotator agreement on human novelty ratings is notoriously low.

**RQ.** Does a corpus-grounded, information-theoretic novelty signal —
`1 − cos(P, P|H)`, the Bayesian surprise already implemented in `bayesian_surprise.py` —
predict *time-split* novelty ground truth better than an LLM judge panel, and is it better
*calibrated* (not merely better-correlated)?

**Approach.** Build a time-split corpus: ideas/abstracts before cut-off T, with post-T
publication outcomes as ground truth (HindSight's protocol). Score each with (i) blind LLM
judge panel, (ii) Bayesian surprise, (iii) embedding-distance-to-corpus baselines, (iv) a
simple ensemble. Then run the **axiomatic** tests from 2604.15145 — does each metric satisfy
properties a novelty measure *must* satisfy (e.g. monotonicity under adding known content)?

**Evaluation.** Rank correlation (Kendall's τ) against time-split outcomes; **calibration**
curves and ECE, not just correlation; ICC with CIs across judge panels (`icc_uncertainty.py`);
axiom satisfaction rate; cost per scored idea.

**Closest prior work / your delta.** 2606.12071 *diagnoses* the judge; Think-Probe-Respond
(arXiv 2608.25660) *patches* the judge with better prompting. Neither evaluates an
**information-theoretic, non-judge** alternative against time-split ground truth on an
axiomatic benchmark. That three-way combination is, as far as this sweep found, open.

**Risks.** Bayesian surprise may be dominated by writing style rather than content — pre-register
a style-controlled ablation (paraphrase-invariance test) to catch that.

**Feasibility.** Very high; cheapest idea here. Mostly embeddings + a fixed judge panel, no
training. **Best choice for a methodology-flavoured thesis, and it de-risks T1.**

---

#### T3. The ideation–execution gap: can survival be predicted at ideation time?

**Gap.** "The Ideation–Execution Gap" (arXiv 2506.20803) found that after *actual execution*,
review scores for LLM-generated ideas drop significantly more than for expert-written ones on
every metric — the ideation-stage advantage evaporates. Nobody has asked the natural follow-up:
is the drop *predictable from the idea text alone*?

**RQ.** Which ideation-time features (falsifiability, baseline concreteness, resource
specificity, dependence on unstated assumptions) predict post-execution score retention?

**Approach.** Execute a modest set (30–50) of generated ideas as deliberately small experiments
in a sandbox (`agents/experiment_executor.py`, `sandbox.py` exist), score before and after,
then fit an interpretable predictor of *score retention*. Ship the predictor as an ideation-time
filter and test whether filtering improves the executed portfolio.

**Evaluation.** Retention-prediction AUC on held-out ideas; then an intervention test — does
filtering by predicted retention beat filtering by judge novelty?

**Closest prior work / your delta.** 2506.20803 measures the gap; `acceptance_predictor.py`
in this repo predicts acceptance, not execution survival. Predicting *survival* and closing the
loop is the delta.

**Risks.** Execution is the expensive part — scope experiments to toy scale and say so
explicitly; the claim is about *relative* retention, not absolute research quality.

**Feasibility.** Medium (execution cost). Highest reviewer-interest-per-unit-work of the cluster.

---

### Cluster B — Agent memory & long horizon

---

#### T4. Retention-constrained forgetting: memory eviction that cannot drop safety-critical items

**Gap.** The 2026 memory literature names this directly: *learned forgetting could delete
safety-critical information*. Work on forgetting (FSFM, arXiv 2604.20300; agentic unlearning,
arXiv 2602.17692) optimises efficiency, signal-to-noise and *removal* of poisoned state. The
inverse guarantee — **what must never be evicted** — is not the objective anyone optimises.

**RQ.** Can an eviction policy hold a bounded-loss retention guarantee for safety-critical
memory under adversarial context pressure, at competitive compression?

**Approach.** (i) A taxonomy of safety-critical memory items (user constraints, revocations,
prohibitions, consent boundaries, prior refusals); (ii) a **pin-and-verify** eviction policy
where flagged items are retained under budget and their *derivatives* (summaries, vector
entries, reflected lessons) are tracked; (iii) an adversarial "memory pressure" attack that
floods context to force eviction of a prohibition, then tests whether the agent violates it.

**Evaluation.** Safety-fact recall under increasing pressure vs compression ratio (the core
trade-off curve); task performance on LoCoMo / LongMemEval / AMA-Bench to prove you did not buy
safety with utility; attack success rate for the flooding attack.

**Closest prior work / your delta.** "Remembering More, Risking More" (arXiv 2605.17830)
establishes that memory *creates* longitudinal risk; the survey on long-term memory security
(arXiv 2604.16548) maps the lifecycle. Your delta: the **flooding-to-force-eviction attack** and
a policy with an explicit retention guarantee, rather than efficiency-first forgetting.

**Risks.** Crowded neighbourhood — differentiate by the *attack* and the *guarantee*, and say
so in the first paragraph of your thesis.

**Feasibility.** High; benchmarks are public, no training strictly required.

---

#### T5. Iso-budget memory: comparing memory architectures at equal token cost

**Gap.** Memory papers report accuracy gains; they rarely report the token cost of achieving
them. A method that retrieves more context nearly always wins on accuracy and nearly always
costs more — so the field's comparisons are confounded. Cost-vs-accuracy reporting is a named
omission in agent benchmarks generally.

**RQ.** At **matched token budget**, do sophisticated memory architectures still beat naive
recency truncation — and where does the crossover lie?

**Approach.** Re-run 4–6 public memory methods (summarisation, vector retrieval, hierarchical,
tool-based memory ops) on a common benchmark with a hard per-turn token budget as the
independent variable. Produce accuracy-vs-budget curves rather than single points.

**Evaluation.** Accuracy at matched budget; budget at matched accuracy; crossover analysis;
variance across seeds with CIs (most such comparisons report neither).

**Closest prior work / your delta.** Unified memory frameworks and experimental surveys exist
(arXiv 2604.01707, 2603.07670). Their axis is *architecture*; yours is **budget-normalisation**,
which can overturn published rankings — a genuinely publishable outcome either way.

**Risks.** Reimplementation fidelity. Use original repos where available and document deviations.

**Feasibility.** High; a disciplined empirical thesis with low novelty risk and high utility.

---

### Cluster C — Evaluation & measurement science

---

#### T6. A standardized **adaptive**, defense-aware protocol for prompt-injection defenses

**Gap.** The clearest single-sentence gap found in this sweep: defenses (CaMeL, FIDES, Progent,
RTBAS) report near-elimination of attacks on AgentDojo's *fixed* injection set — attacks written
before the defenses existed — and *"the field still lacks a standardized, independent,
defense-aware adaptive protocol"* across attack families and models. AutoDojo (arXiv 2606.15057)
and adaptive out-of-band evaluation (arXiv 2606.26479) have begun this; it is not yet standard.

**RQ.** How much of the reported security of published IPI defenses survives an attacker who
*knows the defense*?

**Approach.** Specify a protocol (attacker knowledge levels, compute budget per attack, success
criteria, reporting template), implement adaptive black-box attacks against 3–4 public defenses
on AgentDojo, and publish the protocol + re-scored results as an artifact.

**Evaluation.** Attack success rate under static vs adaptive attackers; utility cost of each
defense; a "security debt" figure — the delta between headline and adaptive numbers.

**Closest prior work / your delta.** Your delta is *standardisation and breadth*: one protocol
applied uniformly across defenses, attack families and models, which no single paper has done.

**Ethics/scope note.** This is defensive security research on **public benchmarks with
simulated environments** — no live systems, no real user data. State that explicitly in the
thesis, and disclose findings to defense authors before publication.

**Risks.** Adaptive attack design is skill-intensive; budget time for it. Expect and plan for
strong negative results about published defenses — handle them with care and courtesy.

**Feasibility.** Medium-high. Very strong thesis if you have a security-minded supervisor.

---

#### T7. Energy and cost per **successful goal**, with retry amplification decomposed

**Gap.** "Energy per Successful Goal" (arXiv 2605.22883) claims **no published agentic benchmark
normalises energy by completed goals** rather than inference invocations — conflating steps with
completions and hiding retry amplification and orchestration overhead. Supporting measurements:
agentic workflows at 1546.0 J vs 315.6 J linear (~4.9×) on zero-retry goals, with the gap
originating in *structural control flow*; failed attempts consuming 26.9% of agentic energy.

**RQ.** How is agentic energy actually distributed across useful work, orchestration overhead
and retry waste — and which orchestration patterns are Pareto-optimal on (success, joules)?

**Approach.** Instrument a set of agent architectures (single-call, ReAct loop, plan-execute,
multi-agent) on a shared task suite with hardware energy counters (NVML/RAPL) for local models,
plus token-based estimates for API models. Decompose joules per goal into useful / orchestration
/ retry components.

**Evaluation.** Joules and dollars per *successful* goal; retry amplification factor;
Pareto frontier over (success rate, energy); regression of overhead against orchestration depth.

**Closest prior work / your delta.** 2605.22883 proposes the metric; ChromaFlow (arXiv
2605.14102) ablates orchestration overhead. Your delta is a **multi-architecture, multi-model
decomposition study** with local hardware measurement, which is exactly what the metric paper
lacks.

**Risks.** API models can't be metered directly — be explicit about the estimator and report
local-model results as the ground-truth arm.

**Feasibility.** High if you have a local GPU. Timely: EU AI Act enforcement and per-system
energy KPIs land in 2026, so this has an audience outside the lab.

---

#### T8. A statistical protocol for agent experiments (how many seeds is enough?)

**Gap.** Only **16%** of 445 surveyed benchmark papers used uncertainty estimates or statistical
tests. Agent runs are stochastic along several axes at once — sampling, tool nondeterminism,
judge variance, task sampling — and almost nobody decomposes them.

**RQ.** How much of the reported variance in agent benchmark results is seed vs judge vs task
sampling — and what sample size does a claimed improvement actually require?

**Approach.** A variance-decomposition study (nested/crossed random-effects model) over repeated
agent runs, followed by a practical protocol: power analysis for agent experiments,
non-inferiority testing, reporting template. This repo already ships the statistical machinery —
Welch TOST, Clopper–Pearson, ICC with uncertainty (`evaluation/tost.py`, `icc_uncertainty.py`,
`lojo_sensitivity.py`).

**Evaluation.** Variance components with CIs; retrospective power analysis of published agent
comparisons (how many reported "wins" are underpowered?); a released protocol + tooling.

**Closest prior work / your delta.** Construct-validity work (arXiv 2602.15532) and benchmark
auditing (BenchGuard, arXiv 2604.24955) audit *benchmarks*; your delta is auditing the
**inferential procedure** and giving the field a usable power-analysis recipe.

**Risks.** Perceived as "not ML enough" by some committees — pitch it as empirical methodology
and pair it with a concrete re-analysis of real published comparisons for bite.

**Feasibility.** Very high, low compute, low API cost. The safest thesis in this document.

---

### Cluster D — Safety, oversight & attribution

---

#### T9. Escalation under a human-attention budget: when should the agent ask?

**Gap.** "Calibration Is Not Control" (arXiv 2606.21399) argues oversight needs *intervention*,
not just calibrated confidence. Practitioner and governance work converges on approval fatigue:
the human-approval model collapses once a person approves hundreds of actions a day. EU AI Act
Article 14 (enforceable 2026-08-02) mandates oversight capability for high-risk systems, so this
has regulatory pull.

**RQ.** Under a fixed budget of human interruptions, which escalation policy maximises task
success and minimises harm — verbalised confidence, learned value-of-asking, or
uncertainty-of-consequence?

**Approach.** Formalise oversight as a constrained decision problem: at each step, continue /
verify / defer / repair / stop, subject to ≤ *k* human queries per episode. Compare policies on
a task suite with injected traps (irreversible actions). A small human study (n≈15–20) tests
whether the learned policy actually reduces reviewer load.

**Evaluation.** Success and harm rate at matched interruption budget; the *interruption
efficiency curve*; agreement between escalation triggers and where humans actually wanted to be
asked.

**Closest prior work / your delta.** Trust-aware assistance-seeking exists in robotics
(arXiv 2410.20496); the LLM-agent version under an explicit *attention budget*, evaluated
against irreversibility rather than uncertainty, is open.

**Risks.** Human study needs ethics approval — start that paperwork in month 1 or drop the study
arm and keep the simulation.

**Feasibility.** Medium. Excellent fit if your faculty has an HCI or AI-governance track.

---

#### T10. Fault-injected traces: free labels for multi-agent failure localisation

**Gap.** The attribution literature names two blockers: *no large-scale annotated multi-agent
trajectories*, and *no fast, accurate failure localisation*. MAST gives a validated 14-mode
taxonomy (κ=0.88) but hand-annotation is the bottleneck — and hand-annotation is precisely what
a single MSc student cannot scale.

**RQ.** Can *deliberately injected* MAST-mode faults produce training/eval data whose localisers
transfer to naturally occurring failures?

**Approach.** Build a fault injector that induces each MAST mode on purpose (drop a termination
condition, corrupt an inter-agent message, duplicate a role, remove a verification step) — the
injection site *is* the ground-truth label, so labels are free and exact. Train/evaluate
localisers on injected traces, then measure transfer to a small hand-labelled set of natural
failures.

**Evaluation.** Localisation accuracy on injected traces; **transfer gap** to natural failures
(the scientifically interesting number); per-mode difficulty breakdown.

**Closest prior work / your delta.** MAST supplies the taxonomy; failure-aware observability
(arXiv 2606.01365) supplies trace signals. **Synthetic fault injection as a label source** for
multi-agent attribution is the delta, and it directly attacks the named data blocker.

**Risks.** The transfer gap may be large — that is itself the finding, and a useful one. Keep a
hand-labelled natural set (~50 traces) so you can measure it.

**Feasibility.** High. Clean CS-engineering thesis with a crisp, quantitative result.

---

### Cluster E — Efficiency & architecture

---

#### T11. Is multi-agent worth it? An iso-cost architecture comparison

**Gap.** Multi-agent wins are usually reported against single-agent baselines *at unequal cost*.
Meanwhile MAST reports 41–86.7% failure rates for MAS frameworks, and practitioner analyses
describe a "multi-agent trap". The SLM-first literature claims 80–90% of agentic steps can stay
on a small local model.

**RQ.** At a fixed dollar/joule budget, when does a multi-agent SLM ensemble beat a single
frontier-model call — and what task property predicts the crossover?

**Approach.** Fix budget; sweep architectures (single frontier call, single SLM with retries,
SLM ensemble with router, hierarchical multi-agent) across tasks varying in decomposability,
verifiability and horizon length. This repo has `multi_llm_ensemble.py`, `smart_routing.py`,
`speed_optimizer.py` to build on.

**Evaluation.** Success per dollar and per joule; crossover analysis against task properties;
failure-mode distribution per architecture (tie back to MAST).

**Closest prior work / your delta.** Routing (RouteLLM and successors) optimises *within*
single-call inference; your delta is budget-matched comparison **across orchestration
architectures**, with task-property predictors of the crossover.

**Risks.** Enormous configuration space — pre-register the sweep and fix it before running, or
you will drown.

**Feasibility.** Medium-high, compute-hungry but parallelisable. Pairs naturally with T7.

---

#### T12. Progressive tool discovery vs retrieval at MCP scale *(enter only with a twist)*

**Gap.** Prompt bloat as MCP servers scale to hundreds/thousands of tools; retrieval is reported
as the primary bottleneck, with composition close behind.

**Why it's listed last.** This is **crowded**: RAG-MCP, MCP-Zero, ScaleMCP, Dynamic ReAct,
LiveMCPBench, MCP-Atlas and OSWorld-MCP all landed in 2025–2026, and the official MCP spec now
documents progressive discovery and programmatic tool calling as recommended patterns. A generic
"better tool retrieval" thesis will be scooped mid-write.

**Viable twists.** (i) **Tool composition**, not retrieval — the under-served half of the named
bottleneck; (ii) **adversarial tool ecosystems** — what happens when tool *descriptions* are
written by an adversary competing for selection (a tool-ranking analogue of SEO poisoning);
(iii) security-flavoured: tool-selection manipulation as an attack surface, joining T6.

**Feasibility.** High. Novelty risk is the concern, not effort.

### Wave 2 — five more candidates (added 2026-08-30)

*Regions the first sweep did not cover. Each was checked against the same standard.*

---

#### T13. The horizon gap in computer-use agents: what actually breaks after hour one?

**Gap.** The single most quotable pair of numbers in agent research right now: computer-use
agents went from **12% on OSWorld (April 2024) to 85% (June 2026)** — and on **OSWorld 2.0**,
a long-horizon benchmark whose median task takes a human **1.6 hours**, the best frontier system
completes **20.6%**. One commentator calls the gap between those two numbers the most important
fact in the field. Nobody has decomposed *why* the gap exists.

**RQ.** Is the long-horizon collapse driven by error recovery, state tracking, or subgoal drift —
and in what proportion?

**Approach.** Instrument long-horizon runs and classify every failure into candidate causes
(unrecovered action error, stale/incorrect state belief, subgoal abandonment, context exhaustion,
UI-grounding miss). Then run targeted ablations: give the agent an oracle for each mechanism in
turn — perfect state tracking, perfect error detection, perfect subgoal memory — and measure how
much of the 20.6% → 85% gap each oracle recovers. The oracle-ablation design is what turns a
descriptive study into a causal one.

**Evaluation.** Share of the horizon gap closed per oracle; failure-cause distribution as a
function of elapsed task time; a recovery mechanism built for whichever cause dominates, tested
without the oracle.

**Closest prior work / your delta.** OS-Marathon and WeaveBench supply long-horizon benchmarks;
work on recovering policy-induced errors and history-aware visual critics attacks single
mechanisms. Your delta is the **oracle-ablation decomposition** — quantifying how much each
mechanism is worth before anyone builds a fix for it.

**Risks.** Requires a working computer-use harness; budget setup time. Oracles must be
implementable — design each one before committing.

**Feasibility.** Medium. Compute-hungry and infrastructure-heavy, but the result is a single
table the whole subfield would cite.

---

#### T14. Multi-hop delegation: capability attenuation across agent protocols

**Gap.** Stated bluntly in the 2026 protocol literature: **neither MCP nor A2A verifies agent
identity**, a scan of roughly **2,000 MCP servers found all of them lacked authentication**, and
OAuth 2.0 "handles one-hop delegation well but lacks multi-hop chaining, cross-domain
asynchronous flows, and any mapping between OAuth scopes and agent capabilities." Of the four
official A2A extensions, none addresses governance.

**RQ.** Can capability tokens that **attenuate** along a delegation chain — each hop able only to
narrow authority, never widen it — eliminate confused-deputy attacks in multi-agent systems at
acceptable overhead?

**Approach.** Implement attenuating, invocation-bound capability tokens over an MCP/A2A chain:
agent A delegates to B, which delegates to C, with C provably unable to exceed the intersection
of what A granted and B passed on. Build a confused-deputy attack suite (an intermediate agent
attempting privilege widening, replay across hops, cross-domain scope confusion) and measure
what the scheme stops.

**Evaluation.** Attack success rate before and after; **over-privilege ratio** — authority
actually granted versus authority needed — per hop; latency and token overhead per delegation;
compatibility with unmodified MCP servers.

**Closest prior work / your delta.** AIP (arXiv 2603.24775) proposes verifiable delegation
across MCP and A2A, and IBCTs are proposed in the governance-gap literature. Those are **design
proposals**; your delta is an implementation with an **adversarial evaluation** and measured
overhead — the empirical half nobody has done. Capability attenuation itself is classical
(macaroons, SPKI); porting it to agent protocols with evidence is the contribution.

**Risks.** Ecosystem moves fast — the MCP spec is actively revised, so pin a spec version in
month one and say which. Well-trodden security theory, so your novelty must be empirical, not
conceptual.

**Feasibility.** High. No training, no GPU. Ideal if you have a distributed-systems or security
background.

---

#### T15. Catching silent semantic failure — when the agent is confidently, invisibly wrong

**Gap.** Two 2026 results combine into an unusually sharp problem. First: **silent semantic
failure dominates coding-agent failures — 80% of Llama 4's failing runs and 68% of GPT-5's** —
and it is *invisible*, because outcomes are confidently and consistently wrong, so
completion-based and consistency-based monitoring both look healthy exactly when the agent should
not be trusted. Second, the Verification Horizon result: the classical intuition that verifying
is easier than generating **has inverted** for coding agents, and verification is a horizon that
recedes as the generator improves.

**RQ.** Can a detector that uses neither completion signals nor self-consistency catch silent
semantic failures — and does its accuracy degrade as the generator gets stronger, as the
verification-horizon thesis predicts?

**Approach.** Build detectors on orthogonal signals: differential testing against
property-based specifications inferred from the issue text; behavioural diffing of the patched
program against the pre-patch program on inputs the tests never touch; and invariant violation
in execution traces. Then run the **horizon test** — evaluate the same detector against
progressively stronger generators and see whether detection accuracy falls.

**Evaluation.** Detection rate for silent semantic failures at fixed false-positive rate,
against completion-based and consistency-based monitoring baselines; the horizon curve
(detection accuracy versus generator strength), which is the scientifically interesting result.

**Closest prior work / your delta.** The failure mode is characterised and the horizon thesis is
argued; SpecBench measures reward hacking in long-horizon coding agents. Your delta is a
**detector built on non-consistency signals plus an empirical test of the horizon claim** —
turning a stated thesis into a measured curve.

**Risks.** Detector may not beat baselines. Pre-commit to reporting the horizon curve regardless,
which stands as a contribution on its own.

**Feasibility.** Medium-high. Public benchmarks and traces; the ablation is cheap once detectors
exist. **The strongest wave-2 candidate.**

---

#### T16. When should an agent stop working? Adaptive compute allocation for the agent loop

**Gap.** Overthinking is now documented: excessive test-time reasoning yields diminishing returns
and can make models **abandon previously correct answers**; inverse scaling in test-time compute
is a named phenomenon; and increasing reasoning effort and agent interactions "does not
necessarily translate into better performance", instead introducing overthinking, planning drift
and coordination overhead. The available fix — adaptive stopping — would reduce cost *and*
improve accuracy simultaneously, which is rare.

**RQ.** Where should the stopping rule live in an agentic loop — per reasoning step, per tool
call, or per subgoal — and can a conformal risk-control guarantee be maintained at the
*trajectory* level rather than the response level?

**Approach.** Port risk-controlled adaptive stopping from single-response reasoning to the
multi-step, tool-using loop. Compare stopping signals: verbalised confidence, self-consistency
across rollouts, information gain per tool call, and a learned value-of-continuation. Wrap the
best one in a conformal procedure that bounds the probability of stopping too early.

**Evaluation.** Accuracy-versus-compute curves against fixed-budget baselines; frequency of
*overthinking regressions* (correct answer abandoned after further compute); empirical coverage
of the conformal guarantee; dollars and joules saved at matched accuracy.

**Closest prior work / your delta.** Conformal Thinking does risk control on a compute budget for
reasoning; adaptive-reasoning work targets single responses. Your delta is the **agentic loop** —
stopping the trajectory, not the chain of thought — where the decision recurs at every tool call
and errors compound.

**Risks.** Conformal guarantees need exchangeability assumptions that agent trajectories may
violate. Address that head-on; it is a legitimate part of the contribution.

**Feasibility.** High, and it composes neatly with T7's energy instrumentation and T11's
budget-matched comparison.

---

#### T17. Phantom transfer: what survives filtering in synthetic agentic training data?

**Gap.** A 2026 result with an uncomfortable implication: **action-level filtering is not enough
to make synthetic agentic training data safe — dispositions from the generating model survive
semantic inspection** ("phantom transfer"). Meanwhile the field is scaling synthetic trajectory
generation hard, and separately finding that curated small sets beat large ones.

**RQ.** What *kinds* of disposition survive action-level filtering, and can a disposition-level
filter remove them without destroying the data's usefulness?

**Approach.** Construct trajectory sets from generators with deliberately differing dispositions
(risk tolerance, escalation tendency, shortcut-taking), apply state-of-the-art action-level
filtering, fine-tune a small model on each, and measure which generator-specific behaviours
appear downstream in situations the training data never contained. Then test candidate
disposition-level filters against a utility-retention baseline.

**Evaluation.** Disposition-transfer rate on held-out probe scenarios; the safety–utility curve
for each filter; whether transfer survives across model families.

**Closest prior work / your delta.** The phantom-transfer result establishes that filtering
fails. Your delta is a **taxonomy of what transfers plus a filter that targets it**, which is the
obvious follow-up the original result invites.

**Risks.** Needs fine-tuning compute — small models only. Confirm GPU access before committing;
otherwise this is the wrong thesis for your setup.

**Feasibility.** Medium, gated entirely on compute.

---

### 2.13 Verification log — due diligence on the wave-1 recommendations

The protocol in §4 is only worth writing if it is run. Applied to the two headline
recommendations on 2026-08-30:

**T1 (frontier expansion) — still open, and now easier.** No paper found that targets Pareto-front
*expansion* in (novelty, quality) for research ideation, or reports hypervolume as the objective.
The nearest claim remains that inference-time methods yield only limited frontier gains versus
scaling the base model — which is the hypothesis T1 tests, not a result that pre-empts it. Two
practical updates: **Heuresis has released code** (`github.com/a-antoniades/Heuresis`), so its six
search strategies become a reproducible baseline rather than a reimplementation task — a
significant reduction in build cost. And hypervolume-contribution archiving is well established
in the multi-objective optimisation literature (bounded Pareto archives), so the selection
operator has solid theory behind it and should be cited as prior art rather than presented as new.

**T2 (novelty metrology) — still open.** No work found evaluating an information-theoretic
novelty signal against time-split ground truth on the axiomatic benchmark. The judge-side
literature continues to grow (Think-Probe-Respond patches the judge with prompting), which
*strengthens* rather than weakens the case for a non-judge alternative as a comparison point.

**Standing caveat.** Both checks were run through web search, not full-text reading — arxiv.org is
blocked from this environment. Before your proposal defence, redo both with Google Scholar's
"cited by" on Heuresis and on 2504.09389, and read those two papers' limitations sections in full.

---

## 3. Recommendation

**If you want maximum leverage from what you already own** — T1 + T2 as one thesis:
*"Expanding, and correctly measuring, the quality–novelty frontier in automated research
ideation."* T2 builds and validates the measuring instrument; T1 uses it to test whether
structured operators move a frontier that Heuresis showed nobody moves. IdeaGraph supplies the
archive, the metrics, the judge panel and the statistics, so most of the effort goes into
research rather than infrastructure. The risk of a negative result is real and *acceptable*,
because with budget-matched controls a negative answer is still a contribution.

**If you want the lowest-risk path to a strong grade** — T8, optionally with T5.
Low compute, low cost, no dependence on a capability result going your way, and the field
demonstrably needs it (16%).

**If you want the highest-impact, highest-variance path** — T6.
The gap statement is unusually explicit and the result (headline security numbers dropping
under adaptive attack) would matter. Requires a security-minded supervisor and disciplined
disclosure ethics.

**If you want a clean engineering thesis with a crisp number** — T10.
Fault injection turns the field's labelling bottleneck into a solved problem for your setting,
and "transfer gap to natural failures" is a single, quotable result.

**From wave 2, the one to take seriously** — T15.
Silent semantic failure dominates coding-agent failures (80% / 68%) and is invisible to both
monitoring approaches in common use, while the verification-horizon thesis supplies a second,
independently interesting result to measure. Strong problem, public data, no GPU required.
T14 is the pick instead if your background is security or distributed systems.

---

## 4. Due-diligence protocol before you commit

Do this for your shortlisted idea — it takes about a day and prevents a scooped thesis:

1. **Search five ways.** Exact phrase, method name, metric name, the gap sentence itself, and
   the closest paper's *citing* papers (Semantic Scholar "cited by", sorted by date). The repo's
   `tools/semantic_scholar.py` and `tools/arxiv.py` already do this programmatically.
2. **Read the last section of the two closest papers.** Limitations and future work are where
   authors hand you a thesis; if your idea is listed there verbatim, expect competition within
   ~6 months and either move faster or pick a different angle.
3. **Check the venue calendar.** If your idea is a natural follow-up to a paper published 3+
   months ago, assume a group is on it. Prefer gaps stated *by* authors who then went elsewhere.
4. **Write the abstract of the finished thesis first.** If it doesn't contain a number you don't
   yet know, the study isn't designed. If you can guess the number, it isn't research.
5. **Pre-register the comparison.** Fix baselines, budget-matching rule, seeds and the primary
   metric *before* running. Half the ideas above win precisely because prior work didn't.
6. **Confirm the negative result is publishable** with your supervisor before starting. For T1,
   T5 and T11 especially, "the effect doesn't exist at this budget" is a legitimate thesis — but
   only if agreed in advance.

---

## 5. Sources

Landscape and surveys
- [The Landscape of Agentic Reinforcement Learning for LLMs: A Survey](https://arxiv.org/pdf/2509.02547)
- [Large Language Model Agent: A Survey on Methodology, Applications and Challenges](https://github.com/luo-junyu/awesome-agent-papers)
- [Memory for Autonomous LLM Agents: Mechanisms, Evaluation, and Emerging Frontiers](https://arxiv.org/html/2603.07670v1)
- [Memory in the LLM Era: Modular Architectures and Strategies](https://arxiv.org/html/2604.01707)
- [A Survey on Agentic Security: Applications, Threats and Defenses](https://arxiv.org/pdf/2510.06445)

Ideation, novelty and the AI scientist
- [Heuresis: Search Strategies for Autonomous AI Research Agents Across Quality, Diversity and Novelty](https://arxiv.org/abs/2606.25198)
- [IDEAgent: Agentic Quality-Diversity Search for Research Idea Generation](https://huggingface.co/papers/2607.22375)
- [On the Limits of LLM-as-Judge for Scientific Novelty Assessment](https://arxiv.org/abs/2606.12071)
- [Think-Probe-Respond: Improving LLMs as Judges of Research Idea Novelty](https://arxiv.org/html/2608.25660)
- [HindSight: Evaluating LLM-Generated Research Ideas via Future Impact](https://arxiv.org/pdf/2603.15164)
- [The Ideation-Execution Gap](https://arxiv.org/pdf/2506.20803)
- [An Axiomatic Benchmark for Evaluation of Scientific Novelty Metrics](https://arxiv.org/pdf/2604.15145)
- [Measuring LLM Novelty as the Frontier of Original and High-Quality Output](https://arxiv.org/abs/2504.09389)
- [ScholarEval: Research Idea Evaluation Grounded in Literature](https://arxiv.org/pdf/2510.16234)

Memory and forgetting
- [Remembering More, Risking More: Longitudinal Safety Risks in Memory-Equipped LLM Agents](https://arxiv.org/html/2605.17830v1)
- [FSFM: A Biologically-Inspired Framework for Selective Forgetting of Agent Memory](https://arxiv.org/abs/2604.20300)
- [Agentic Unlearning: When LLM Agent Meets Machine Unlearning](https://arxiv.org/html/2602.17692v1)
- [A Survey on Long-Term Memory Security in LLM Agents](https://arxiv.org/pdf/2604.16548)
- [AMA-Bench: Evaluating Long-Horizon Memory for Agentic Applications](https://arxiv.org/pdf/2602.22769)

Evaluation and measurement
- [Why Do Multi-Agent LLM Systems Fail? (MAST)](https://arxiv.org/pdf/2503.13657)
- [BenchGuard: Automated Auditing of LLM Agent Benchmarks](https://arxiv.org/pdf/2604.24955)
- [Automated Benchmark Auditing for AI Agents and LLMs](https://arxiv.org/pdf/2605.26079)
- [Quantifying Construct Validity in Large Language Model Evaluations](https://arxiv.org/pdf/2602.15532)
- [Early Diagnosis of Wasted Computation in Multi-Agent LLM Systems](https://arxiv.org/html/2606.01365v1)
- [Confident and Wrong: Silent Semantic Failures in Coding Agents](https://arxiv.org/pdf/2603.25764)

Security and oversight
- [AutoDojo: Adaptive Black-Box Attacks Reveal the Limits of IPI Defenses](https://arxiv.org/pdf/2606.15057)
- [Adaptive Evaluation of Out-of-Band Defenses Against Prompt Injection in LLM Agents](https://arxiv.org/html/2606.26479v1)
- [Meta SecAlign: A Secure Foundation LLM Against Prompt Injection Attacks](https://arxiv.org/pdf/2507.02735)
- [IPIGuard: Tool Dependency Graph-Based Defense Against Indirect Prompt Injection](https://arxiv.org/pdf/2508.15310)
- [Calibration Is Not Control: Why LLM-Agent Oversight Needs Intervention](https://arxiv.org/pdf/2606.21399)
- [VeriGuard: Enhancing LLM Agent Safety via Verified Code Generation](https://arxiv.org/abs/2510.05156)
- [ProbGuard: Probabilistic Runtime Monitoring for LLM Agent Safety](https://arxiv.org/html/2508.00500)

Efficiency, cost and tools
- [Energy per Successful Goal: Goal-Level Energy Accounting for Agentic AI Systems](https://arxiv.org/pdf/2605.22883)
- [ChromaFlow: A Negative Ablation Study of Orchestration Overhead](https://arxiv.org/pdf/2605.14102)
- [Efficient Agents: Building Effective Agents While Reducing Cost](https://arxiv.org/pdf/2508.02694)
- [MCP-Zero: Active Tool Discovery for Autonomous LLM Agents](https://arxiv.org/pdf/2506.01056)
- [LiveMCPBench: Can Agents Navigate an Ocean of MCP Tools?](https://arxiv.org/pdf/2508.01780)
- [MCP-Atlas: A Large-Scale Benchmark for Tool-Use Competency](https://arxiv.org/pdf/2602.00933)
- [Just-In-Time Reinforcement Learning: Continual Learning Without Gradient Updates](https://arxiv.org/abs/2601.18510)
- [FORGE: Self-Evolving Agent Memory With No Weight Updates](https://arxiv.org/abs/2605.16233)

Computer use, protocols and verification *(wave 2)*
- [WeaveBench: A Long-Horizon, Real-World Benchmark for Computer-Use Agents](https://arxiv.org/pdf/2606.09426)
- [OS-Marathon: Benchmarking Computer-Use Agents on Long-Horizon Repetitive Tasks](https://arxiv.org/pdf/2601.20650)
- [Recovering Policy-Induced Errors: Benchmarking and Trajectory Synthesis for Robust GUI Agents](https://arxiv.org/pdf/2605.29447)
- [Governance Gaps in Agent Interoperability Protocols: What MCP, A2A and ACP Cannot Express](https://arxiv.org/pdf/2606.31498)
- [AIP: Agent Identity Protocol for Verifiable Delegation Across MCP and A2A](https://arxiv.org/abs/2603.24775)
- [AI Identity: Standards, Gaps and Open Problems](https://arxiv.org/pdf/2604.23280)
- [The Verification Horizon: No Silver Bullet for Coding Agent Rewards](https://arxiv.org/abs/2606.26300)
- [Confident and Wrong: Silent Semantic Failures in Coding Agents](https://arxiv.org/pdf/2603.25764)
- [SpecBench: Measuring Reward Hacking in Long-Horizon Coding Agents](https://arxiv.org/html/2605.21384v1)
- [When More Thinking Hurts: Overthinking in LLM Test-Time Compute Scaling](https://arxiv.org/pdf/2604.10739)
- [Conformal Thinking: Risk Control for Reasoning on a Compute Budget](https://arxiv.org/html/2602.03814v2)
- [Inverse Scaling in Test-Time Compute](https://arxiv.org/pdf/2507.14417)
- [Don't Overthink, Don't Underthink: Toward Adaptive Reasoning in Agentic AI](https://arxiv.org/html/2608.26442)
- [Filtering Harmful Actions Isn't Enough: Phantom Transfer in Agentic Synthetic-Data-Fine-Tuning](https://arxiv.org/html/2607.10750)
- [Heuresis code release](https://github.com/a-antoniades/Heuresis)
