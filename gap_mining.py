"""
gap_mining.py — find research gaps in the papers the literature tool returned.

Why: the swarm's operators invent ideas from the topic alone, and nothing in
the app looks at what the fetched papers *say*. Two kinds of gap are worth
handing to an agent because each one comes with its own evidence:

  contradictions  two papers report opposite effects of the same method on
                  the same outcome ("RAG reduces hallucination" vs "RAG does
                  not reduce hallucination"). The gap is the condition that
                  explains the disagreement.
  empty cells     a domain × method matrix built from the claims. A method
                  that works in two other domains but was never reported in
                  this one is a candidate transfer.

How it works:
  1. Claims. For each paper, the claim sentences of its abstract, each with a
     method, a domain, an outcome and an effect (increases | decreases |
     no_effect). Two extractors share one output shape:
       - heuristic: cue verbs + a small vocabulary; no calls, deterministic.
         This is what demo mode and tests use.
       - model:     one call through any provider client (`client.call`),
         asking for claims as JSON. A claim is kept only when its quote
         really appears in that paper's abstract and its paper number
         exists, so the model can't invent a claim or a paper. When nothing
         survives, the heuristic result is used instead.
  2. Graph. Edges between claims of different papers that share an outcome
     and a method: supports (same effect, same domain), extends (same effect,
     another domain, earlier → later) and contradicts (different effect).
  3. Gaps. Every contradiction and every qualifying empty cell becomes a Gap
     with a plain statement, a score and its source papers. Sources are always
     papers from the input list; a gap never cites anything else.

An empty cell means "not reported in these papers", not "never done". Each
cell gap says so in its `caveat`, and the prior-art check is still what
labels an idea Known / Adjacent / New.

Public API:
    extract_claims(papers, client=None, topic="") → (List[Claim], extractor)
    build_graph(claims) → List[Edge]
    find_gaps(claims, edges, papers, topic="", max_gaps=8) → List[Gap]
    mine_gaps(topic, papers=None, *, tool=None, client=None, queries=None,
              limit=10, max_gaps=8) → GapReport
    GapReport.to_dict(), GapReport.prompt_block(k) → text for a Gap Miner agent
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

EFFECTS = ("increases", "decreases", "no_effect")

# ── Vocabulary ───────────────────────────────────────────────────────────────
# canonical name → regex fragments (matched on lower-cased text, word bounded).
# Small on purpose: the model extractor covers anything outside it.
METHODS: Dict[str, Tuple[str, ...]] = {
    "retrieval augmentation": (r"retrieval[- ]augment\w*", r"\brag\b", r"retriev\w+"),
    "fine-tuning": (r"fine[- ]?tun\w*", r"instruction[- ]tun\w*", r"\blora\b", r"adapter\w*"),
    "prompting": (r"prompt\w*", r"chain[- ]of[- ]thought", r"in[- ]context learning", r"few[- ]shot"),
    "reinforcement learning": (r"reinforcement learning", r"\brlhf\b", r"reward model\w*", r"policy gradient"),
    "knowledge graphs": (r"knowledge graph\w*", r"ontolog\w+"),
    "graph neural networks": (r"graph neural network\w*", r"\bgnns?\b", r"message passing"),
    "contrastive learning": (r"contrastive", r"self[- ]supervis\w+"),
    "distillation": (r"distill\w*",),
    "data augmentation": (r"data augmentation", r"synthetic data"),
    "ensembles": (r"ensembl\w+",),
    "bayesian methods": (r"bayesian", r"gaussian process\w*"),
    "uncertainty estimation": (r"uncertainty (?:estimation|quantification)", r"calibrat\w+",
                               r"confidence estimat\w+"),
    "decoding strategies": (r"decoding", r"beam search", r"sampling strateg\w+"),
    "verification": (r"self[- ]?verif\w+", r"fact[- ]?check\w*", r"self[- ]consisten\w+"),
    "transfer learning": (r"transfer learning", r"domain adaptation", r"pre[- ]?train\w*"),
    "federated learning": (r"federated",),
    "diffusion models": (r"diffusion model\w*",),
    "transformers": (r"transformer\w*", r"attention mechanism\w*"),
    "causal inference": (r"causal (?:inference|model\w*|discovery)", r"counterfactual\w*"),
    "active learning": (r"active learning",),
    "multi-agent systems": (r"multi[- ]agent",),
    "simulation": (r"simulat\w+",),
}

DOMAINS: Dict[str, Tuple[str, ...]] = {
    "medicine": (r"medic\w+", r"clinic\w+", r"patient\w*", r"health\w*", r"radiolog\w+", r"biomedic\w+"),
    "law": (r"\blegal\b", r"\blaw\b", r"court\w*", r"contract\w*"),
    "finance": (r"financ\w+", r"bank\w*", r"stock\w*", r"trading"),
    "education": (r"educat\w+", r"student\w*", r"tutor\w*", r"classroom\w*"),
    "software engineering": (r"\bcode\b", r"program(?:ming|s)\b", r"software"),
    "scientific literature": (r"scientific", r"citation\w*", r"scholarly"),
    "structured outputs": (r"structured output\w*", r"json", r"workflow\w*", r"sql\b", r"tabular"),
    "question answering": (r"question[- ]answering", r"\bqa\b", r"open[- ]domain"),
    "dialogue": (r"dialog\w*", r"conversation\w*", r"chatbot\w*"),
    "summarization": (r"summari[sz]\w+",),
    "translation": (r"translation", r"multilingual", r"low[- ]resource language\w*"),
    "vision": (r"\bimage\w*", r"vision", r"visual", r"video\w*"),
    "speech": (r"speech", r"\baudio\b", r"spoken"),
    "robotics": (r"robot\w*", r"manipulat\w+", r"embodied"),
    "chemistry": (r"chemi\w+", r"molecul\w+", r"drug\w*"),
    "biology": (r"protein\w*", r"genom\w+", r"\bcell\w*\b", r"biolog\w+"),
    "climate": (r"climate", r"weather", r"carbon"),
    "agriculture": (r"agricult\w+", r"\bcrop\w*", r"farm\w*"),
    "cybersecurity": (r"security", r"malware", r"intrusion"),
    "e-commerce": (r"e-?commerce", r"recommend\w+", r"retail"),
}

GENERAL_DOMAIN = "general"

_UP = r"(?:improv\w*|increas\w*|boost\w*|enhanc\w*|rais\w*|outperform\w*|strengthen\w*|amplif\w*|exacerbat\w*|worsen\w*)"
_DOWN = r"(?:reduc\w*|decreas\w*|lower\w*|mitigat\w*|alleviat\w*|curb\w*|suppress\w*|minimi[sz]\w*|eliminat\w*|prevent\w*)"
_NEG = r"(?:not|no|never|fail(?:s|ed)? to|did not|does not|do not|cannot|can not|without|neither|nor|little|barely)"

_CUE_RE = re.compile(rf"\b({_UP}|{_DOWN})\b")
_NEG_RE = re.compile(rf"\b{_NEG}\b[^.;:]{{0,30}}$")
_NULL_RE = re.compile(r"\b(?:no (?:significant |measurable |consistent )?(?:effect|improvement|gain|difference|reduction|benefit)|"
                      r"(?:does|did|do) not (?:help|matter)\b)")
_FINDING_RE = re.compile(r"\b(?:we|our|results?|experiments?|show\w*|find\w*|found|demonstrat\w*|observ\w*|"
                         r"achiev\w*|yield\w*|evaluat\w*)\b")

_STOP = frozenset("""a an the of in on for to and or with by from as at into via over under than that this these those
is are was were be been being it its their our we they which while both also more less most least much many
significant significantly substantially consistently further rate rates level levels""".split())

_COMPILED_METHODS = {k: [re.compile(rf"\b{p}") for p in v] for k, v in METHODS.items()}
_COMPILED_DOMAINS = {k: [re.compile(rf"\b{p}") for p in v] for k, v in DOMAINS.items()}


# ── Data model ───────────────────────────────────────────────────────────────

@dataclass
class Claim:
    id: str                 # "C1", "C2" …
    paper: int              # index into the report's papers (0-based)
    text: str               # the claim sentence, copied from the abstract
    method: str
    domain: str
    outcome: str
    effect: str             # increases | decreases | no_effect
    extractor: str = "heuristic"   # heuristic | model

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class Edge:
    src: str                # claim id
    dst: str
    kind: str               # supports | extends | contradicts
    reason: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class Gap:
    kind: str               # contradiction | empty_cell
    statement: str          # one plain sentence
    question: str           # the research question the gap suggests
    score: float            # 0..1, higher first
    method: str
    domain: str
    outcome: str = ""
    claims: List[str] = field(default_factory=list)
    sources: List[Dict[str, Any]] = field(default_factory=list)   # citations, input papers only
    paper_refs: List[int] = field(default_factory=list)           # indices into papers
    caveat: str = ""
    status: str = ""        # stated gaps: "open" | "background"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class GapReport:
    topic: str
    papers: List[Dict[str, Any]] = field(default_factory=list)
    claims: List[Claim] = field(default_factory=list)
    edges: List[Edge] = field(default_factory=list)
    matrix: Dict[str, Dict[str, int]] = field(default_factory=dict)   # domain → method → claim count
    gaps: List[Gap] = field(default_factory=list)
    extractor: str = "heuristic"     # heuristic | model | model+heuristic
    notes: List[str] = field(default_factory=list)
    llm_calls: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "topic": self.topic,
            "papers": [_citation(p) for p in self.papers],
            "claims": [c.to_dict() for c in self.claims],
            "edges": [e.to_dict() for e in self.edges],
            "matrix": {d: dict(m) for d, m in self.matrix.items()},
            "gaps": [g.to_dict() for g in self.gaps],
            "extractor": self.extractor,
            "notes": list(self.notes),
            "llm_calls": self.llm_calls,
        }

    def prompt_block(self, k: int = 5) -> str:
        """The top-k gaps as text for a Gap Miner agent, citing papers as
        [P#] in the same order as `papers`, so literature.resolve_citation()
        maps them back."""
        if not self.gaps:
            return ""
        lines = ["Research gaps found in the papers below (each cites its evidence):"]
        for i, g in enumerate(self.gaps[:k], 1):
            refs = " ".join(f"[P{j + 1}]" for j in g.paper_refs)
            lines.append(f"G{i}. {g.statement} {refs}\n    Question: {g.question}")
        lines.append("\nPapers:")
        for j, p in enumerate(self.papers):
            yr = f" ({p['year']})" if p.get("year") else ""
            lines.append(f"[P{j + 1}] {p.get('title', '')}{yr}")
        return "\n".join(lines)


# ── Helpers ──────────────────────────────────────────────────────────────────

def _citation(p: Dict[str, Any]) -> Dict[str, Any]:
    return {k: p.get(k) for k in ("title", "year", "venue", "url", "doi", "source", "via", "citations")
            if p.get(k) not in (None, "")}


def _sentences(text: str) -> List[str]:
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    if not text:
        return []
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9])", text)
    return [s.strip() for s in parts if len(s.split()) >= 5]


def _tokens(text: str) -> List[str]:
    return re.findall(r"[a-z0-9]+", str(text or "").lower())


def _stem(w: str) -> str:
    """Plural → singular, nothing more (outcomes are compared word by word)."""
    if len(w) > 4 and w.endswith("ies"):
        return w[:-3] + "y"
    if len(w) > 4 and w.endswith("sses"):
        return w[:-2]
    if len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "us", "is")):
        return w[:-1]
    return w


def _match_vocab(text: str, vocab: Dict[str, List["re.Pattern[str]"]]) -> List[str]:
    """Vocabulary entries found in `text`, ordered by first position."""
    low = str(text or "").lower()
    hits: List[Tuple[int, str]] = []
    for name, pats in vocab.items():
        pos = [m.start() for p in pats for m in [p.search(low)] if m]
        if pos:
            hits.append((min(pos), name))
    return [n for _, n in sorted(hits)]


def _canon(value: Any, vocab: Dict[str, List["re.Pattern[str]"]], context: str = "") -> str:
    """Map a free-text method/domain onto the vocabulary when it (or, failing
    that, the context sentence) matches; else keep a short lower-case phrase."""
    s = re.sub(r"\s+", " ", str(value or "")).strip().lower()[:60]
    if not s:
        return ""
    hit = _match_vocab(s, vocab) or _match_vocab(context, vocab)
    return hit[0] if hit else s


def _outcome_after(sentence: str, end: int) -> str:
    """First content word after the effect verb (the measured quantity)."""
    for w in _tokens(sentence[end:])[:6]:
        if w not in _STOP and not w.isdigit() and len(w) > 2:
            return _stem(w)
    return ""


def _outcome_before(sentence: str, start: int) -> str:
    """Last content word before a 'remains/persists' style null verb."""
    words = [w for w in _tokens(sentence[:start]) if w not in _STOP and len(w) > 2]
    return _stem(words[-1]) if words else ""


def _overlap(quote: str, abstract: str) -> float:
    q = [w for w in _tokens(quote) if w not in _STOP]
    if not q:
        return 0.0
    a = set(_tokens(abstract))
    return sum(1 for w in q if w in a) / len(q)


# ── 1. Claims ────────────────────────────────────────────────────────────────

def _heuristic_claims(papers: Sequence[Dict[str, Any]]) -> List[Claim]:
    out: List[Claim] = []
    for pi, p in enumerate(papers):
        abstract = str(p.get("abstract") or "")
        title = str(p.get("title") or "")
        paper_methods = _match_vocab(title + " " + abstract, _COMPILED_METHODS)
        paper_domains = _match_vocab(title + " " + abstract, _COMPILED_DOMAINS)
        seen: set = set()
        for sent in _sentences(abstract) or ([title] if len(title.split()) >= 5 else []):
            low = sent.lower()
            effect, outcome = "", ""
            m_null = _NULL_RE.search(low)
            m = _CUE_RE.search(low)
            if m:
                verb = m.group(1)
                effect = "increases" if re.fullmatch(_UP, verb) else "decreases"
                outcome = _outcome_after(low, m.end())
                if _NEG_RE.search(low[: m.start()]):
                    effect = "no_effect"
            if m_null and (not m or m_null.start() < m.start()):
                effect = "no_effect"
                outcome = outcome or _outcome_after(low, m_null.end()) or _outcome_before(low, m_null.start())
            if not effect or not outcome:
                continue
            methods = _match_vocab(sent, _COMPILED_METHODS)
            if not methods and _FINDING_RE.search(low):
                methods = paper_methods[:1]     # "our approach reduces X": the paper's own method
            domains = _match_vocab(sent, _COMPILED_DOMAINS) or paper_domains[:1] or [GENERAL_DOMAIN]
            if not methods:
                continue
            key = (methods[0], outcome, effect)
            if key in seen:
                continue
            seen.add(key)
            out.append(Claim(id="", paper=pi, text=sent[:400], method=methods[0], domain=domains[0],
                             outcome=outcome, effect=effect, extractor="heuristic"))
    return out


_CLAIM_SYSTEM = (
    "You extract empirical claims from research paper abstracts. Use only the abstracts given. "
    "Every claim must quote one sentence copied exactly from its paper's abstract. Never add a paper, "
    "a result or a citation that is not in the text. Reply with JSON only."
)

_CLAIM_USER = """Topic: {topic}

Papers:
{papers}

For each paper list its main empirical claims (at most 3 per paper). Describe the method with a short
noun phrase (for example: {methods}) and the application domain (for example: {domains}).
The outcome is the measured quantity in one or two words (accuracy, hallucination, latency, cost …).

Return JSON:
{{"claims": [{{"paper": "<paper number, e.g. P1>", "quote": "<one sentence copied exactly from that abstract>", "method": "<method>", "domain": "<domain>", "outcome": "<measured quantity>", "effect": "<one of: increases, decreases, no_effect>"}}, ...]}}"""


def _parse_json(raw: str) -> Optional[Dict[str, Any]]:
    try:
        from literature import _parse_json as lit_parse
        return lit_parse(raw)
    except Exception:  # noqa: BLE001
        pass
    m = re.search(r"\{.*\}", str(raw or ""), re.S)
    if not m:
        return None
    try:
        obj = json.loads(m.group(0))
    except Exception:  # noqa: BLE001
        return None
    return obj if isinstance(obj, dict) else None


def _model_claims(papers: Sequence[Dict[str, Any]], client: Any, topic: str) -> Tuple[List[Claim], int]:
    listing = "\n".join(
        f"[P{i + 1}] {p.get('title', '')}" + (f" ({p['year']})" if p.get("year") else "")
        + f"\nAbstract: {p.get('abstract', '')}"
        for i, p in enumerate(papers) if p.get("abstract"))
    if not listing:
        return [], 0
    user = _CLAIM_USER.format(topic=topic or "(not given)", papers=listing,
                              methods=", ".join(list(METHODS)[:6]), domains=", ".join(list(DOMAINS)[:6]))
    try:
        resp = client.call(system=_CLAIM_SYSTEM, user=user, max_tokens=2000, temperature=0.0)
    except TypeError:
        resp = client.call(system=_CLAIM_SYSTEM, user=user)
    except Exception:  # noqa: BLE001
        return [], 1
    if not getattr(resp, "success", True):
        return [], 1
    obj = _parse_json(getattr(resp, "text", "") or "")
    raw = obj.get("claims") if isinstance(obj, dict) else None
    out: List[Claim] = []
    seen: set = set()
    for c in raw if isinstance(raw, list) else []:
        if not isinstance(c, dict):
            continue
        m = re.search(r"(\d{1,3})", str(c.get("paper") or ""))
        if not m:
            continue
        pi = int(m.group(1)) - 1
        if not 0 <= pi < len(papers):
            continue                     # a paper the model made up
        quote = re.sub(r"\s+", " ", str(c.get("quote") or "")).strip()
        abstract = str(papers[pi].get("abstract") or "")
        if len(_tokens(quote)) < 4 or _overlap(quote, abstract) < 0.8:
            continue                     # not in that abstract: invented or paraphrased
        effect = str(c.get("effect") or "").strip().lower().replace(" ", "_").replace("-", "_")
        if effect not in EFFECTS:
            continue
        # Free-text labels snap to the vocabulary (from the label, else the
        # quote) so claims from different papers land in the same cell.
        method = _canon(c.get("method"), _COMPILED_METHODS, quote)
        domain = _canon(c.get("domain"), _COMPILED_DOMAINS, quote) or GENERAL_DOMAIN
        outcome = " ".join(_stem(w) for w in _tokens(c.get("outcome"))[:2] if w not in _STOP)
        if not method or not outcome:
            continue
        key = (pi, method, outcome, effect)
        if key in seen:
            continue
        seen.add(key)
        out.append(Claim(id="", paper=pi, text=quote[:400], method=method, domain=domain,
                         outcome=outcome, effect=effect, extractor="model"))
    return out, 1


def extract_claims(papers: Sequence[Dict[str, Any]], client: Any = None,
                   topic: str = "") -> Tuple[List[Claim], str, int]:
    """Claims for `papers` → (claims with ids C1…, extractor used, LLM calls).

    With a client the model extracts claims and the heuristic fills papers
    the model returned nothing valid for; without one only the heuristic runs."""
    papers = list(papers or [])
    heur = _heuristic_claims(papers)
    claims, extractor, calls = heur, "heuristic", 0
    if client is not None and hasattr(client, "call"):
        model, calls = _model_claims(papers, client, topic)
        if model:
            covered = {c.paper for c in model}
            claims = model + [c for c in heur if c.paper not in covered]
            extractor = "model" if len(claims) == len(model) else "model+heuristic"
    claims.sort(key=lambda c: (c.paper, c.extractor != "model"))
    for i, c in enumerate(claims, 1):
        c.id = f"C{i}"
    return claims, extractor, calls


# ── 2. Graph ─────────────────────────────────────────────────────────────────

def _same_outcome(a: Claim, b: Claim) -> bool:
    ta, tb = set(a.outcome.split()), set(b.outcome.split())
    return bool(ta & tb)


def build_graph(claims: Sequence[Claim], papers: Optional[Sequence[Dict[str, Any]]] = None) -> List[Edge]:
    """supports / extends / contradicts edges between claims of different papers."""
    years = [p.get("year") for p in (papers or [])]
    edges: List[Edge] = []
    cl = list(claims)
    for i in range(len(cl)):
        for j in range(i + 1, len(cl)):
            a, b = cl[i], cl[j]
            if a.paper == b.paper or a.method != b.method or not _same_outcome(a, b):
                continue
            if a.effect != b.effect:
                where = a.domain if a.domain == b.domain else f"{a.domain} vs {b.domain}"
                edges.append(Edge(a.id, b.id, "contradicts",
                                  f"{a.method} {a.effect} vs {b.effect} {a.outcome} ({where})"))
            elif a.domain == b.domain:
                edges.append(Edge(a.id, b.id, "supports", f"both: {a.method} {a.effect} {a.outcome}"))
            else:
                ya = years[a.paper] if a.paper < len(years) else None
                yb = years[b.paper] if b.paper < len(years) else None
                src, dst = (a, b) if (ya or 0) <= (yb or 0) else (b, a)
                edges.append(Edge(src.id, dst.id, "extends",
                                  f"{a.method} {a.effect} {a.outcome}: {src.domain} → {dst.domain}"))
    return edges


def build_matrix(claims: Sequence[Claim]) -> Dict[str, Dict[str, int]]:
    m: Dict[str, Dict[str, int]] = {}
    for c in claims:
        m.setdefault(c.domain, {}).setdefault(c.method, 0)
        m[c.domain][c.method] += 1
    return m


# ── 3. Gaps ──────────────────────────────────────────────────────────────────

_EFFECT_WORD = {"increases": "increases", "decreases": "reduces", "no_effect": "does not change"}
_EFFECT_BASE = {"increases": "increase", "decreases": "reduce", "no_effect": "change"}


def _and(items: Sequence[str]) -> str:
    items = list(items)
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _relevance(papers: Sequence[Dict[str, Any]], idx: Iterable[int]) -> float:
    sims = [float(papers[i].get("similarity") or 0.0) for i in idx if 0 <= i < len(papers)]
    return sum(sims) / len(sims) if sims else 0.0


def find_gaps(claims: Sequence[Claim], edges: Sequence[Edge], papers: Sequence[Dict[str, Any]],
              topic: str = "", max_gaps: int = 8) -> List[Gap]:
    by_id = {c.id: c for c in claims}
    gaps: List[Gap] = []

    # (a) contradictions, one gap per (method, outcome, paper pair)
    seen_pairs: set = set()
    for e in edges:
        if e.kind != "contradicts":
            continue
        a, b = by_id[e.src], by_id[e.dst]
        key = (a.method, a.outcome, frozenset((a.paper, b.paper)))
        if key in seen_pairs:
            continue
        seen_pairs.add(key)
        same_domain = a.domain == b.domain
        where = f" in {a.domain}" if same_domain and a.domain != GENERAL_DOMAIN else ""
        statement = (f"Papers disagree on whether {a.method} changes {a.outcome}{where}: "
                     f"one reports it {_EFFECT_WORD[a.effect]} {a.outcome}, another that it "
                     f"{_EFFECT_WORD[b.effect]} it.")
        if same_domain:
            pos = a if a.effect != "no_effect" else b
            question = (f"Under which conditions (data, model size, task setup) does {a.method} "
                        f"{_EFFECT_BASE[pos.effect]} {a.outcome}, and when does it not?")
        else:
            question = (f"Does the effect of {a.method} on {a.outcome} depend on the domain "
                        f"({a.domain} vs {b.domain}), and what property of the domain drives it?")
        score = 0.65 + 0.15 * (1.0 if same_domain else 0.5) + 0.2 * _relevance(papers, (a.paper, b.paper))
        gaps.append(Gap(kind="contradiction", statement=statement, question=question,
                        score=round(min(1.0, score), 3), method=a.method,
                        domain=a.domain if same_domain else f"{a.domain} / {b.domain}",
                        outcome=a.outcome, claims=[a.id, b.id],
                        sources=[_citation(papers[a.paper]), _citation(papers[b.paper])],
                        paper_refs=[a.paper, b.paper]))

    # (b) empty cells: a method reported in other domains, never in this one
    matrix = build_matrix(claims)
    domains = [d for d in matrix if d != GENERAL_DOMAIN]
    method_papers: Dict[str, set] = {}
    method_domains: Dict[str, set] = {}
    domain_papers: Dict[str, set] = {}
    for c in claims:
        method_papers.setdefault(c.method, set()).add(c.paper)
        if c.domain != GENERAL_DOMAIN:
            method_domains.setdefault(c.method, set()).add(c.domain)
        domain_papers.setdefault(c.domain, set()).add(c.paper)
    max_mp = max((len(v) for v in method_papers.values()), default=1)
    max_dp = max((len(domain_papers[d]) for d in domains), default=1)
    cells: List[Gap] = []
    for d in domains:
        for m, mdoms in method_domains.items():
            if matrix[d].get(m) or not (mdoms - {d}):
                continue
            mp = method_papers[m] - domain_papers[d]
            if not mp:
                continue
            breadth = len(mdoms - {d})
            score = 0.25 + 0.25 * math.sqrt((len(mp) / max_mp) * (len(domain_papers[d]) / max_dp)) \
                + 0.1 * min(1.0, (breadth - 1) / 2) + 0.1 * _relevance(papers, list(mp) + list(domain_papers[d]))
            elsewhere = _and(sorted(mdoms - {d})[:3])
            outcomes = sorted({c.outcome for c in claims if c.method == m})[:2]
            refs = sorted(mp)[:2] + sorted(domain_papers[d] - mp)[:2]
            cells.append(Gap(
                kind="empty_cell",
                statement=f"{m.capitalize()} is reported for {elsewhere} but not for {d} in these papers.",
                question=f"Does {m} carry over to {d}" + (f" and change {' or '.join(outcomes)} there?" if outcomes else "?"),
                score=round(min(0.8, score), 3), method=m, domain=d,
                outcome=outcomes[0] if outcomes else "",
                claims=[c.id for c in claims if (c.method == m and c.paper in mp) or c.domain == d][:6],
                sources=[_citation(papers[i]) for i in refs], paper_refs=refs,
                caveat="Not reported in the papers searched; check prior art before calling it new."))
    gaps.extend(cells)
    gaps.sort(key=lambda g: (-g.score, g.kind != "contradiction", g.statement))
    return gaps[:max(0, int(max_gaps))]


# ── Author-stated gaps (any field, no model) ─────────────────────────────────
# The method × domain vocabulary above is ML-only, so outside ML the claim
# graph finds nothing (0 of 10 test topics, 2026-12-23). Authors, though,
# name their field's gaps in plain words in every field: "remains unclear",
# "little is known", "further studies are needed". Each such sentence is
# quoted word for word with its paper, so the gap is checkable by anyone.

_STATED_RE = re.compile(
    r"(?i)\b("
    r"remain(?:s|ed)?\s+(?:largely\s+|still\s+|poorly\s+|relatively\s+)?(?:unclear|unknown|limited|scarce|unexplored|"
    r"understudied|under-?explored|under-?investigated|poorly understood|elusive|uncertain|controversial|debated|"
    r"to be (?:determined|established|elucidated|explored|investigated))"
    r"|(?:is|are|was|were)\s+(?:still\s+|largely\s+|currently\s+)?(?:poorly understood|not well understood|"
    r"understudied|under-?explored|largely unknown)"
    # "lacking / limited / scarce" only when research itself is the subject:
    # "when preexisting studies were lacking" in a results sentence is a
    # finding, but "evidence on X is still limited" is a gap.
    r"|(?:studies|research|evidence|data|knowledge|information|literature|understanding)\s+"
    r"(?:(?:on|about|regarding|of)\s+(?P<subj>[\w\- ]{1,60}?)\s+)?(?:is|are|remains?)\s+(?:still\s+|currently\s+)?"
    r"(?:lacking|scarce|limited|sparse)"
    r"|little\s+(?:is|was|has been)\s+(?:known|reported|studied|done)"
    r"|(?:few|no|limited|scarce)\s+(?:prior\s+|previous\s+|empirical\s+)?(?:studies|research|data|evidence|work)\s+"
    r"(?:has|have|is|are|exist|exists|on|examin\w+|investigat\w+|address\w*|explor\w+|assess\w*)"
    r"|(?:further|more|future|additional)\s+(?:research|studies|work|investigation|trials)\s+"
    r"(?:is|are|will be)?\s*(?:needed|required|warranted|should)"
    r"|(?:has|have)\s+(?:not\s+(?:yet\s+)?been|rarely\s+been|seldom\s+been)\s+"
    r"(?:studied|explored|examined|investigated|addressed|assessed|evaluated|quantified|reported)"
    r"|(?:is|are)\s+yet\s+to\s+be"
    r"|(?:a|the)\s+(?:lack|paucity|scarcity|dearth|absence)\s+of"
    r"|(?:research|knowledge|evidence)\s+gaps?\s+(?:remain|exist|persist|include)\w*"
    r"|gaps?\s+in\s+(?:the\s+)?(?:literature|knowledge|research|evidence|understanding)"
    r")\b")

_FUTURE_RE = re.compile(r"(?i)\b(future|further|additional|more)\s+(research|studies|work|investigation|trials)\b")


_INT = r"(?:(?:still|currently|very|extremely|relatively|completely|largely|rather|severely|particularly|surprisingly|generally|quite)\s+)*"
_EXTRA_RE = re.compile(r"(?i)\b("
  # A/B: research-subject + intensifiers + wider prepositions
  r"(?:studies|research|evidence|data|knowledge|information|literature|understanding)\s+"
  r"(?:(?:on|about|regarding|concerning|of|from|in|for|into)\s+[\w\-,() ]{1,80}?\s+)?(?:is|are|remains?|has been|have been)\s+" + _INT +
  r"(?:lacking|scarce|limited|sparse|insufficient|fragmented|incomplete|inconclusive|inconsistent)"
  # C
  r"|remain(?:s|ed)?\s+" + _INT + r"(?:insufficiently|poorly|rarely|seldom|little)\s+(?:studied|understood|explored|investigated|characteri[sz]ed|quantified|known|documented)"
  r"|remain(?:s|ed)?\s+(?:a\s+(?:mystery|open\s+question|matter\s+of\s+debate)|an\s+open\s+(?:question|issue|problem)|unresolved|unanswered|underutili[sz]ed|unaddressed|"
  r"to\s+be\s+(?:solved|addressed|resolved|clarified|tested|answered|understood|quantified))"
  # D
  r"|(?:is|are|was|were|remains?)\s+(?:often\s+|largely\s+|generally\s+|frequently\s+|usually\s+)?(?:overlooked|neglected|underutili[sz]ed|under-utili[sz]ed|ignored)\b"
  # E
  r"|there\s+(?:is|remains|exists)\s+(?:still\s+)?(?:an?\s+)?(?:urgent\s+|pressing\s+|clear\s+|significant\s+|critical\s+|great\s+)?(?:need\s+(?:for|to)|gap|paucity|dearth)"
  r"|(?:an?|the)\s+(?:\w+\s+)?gap\s+(?:exists|remains|persists)"
  r"|there\s+is\s+(?:still\s+)?(?:scarce|limited|little|insufficient)\s+(?:literature|research|evidence|data|knowledge)"
  # F
  r"|(?:research|studies|work|investigation)\s+(?:into|on|of|that|to)\s+[^.]{3,100}?\s+(?:is|are)\s+(?:urgently\s+|still\s+)?(?:needed|required|warranted)"
  r"|(?:need|needs)\s+(?:further|more|additional)\s+(?:research|study|studies|investigation)"
  # G
  r"|only\s+(?:a\s+)?few\s+(?:studies|reports|works)"
  # I
  r"|(?:it\s+is|is|are)\s+(?:seldom|rarely)\s+(?:reported|studied|examined|investigated|considered)"
  # J
  r"|(?:we|researchers)\s+(?:also\s+|still\s+)?need\s+to\s+(?:understand|know|learn|examine|investigate|determine)"
  # K
  r"|future\s+(?:work|research|studies)\s+(?:could|should|must|might|may|need\s+to)\s+(?:consider|focus|address|examine|explore|investigate|include|assess)"
  r"|in\s+future\s+studies\s+we\s+(?:advocate|recommend|suggest)"
  # L
  r"|(?:previous|prior|existing|most|nearly\s+all|many)\s+(?:works?|studies|research|approaches|methods)\b[^.]{0,120}?\b(?:neglect\w*|overlook\w*|ignor\w*|fail\s+to)"
  r")")

_RESEARCH_NOUN = re.compile(r"(?i)^\W*(?:\S+\s+){0,5}?(?:studies|study|research|data|evidence|knowledge|understanding|information|"
  r"analys\w+|consensus|standard\w*|guideline\w*|reporting|comparative|longitudinal|systematic|focused|empirical|validated|"
  r"rigorous|long-term|large-scale|trials?|methods?|methodolog\w*|framework\w*|benchmark\w*|testing|protocols?|investigation\w*|data\s*sets?|datasets?|monitoring|assessment\w*)\b")
_LACK = re.compile(r"(?i)\b(?:a|the)\s+(?:lack|paucity|scarcity|dearth|absence)\s+of\b")
_FINDING_BEFORE = re.compile(r"(?i)\b(?:reported|found|showed|revealed|included?|includes|barriers?|concerns?|complained|perceived|cited|mentioned)\b[^.]{0,80}$")
_META = re.compile(r"(?i)("
  r"\b(?:this|our|the\s+present|the\s+current)\s+(?:study|review|paper|article|work|survey|research)\b[^.]{0,60}\b(?:address|fill|bridg|identif|summar|highlight|outlin|discuss|aim)\w*\b[^.]{0,80}\bgaps?\b"
  r"|\b(?:to|aims?\s+to|aimed\s+to|tries\s+to|seeks?\s+to)\s+(?:fill|bridge|address|identify|close)\b[^.]{0,40}\bgaps?\b"
  r"|\bgaps?\b[^.]{0,80}\b(?:are|is|were|was)\s+(?:identified|summari[sz]ed|discussed|highlighted|outlined|proposed|presented|reviewed)"
  r"|\b(?:identify|summari[sz]e|outline|discuss)\w*\s+(?:the\s+)?(?:key\s+|critical\s+|main\s+)?(?:research\s+|knowledge\s+)?gaps?\b"
  r")")



def gap_cue(sentence: str) -> "Optional[re.Match[str]]":
    """The gap cue in a sentence, or None. "A lack of X" counts only when X
    is research itself (studies, data, standards …) and no finding verb
    leads into it: "students reported a lack of oral feedback" is a result,
    not a gap in the literature."""
    for rx in (_STATED_RE, _EXTRA_RE):
        for m in rx.finditer(sentence):
            if _LACK.match(m.group(0)):
                if not _RESEARCH_NOUN.match(sentence[m.end():]):
                    continue
                if _FINDING_BEFORE.search(sentence[: m.start()]):
                    continue
            # "…can abstain when evidence is insufficient" describes a
            # condition, not a gap in the literature.
            if _CONDITIONAL.search(sentence[: m.start()]):
                continue
            return m
    return None


_CONDITIONAL = re.compile(r"(?i)\b(?:when|whenever|if|where|unless|in case)\b[^,;.]{0,60}$")
_NOT_A_GAP = re.compile(
    r"(?i)\b(?:we|this (?:paper|study|work|article)|the (?:paper|authors))\s+(?:propose|present|introduce|develop|describe)"
    r"|\b(?:key|main|major|our)\s+contributions?\b"
    r"|^\s*(?:objective|objectives|aim|aims|purpose|background)\s*:"
    r"|\bidentification\s+of\s+(?:\w+\s+){0,4}gaps?\b"
    r"|\bidentify\s+(?:\w+\s+){0,3}gaps?\s*(?:[.,;]|$|and\b)"
    r"|\b(?:models?|llms?|systems?|students?|patients?|users?|participants?|teachers?)\b[^.]{0,40}\bsuffer\b")


def is_meta(sentence: str) -> bool:
    """A sentence that only points at gaps ("key gaps are identified",
    "this review aims to fill research gaps") without naming one."""
    return bool(_META.search(sentence) or _NOT_A_GAP.search(sentence))


def _topic_weights(topic: str, papers: Sequence[Dict[str, Any]]) -> Dict[str, int]:
    """Topic word → 1 + number of retrieved papers containing it, so the
    words the field's papers actually use count most."""
    tw = _topic_words(topic)
    docs = [{_stem(w) for w in _tokens(str(p.get("title") or "") + " " + str(p.get("abstract_long") or p.get("abstract") or ""))}
            for p in papers]
    return {w: 1 + sum(1 for d in docs if w in d) for w in tw}


def _weighted_rel(text: str, wts: Dict[str, int]) -> float:
    if not wts:
        return 1.0
    have = {_stem(w) for w in _tokens(text)}
    return sum(v for w, v in wts.items() if w in have) / (sum(wts.values()) or 1)


_REPOSITORY_DOI = re.compile(r"(?i)10\.5281/zenodo|10\.6084/m9\.figshare|10\.2139/ssrn|10\.31219/osf|10\.20944/preprints")


def source_trust(p: Dict[str, Any]) -> str:
    """'' for an ordinary record; "repository" for an unreviewed upload
    (Zenodo, Figshare, SSRN, OSF, Preprints.org); "preprint" for arXiv;
    "implausible" for a repository record dated before the repository
    could have issued it (a Zenodo DOI with year < 2014), which is how
    machine-made filler records showed up in the 2026-12-23 audit."""
    doi = str(p.get("doi") or p.get("url") or "").lower()
    if _REPOSITORY_DOI.search(doi):
        if "zenodo" in doi and isinstance(p.get("year"), int) and p["year"] < 2014:
            return "implausible"
        return "repository"
    if "arxiv" in doi or str(p.get("source") or "").lower() == "arxiv":
        return "preprint"
    return ""


def _topic_words(topic: str) -> List[str]:
    return [_stem(w) for w in _tokens(topic) if w not in _STOP and len(w) > 2]


def _on_topic(text: str, topic_words: Sequence[str]) -> float:
    if not topic_words:
        return 1.0
    have = {_stem(w) for w in _tokens(text)}
    return sum(1 for w in topic_words if w in have) / len(topic_words)


_LEAD_JUNK = re.compile(r"(?i)^(?:(?:or|and|been|being|be|that|there|it|also|only|very|still|known|done|reported|"
                        r"regarding|our|we|more about|the status of|owing to)\s+)+")
_TRAIL_JUNK = re.compile(r"(?i)(?:\s+(?:as|and|or|of|the|a|an|from|on|in|for|to|by|with|using|this|that|these|based|such|"
                         r"is|are|was|were|among|across|into|than|which|their|its))+$")
_VERBISH = re.compile(r"(?i)\b(?:is|are|was|were|has|have|had|will|can|could|may|might|should|would|did|does|lacks?|"
                      r"leads?|requires?|remains?|shows?|suggests?|focus|consider)\b")


def clean_phrase(cand: str) -> str:
    """A short noun phrase for the gap, or "" when the cut is not clean
    enough to show (a fragment, a clause with a verb, a single word). An
    empty phrase is honest: the full quoted sentence is always shown."""
    cand = re.sub(r"\s+", " ", str(cand or "")).strip(" ,;:-.")
    cand = _LEAD_JUNK.sub("", cand)
    words = cand.split()[:10]
    cand = _TRAIL_JUNK.sub("", " ".join(words)).strip(" ,;:-")
    if len(cand.split()) < 2 or _VERBISH.search(cand):
        return ""
    return cand


_BEFORE_CUE = re.compile(r"(?i)^(remain|is|are|was|were|has|have|yet)\b")
_LEAD_CLAUSE = re.compile(r"(?i)^(?:although|while|whereas|though|despite|even though|since|because)\b[^,]*,\s*")
_PRONOUN = re.compile(r"(?i)^(?:their|its|these|this|those|such)\s+")


def _gap_phrase(sentence: str, m: "re.Match[str]") -> str:
    """The thing the gap is about. For "X remains unclear / has not been
    studied" it is the clause before the cue; for "little is known about X",
    "a lack of X", "gaps remain, including X" it is what follows."""
    cue = m.group(1)
    subj = m.groupdict().get("subj")
    if subj and len(subj.split()) >= 2:
        return clean_phrase(subj)
    before = sentence[: m.start()].strip(" ,;:-")
    after = sentence[m.end():].strip(" ,;:-.")
    before = re.split(r"(?i)\b(?:however|but|yet|nevertheless|still|thus|therefore)\b[, ]*", before)[-1]
    before = _LEAD_CLAUSE.sub("", before).strip(" ,;:-")
    before = re.sub(r"(?i)^(?:the\s+)?(?:understanding|knowledge|evidence|role|roles|impact|effects?)\s+(?:of|on|about)\s+",
                    "", before)
    after = re.sub(r"(?i)^(?:remain|remains|exist|exists)?[, ]*(?:including|such as|in|regarding|about|on|of|"
                   r"to|for|into|whether|how|the|is|are|needed|required|warranted)\s+", "", after)
    after = re.sub(r"(?i)^(?:the\s+need\s+for|needed|required)\s+", "", after)
    after = re.sub(r"(?i)^(?:to\s+)?(?:better\s+)?(?:examine|explore|assess|investigate|determine|evaluate|"
                   r"understand|clarify|establish|elucidate|confirm)\s+", "", after)
    if _BEFORE_CUE.match(cue) and len(before.split()) >= 2:
        cand = before
    elif len(after.split()) >= 2:
        cand = after
    else:
        cand = before
    cand = re.split(r"[.;]|,\s+(?:and|but|which|while)\b", cand)[0]
    cand = _PRONOUN.sub("", cand.strip())
    return clean_phrase(cand)


def stated_gaps(papers: Sequence[Dict[str, Any]], topic: str = "", max_gaps: int = 8,
                min_topic: float = 0.5) -> List[Gap]:
    """Gaps the papers' own authors state, each quoting its sentence.

    A gap stated in the opening (background) part of an abstract is one the
    paper itself sets out to address, so it is kept with a "partly filled"
    caveat; one stated near the end (limitations / future work) is still
    open after that paper. Dropped: off-topic sentences (weighted share of
    topic words below `min_topic`), sentences that only point at gaps
    without naming one, "lack of" inside a finding, and records with an
    impossible date. Unreviewed repository uploads rank last. Near-identical
    gaps from several papers merge, listing every source."""
    wts = _topic_weights(topic, papers)
    found: List[Tuple[float, Gap, set]] = []
    for pi, p in enumerate(papers):
        trust = source_trust(p)
        if trust == "implausible":
            continue
        text = str(p.get("abstract_long") or p.get("abstract") or "")
        sents = _sentences(text)
        n = len(sents)
        for si, sent in enumerate(sents):
            m = gap_cue(sent)
            if not m or is_meta(sent):
                continue
            rel = _weighted_rel(sent + " " + str(p.get("title") or ""), wts)
            if rel < min_topic:
                continue
            position = si / max(1, n - 1) if n > 1 else 1.0
            background = position < 0.4 and not _FUTURE_RE.search(sent)
            phrase = _gap_phrase(sent, m)
            yr = f" ({p['year']})" if p.get("year") else ""
            caveat = (f"Stated in the background of this paper{yr}; the paper itself may address part of it."
                      if background else
                      f"Stated by the authors as still open{yr}. Later work may have filled it.")
            if trust == "repository":
                caveat += " Source is an unreviewed repository upload."
            score = 0.45 + 0.25 * rel + (0.0 if background else 0.15) \
                + 0.15 * float(p.get("similarity") or 0.0) - (0.3 if trust == "repository" else 0.0)
            src = _citation(p)
            if trust:
                src["trust"] = trust
            g = Gap(kind="stated", statement=sent[:400], question=f"What explains {phrase}?" if phrase else "",
                    score=round(max(0.05, min(0.95, score)), 3), method="", domain="", outcome=phrase,
                    claims=[], sources=[src], paper_refs=[pi], caveat=caveat)
            g.status = "background" if background else "open"
            found.append((score, g, {_stem(w) for w in _tokens(phrase) if w not in _STOP}))
    found.sort(key=lambda x: -x[0])
    merged: List[Tuple[Gap, set]] = []
    for score, g, words in found:
        twin = None
        for mg, mw in merged:
            if words and mw and len(words & mw) / max(1, min(len(words), len(mw))) >= 0.6:
                twin = mg
                break
        if twin is not None:
            if g.paper_refs[0] not in twin.paper_refs:
                twin.paper_refs.append(g.paper_refs[0])
                twin.sources.extend(g.sources)
                twin.score = round(min(0.99, twin.score + 0.05), 3)
            continue
        merged.append((g, words))
    return [g for g, _ in merged][:max(0, int(max_gaps))]


# ── Orchestration ────────────────────────────────────────────────────────────

def _default_queries(topic: str) -> List[str]:
    t = re.sub(r"\s+", " ", str(topic or "")).strip()
    return [t] if t else []


def mine_gaps(topic: str, papers: Optional[Sequence[Dict[str, Any]]] = None, *, tool: Any = None,
              client: Any = None, queries: Optional[Sequence[str]] = None, limit: int = 10,
              max_gaps: int = 8, include_stated: bool = True) -> GapReport:
    """Mine gaps for `topic`.

    papers   papers already in hand (the dicts LiteratureTool.search returns);
             when None, `tool.search` is called for each query (default: the topic).
    client   any provider client with .call(system=, user=); None = heuristic only.
    Never raises; problems land in report.notes."""
    report = GapReport(topic=str(topic or ""))
    plist: List[Dict[str, Any]] = [dict(p) for p in (papers or []) if isinstance(p, dict)]
    if papers is None and tool is not None:
        for q in (queries or _default_queries(topic)):
            try:
                found = tool.search(q, limit=limit, agent="gap_miner", purpose="gap mining")
            except Exception as e:  # noqa: BLE001
                report.notes.append(f"search failed: {type(e).__name__}")
                continue
            try:
                from literature import merge
                plist = merge(plist, found, cap=limit)
            except Exception:  # noqa: BLE001
                plist = (plist + list(found))[:limit]
    # Drop papers without a title; keep order so [P#] stays stable.
    report.papers = [p for p in plist if str(p.get("title") or "").strip()][:max(1, int(limit))]
    if not report.papers:
        report.notes.append("no papers to mine")
        return report
    if not any(p.get("abstract") for p in report.papers):
        report.notes.append("papers have no abstracts; claims come from titles only")
    try:
        report.claims, report.extractor, report.llm_calls = extract_claims(report.papers, client, topic)
        report.edges = build_graph(report.claims, report.papers)
        report.matrix = build_matrix(report.claims)
        report.gaps = find_gaps(report.claims, report.edges, report.papers, topic, max_gaps)
    except Exception as e:  # noqa: BLE001 — gap mining must never sink a run
        report.notes.append(f"gap mining failed: {type(e).__name__}: {str(e)[:120]}")
    if include_stated and len(report.gaps) < max_gaps:
        try:
            have = {g.statement for g in report.gaps}
            extra = [g for g in stated_gaps(report.papers, topic, max_gaps) if g.statement not in have]
            report.gaps = (report.gaps + extra)[:max(0, int(max_gaps))]
        except Exception as e:  # noqa: BLE001
            report.notes.append(f"stated gaps failed: {type(e).__name__}")
    if report.papers and not report.gaps:
        report.notes.append("no contradictions or empty cells in these papers")
    return report
