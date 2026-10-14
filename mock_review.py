"""
mock_review.py — a venue-style mock review panel for an idea, and a
rebuttal coach that turns review comments into a point-by-point draft.

⚠️ Same framing as acceptance_predictor.py: these are simulated reviewers.
Their scores are not real acceptance odds and the review forms are "in the
style of" each venue family, not the venues' official forms. Use them to
find the holes in an idea before real reviewers do.

Two modes, like the Reviewer Lens:
  - heuristic (default, no key): reviewers are built from the idea's probe
    scores and the venue profile in acceptance_predictor. Each reviewer
    weighs a different set of features, so they disagree the way a real
    panel does. Deterministic.
  - llm: one call per reviewer (plus one for the rebuttal). Any failure
    falls back to the heuristic for that reviewer, flagged in `error`.

Public API:
    REVIEW_FORMS, PERSONAS, CAVEAT
    form_for(venue)                                     → dict
    mock_review(idea, venue, n_reviewers=3, client=None) → MockReview
    extract_concerns(text)                              → list[str]
    coach_rebuttal(idea, reviews, venue, client=None)   → Rebuttal
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from acceptance_predictor import (
    VENUE_PROFILES, _extract_features, _parse_llm_json, heuristic_score,
)

CAVEAT = (
    "Simulated reviewers. Scores are not real acceptance odds, and the forms "
    "only follow each venue family's style."
)

# ── Review forms (style of each venue family) ───────────────────────────────
# subscores: name → (max, features that drive it)
REVIEW_FORMS: Dict[str, Dict[str, Any]] = {
    "openreview_ml": {
        "label": "OpenReview ML style (NeurIPS / ICML / ICLR / AISTATS)",
        "subscores": {
            "soundness": (4, ("testability", "specificity", "risk_balance", "execution_signal")),
            "presentation": (4, ("clarity", "specificity")),
            "contribution": (4, ("novelty", "significance", "novelty_match")),
        },
        "rating_max": 10, "accept_at": 6, "borderline_at": 5,
        "confidence_max": 5,
    },
    "acl_arr": {
        "label": "ACL Rolling Review style (ACL / EMNLP)",
        "subscores": {
            "soundness": (5, ("testability", "specificity", "dataset", "execution_signal")),
            "excitement": (5, ("novelty", "significance", "novelty_match")),
        },
        "rating_max": 5, "accept_at": 3.5, "borderline_at": 3,
        "confidence_max": 5,
    },
    "conference": {
        "label": "General conference style (AAAI / IJCAI / CVPR / KDD / ML4H)",
        "subscores": {
            "originality": (4, ("novelty", "novelty_match")),
            "quality": (4, ("testability", "specificity", "constraint", "execution_signal")),
            "clarity": (4, ("clarity",)),
            "significance": (4, ("significance", "scalability", "methodology_match")),
        },
        "rating_max": 10, "accept_at": 6, "borderline_at": 5,
        "confidence_max": 5,
    },
    "workshop": {
        "label": "Workshop style",
        "subscores": {
            "relevance": (5, ("methodology_match", "significance")),
            "quality": (5, ("testability", "specificity", "clarity")),
        },
        "rating_max": 5, "accept_at": 3, "borderline_at": 2.5,
        "confidence_max": 5,
    },
}
_VENUE_FORM = {
    "NeurIPS": "openreview_ml", "ICML": "openreview_ml", "ICLR": "openreview_ml",
    "AISTATS": "openreview_ml", "ACL": "acl_arr", "EMNLP": "acl_arr",
    "Workshop": "workshop",
}


def form_for(venue: str) -> Dict[str, Any]:
    return REVIEW_FORMS[_VENUE_FORM.get(venue, "conference")]


# ── Personas ────────────────────────────────────────────────────────────────
# (name, focus sentence, features they weigh, harshness offset)
PERSONAS: List[Tuple[str, str, Tuple[str, ...], float]] = [
    ("Methodologist", "experimental rigor, falsifiability and feasibility",
     ("testability", "specificity", "risk_balance", "constraint", "execution_signal"), 0.0),
    ("Domain expert", "novelty, positioning against prior work and significance",
     ("novelty", "significance", "novelty_match", "methodology_match"), 0.0),
    ("Practitioner", "clarity, scalability, data and code availability",
     ("clarity", "scalability", "code", "dataset"), 0.0),
    ("Skeptic", "anything that could sink the paper",
     ("novelty", "significance", "specificity", "testability", "scalability",
      "dataset", "constraint", "execution_signal"), -0.1),
]

# feature → (weak sentence, strong sentence, question when weak)
_FEATURE_TEXT: Dict[str, Tuple[str, str, str]] = {
    "novelty": ("The core idea looks close to existing work; the paper must say exactly what is new.",
                "The central idea is new relative to the work I know.",
                "What is the closest prior work, and what can your method do that it can't?"),
    "significance": ("It's unclear the problem matters enough; who would change what they do if this works?",
                     "If it works, this matters to a broad part of the community.",
                     "Which downstream task or decision improves if your hypothesis holds?"),
    "specificity": ("The method is described at too high a level to reproduce or evaluate.",
                    "The method is concrete enough to implement from the description.",
                    "Can you give the full algorithm, including the key hyperparameters?"),
    "clarity": ("The motivation and contributions are hard to follow.",
                "Clearly motivated and easy to follow.",
                "Can you state the contributions in three bullet points?"),
    "testability": ("The hypothesis isn't falsifiable as written.",
                    "The hypothesis is stated so that it can clearly fail.",
                    "What result would show your hypothesis is wrong?"),
    "scalability": ("It isn't clear the approach scales beyond a small setting.",
                    "The approach should scale to realistic problem sizes.",
                    "How does cost grow with problem size?"),
    "risk_balance": ("The plan has a single point of failure and no fallback.",
                     "Risks are acknowledged, with sensible fallbacks.",
                     "What happens if the main assumption fails?"),
    "code": ("Implementation details are thin.",
             "Straightforward to implement.",
             "Will you release code?"),
    "dataset": ("The data needed isn't specified or isn't available.",
                "Uses data that is available and appropriate.",
                "Which dataset exactly, and is it public?"),
    "constraint": ("The compute or resource budget looks unrealistic.",
                   "Feasible within a typical lab's resources.",
                   "What compute budget do the experiments need?"),
    "novelty_match": ("The contribution feels incremental for {venue}'s bar.",
                      "The level of novelty fits what {venue} looks for.",
                      "Why is this a {venue} paper rather than a workshop paper?"),
    "methodology_match": ("This type of contribution is a weaker fit for {venue}.",
                          "The type of contribution fits {venue} well.",
                          "Which part of the {venue} community is the main audience?"),
    "execution_signal": ("There's no pilot evidence that the effect exists.",
                         "Pilot results suggest the effect is real.",
                         "Do you have a pilot result, even a small one?"),
}
_WEAK, _STRONG = 0.42, 0.62


@dataclass
class Review:
    reviewer: str
    focus: str
    summary: str
    strengths: List[str] = field(default_factory=list)
    weaknesses: List[str] = field(default_factory=list)
    questions: List[str] = field(default_factory=list)
    scores: Dict[str, int] = field(default_factory=dict)
    rating: float = 0.0
    confidence: int = 3
    used_llm: bool = False
    error: Optional[str] = None


@dataclass
class MockReview:
    venue: str
    form: str
    reviews: List[Review]
    rating_mean: float
    rating_max: int
    decision: str              # "lean accept" | "borderline" | "lean reject"
    consensus: str             # "agreement" | "split"
    top_concerns: List[str]
    caveat: str = CAVEAT

    @property
    def used_llm(self) -> bool:
        return any(r.used_llm for r in self.reviews)

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["used_llm"] = self.used_llm
        return d

    def to_markdown(self, title: str = "") -> str:
        out = [f"# Mock review: {title or 'idea'} @ {self.venue}", "",
               f"_{self.caveat}_", "",
               f"**Panel:** {self.decision}, mean rating {self.rating_mean:.1f}/{self.rating_max} "
               f"({self.consensus}). Form: {self.form}.", ""]
        if self.top_concerns:
            out += ["## Concerns to fix first", *[f"- {c}" for c in self.top_concerns], ""]
        for r in self.reviews:
            sc = ", ".join(f"{k} {v}" for k, v in r.scores.items())
            out += [f"## {r.reviewer} ({r.focus})",
                    f"Rating {r.rating:g}/{self.rating_max} · confidence {r.confidence} · {sc}", "",
                    r.summary, ""]
            for head, items in (("Strengths", r.strengths), ("Weaknesses", r.weaknesses),
                                ("Questions", r.questions)):
                if items:
                    out += [f"**{head}**", *[f"- {x}" for x in items], ""]
        return "\n".join(out)


def _idea_dict(idea: Any) -> Dict[str, Any]:
    if hasattr(idea, "to_dict"):
        return idea.to_dict()
    return dict(idea) if isinstance(idea, dict) else {}


def _clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def _heuristic_review(d: Dict[str, Any], venue: str, persona, feats, rel: float) -> Review:
    name, focus, keys, harsh = persona
    form = form_for(venue)
    q = sum(feats[k] for k in keys) / len(keys)
    combined = _clamp(0.6 * q + 0.4 * rel + harsh)
    scores = {}
    for sname, (mx, skeys) in form["subscores"].items():
        v = sum(feats[k] for k in skeys) / len(skeys) + harsh
        scores[sname] = int(round(1 + (mx - 1) * _clamp(v)))
    rmax = form["rating_max"]
    rating = round(1 + (rmax - 1) * combined)
    # Confidence: sure when the persona's features agree, unsure when mixed.
    spread = max(feats[k] for k in keys) - min(feats[k] for k in keys)
    confidence = int(round(form["confidence_max"] - 1 - 2 * spread))
    confidence = max(2, min(form["confidence_max"], confidence))

    ranked = sorted(keys, key=lambda k: feats[k])
    fmt = lambda s: s.format(venue=venue)  # noqa: E731
    weaknesses = [fmt(_FEATURE_TEXT[k][0]) for k in ranked if feats[k] <= _WEAK][:3]
    strengths = [fmt(_FEATURE_TEXT[k][1]) for k in reversed(ranked) if feats[k] >= _STRONG][:3]
    questions = [fmt(_FEATURE_TEXT[k][2]) for k in ranked if feats[k] <= _WEAK + 0.08][:2]
    if not weaknesses:
        weaknesses = [fmt(_FEATURE_TEXT[ranked[0]][0])] if combined < 0.6 else []
    if not strengths:
        strengths = ["The direction is reasonable, though nothing in my area stands out yet."]
    if not questions:
        questions = [fmt(_FEATURE_TEXT[ranked[0]][2])]
    title = d.get("title") or "this idea"
    method = (d.get("method") or "").strip().split(". ")[0][:220]
    summary = f"The submission proposes {title}." + (f" {method}." if method else "")
    return Review(reviewer=name, focus=focus, summary=summary, strengths=strengths,
                  weaknesses=weaknesses, questions=questions, scores=scores,
                  rating=float(rating), confidence=confidence)


_LLM_SYSTEM = (
    "You are a reviewer at {venue} ({tier} tier, about {rate}% acceptance). "
    "{desc} Your focus: {focus}. Review the research idea below honestly and "
    "specifically; refer to its actual method and hypothesis. Return ONLY JSON "
    "with keys: summary (1-2 sentences), strengths (2-3 strings), weaknesses "
    "(2-3 strings), questions (1-3 strings), scores (object with integer keys "
    "{subscores}), rating (1-{rmax}), confidence (1-{cmax})."
)


def _llm_review(d, venue, persona, client, fallback: Review) -> Review:
    name, focus, _, _ = persona
    prof, form = VENUE_PROFILES[venue], form_for(venue)
    subs = ", ".join(f"{k} 1-{mx}" for k, (mx, _) in form["subscores"].items())
    system = _LLM_SYSTEM.format(
        venue=venue, tier=prof["tier"], rate=int(prof["acceptance_rate"] * 100),
        desc=prof["description"], focus=focus, subscores=subs,
        rmax=form["rating_max"], cmax=form["confidence_max"],
    )
    user = "IDEA:\n" + json.dumps({k: d.get(k) for k in (
        "title", "motivation", "method", "hypothesis", "expected_outcome",
        "resources", "risk_assessment", "methodology_type", "novelty_level")},
        ensure_ascii=False, default=str)[:4000]
    try:
        resp = client.call(system=system, user=user, max_tokens=900,
                           temperature=0.4, json_mode=True)
    except Exception as e:
        fallback.error = f"LLM call raised: {e!r}; heuristic used"
        return fallback
    parsed = _parse_llm_json(getattr(resp, "text", "")) if getattr(resp, "success", False) else None
    if not parsed or not isinstance(parsed, dict):
        fallback.error = "LLM unavailable or unparseable; heuristic used"
        return fallback

    def _lst(k, n):
        v = parsed.get(k) or []
        v = v if isinstance(v, list) else [v]
        return [str(x)[:300] for x in v if str(x).strip()][:n]

    def _int(v, mx, default):
        try:
            return max(1, min(mx, int(round(float(v)))))
        except (TypeError, ValueError):
            return default

    raw_scores = parsed.get("scores") if isinstance(parsed.get("scores"), dict) else {}
    scores = {k: _int(raw_scores.get(k), mx, fallback.scores.get(k, 1))
              for k, (mx, _) in form["subscores"].items()}
    return Review(
        reviewer=name, focus=focus,
        summary=str(parsed.get("summary") or fallback.summary)[:600],
        strengths=_lst("strengths", 3) or fallback.strengths,
        weaknesses=_lst("weaknesses", 3) or fallback.weaknesses,
        questions=_lst("questions", 3) or fallback.questions,
        scores=scores,
        rating=float(_int(parsed.get("rating"), form["rating_max"], int(fallback.rating))),
        confidence=_int(parsed.get("confidence"), form["confidence_max"], fallback.confidence),
        used_llm=True,
    )


def _words(s: str) -> set:
    return {w for w in re.findall(r"[a-z]{4,}", s.lower())}


def _top_concerns(reviews: Sequence[Review], n: int = 4) -> List[str]:
    """Weaknesses raised by more than one reviewer first, then the rest."""
    items = [(r.reviewer, w) for r in reviews for w in r.weaknesses]
    scored = []
    for i, (who, w) in enumerate(items):
        ws = _words(w)
        echoes = sum(1 for j, (who2, w2) in enumerate(items)
                     if j != i and who2 != who and len(ws & _words(w2)) >= 3)
        scored.append((-echoes, i, w))
    out: List[str] = []
    for _, _, w in sorted(scored):
        if w not in out:
            out.append(w)
    return out[:n]


def mock_review(idea: Any, venue: str = "NeurIPS", n_reviewers: int = 3,
                client: Any = None) -> MockReview:
    if venue not in VENUE_PROFILES:
        raise ValueError(f"unknown venue {venue!r}; available: {sorted(VENUE_PROFILES)}")
    d = _idea_dict(idea)
    prof, form = VENUE_PROFILES[venue], form_for(venue)
    feats = _extract_features(d, prof)
    p = heuristic_score(d, venue).accept_prob
    r = p / max(1e-6, prof["acceptance_rate"])
    rel = r / (1.0 + r)  # 0.5 for an idea at the venue's usual bar
    reviews = []
    for persona in PERSONAS[:max(1, min(n_reviewers, len(PERSONAS)))]:
        rv = _heuristic_review(d, venue, persona, feats, rel)
        if client is not None:
            rv = _llm_review(d, venue, persona, client, rv)
        reviews.append(rv)
    ratings = [rv.rating for rv in reviews]
    mean = sum(ratings) / len(ratings)
    decision = ("lean accept" if mean >= form["accept_at"]
                else "borderline" if mean >= form["borderline_at"] else "lean reject")
    split = (max(ratings) - min(ratings)) >= max(2, form["rating_max"] * 0.3)
    return MockReview(
        venue=venue, form=form["label"], reviews=reviews, rating_mean=mean,
        rating_max=form["rating_max"], decision=decision,
        consensus="split" if split else "agreement",
        top_concerns=_top_concerns(reviews),
    )


# ── Rebuttal coach ──────────────────────────────────────────────────────────

_CUE = re.compile(
    r"\?|\b(unclear|lack|lacks|missing|not|no|should|would like|concern|weak|"
    r"limited|insufficient|why|how|what|which|fails?|doesn't|isn't|needs?)\b", re.I)
_KINDS: List[Tuple[str, re.Pattern]] = [
    ("clarify", re.compile(r"hypothes|falsif|reproduce|contributions? in|unclear|"
                           r"clarif|explain|confus|notation", re.I)),
    ("new_experiment", re.compile(
        r"experiment|baseline|ablation|benchmark|compar(?:e|ison)|empirical|pilot|"
        r"statistic|seeds?\b|evidence", re.I)),
    ("positioning", re.compile(
        r"novel|prior work|related work|already|similar|incremental|cite|existing|"
        r"closest", re.I)),
    ("scope", re.compile(
        r"limitation|scale|scalab|generali|real-world|assumption|budget|compute|"
        r"resource|feasib|fallback|single point", re.I)),
    ("clarify", re.compile(
        r"unclear|clarif|explain|define|notation|confus|follow|detail|describe|"
        r"specif|hypothes|falsif|contribution", re.I)),
]
KIND_LABELS = {
    "new_experiment": "Needs a new result",
    "positioning": "Positioning vs prior work",
    "scope": "Scope or limitation",
    "clarify": "Clarification",
}


@dataclass
class RebuttalPoint:
    concern: str
    kind: str
    priority: str          # "high" | "medium"
    response: str
    reviewers: List[str] = field(default_factory=list)


@dataclass
class Rebuttal:
    venue: str
    opening: str
    points: List[RebuttalPoint]
    used_llm: bool = False
    error: Optional[str] = None

    @property
    def char_count(self) -> int:
        return len(self.to_markdown())

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["char_count"] = self.char_count
        return d

    def to_markdown(self) -> str:
        out = [self.opening, ""]
        for i, p in enumerate(self.points, 1):
            who = f" ({', '.join(p.reviewers)})" if p.reviewers else ""
            out += [f"**{i}. {p.concern}**{who}", "", p.response, ""]
        return "\n".join(out).strip() + "\n"


_SENT = re.compile(r"(?<=[.?!])(?<!al\.)(?<!e\.g\.)(?<!i\.e\.)\s+")
# Each heuristic question pairs with one weakness; a rebuttal answers the pair once.
_QUESTION_OF = {q: w for w, _, q in _FEATURE_TEXT.values()}


def extract_concerns(text: str, limit: int = 15) -> List[str]:
    """Pull individual concerns out of pasted review text: bullet or
    numbered lines, otherwise sentences that read like a criticism."""
    out: List[str] = []
    for line in (text or "").splitlines():
        line = line.strip()
        if not line or re.match(r"^(reviewer|review|summary|strengths?|rating|score|confidence)\b[^a-z]*$",
                                line, re.I):
            continue
        bullet = re.match(r"^(?:[-*•]|\(?\d+[.)]|\(?[a-z][.)])\s+(.*)$", line)
        parts = [bullet.group(1)] if bullet else _SENT.split(line)
        for s in parts:
            s = s.strip()
            if len(s.split()) >= 5 and (bullet or _CUE.search(s)) and s not in out:
                out.append(s)
    return out[:limit]


def _kind(concern: str) -> str:
    for k, pat in _KINDS:
        if pat.search(concern):
            return k
    return "clarify"


def _draft(kind: str, concern: str, d: Dict[str, Any]) -> str:
    method = (d.get("method") or "").strip().split(". ")[0][:200]
    hyp = (d.get("hypothesis") or "").strip()[:240]
    if kind == "new_experiment":
        return ("Thank you for this suggestion. We ran [EXPERIMENT: the baseline or "
                "ablation asked for] on [DATASET]. Result: [NUMBERS, with variance over "
                "seeds]. This shows [CONCLUSION], which addresses the concern directly. "
                "We will add it to Section [N].")
    if kind == "positioning":
        return ("The closest prior work is [CITE]. Our approach differs"
                + (f": {method[0].lower() + method[1:]}" if method else " in [KEY DIFFERENCE]")
                + ". Concretely, [CITE] cannot [CAPABILITY], while ours [WHAT IT ADDS]. "
                "We will add this comparison to the related work.")
    if kind == "scope":
        return ("This is a fair point. Our claims are limited to [SCOPE], and we have "
                "added this to the Limitations section. [IF YOU HAVE ONE: a scaling or "
                "robustness result showing ...].")
    if hyp and re.search(r"hypothes|falsif|fail|wrong", concern, re.I):
        return (f"Our hypothesis is: {hyp} It would be refuted if [RESULT THAT WOULD "
                "SHOW IT WRONG]. We have stated this explicitly in Section [N].")
    return ("Thank you; we agree this was unclear. To clarify: [ONE-PARAGRAPH ANSWER]. "
            "We have revised Section [N] to say this explicitly.")


_REBUTTAL_SYSTEM = (
    "You coach authors writing a rebuttal for {venue}. For each reviewer concern, "
    "classify it as new_experiment, positioning, scope or clarify, and draft a short, "
    "polite, specific response grounded in the idea. Never invent results: put any "
    "number or citation the authors must supply in [BRACKETS]. Return ONLY JSON: "
    '{{"points": [{{"concern": str, "kind": str, "response": str}}]}} in the same '
    "order as the concerns."
)


def _norm_q(s: str) -> str:
    return re.sub(r"\W+", " ", s.lower()).strip()


def _unformat(text: str) -> str:
    """Map a venue-formatted question back to its _FEATURE_TEXT template."""
    for q in _QUESTION_OF:
        pat = re.escape(q).replace(re.escape("{venue}"), ".+?")
        if re.fullmatch(pat, text):
            return q
    return text


def _gather(reviews: Union[MockReview, str, Sequence[str]]) -> List[Tuple[str, List[str]]]:
    """(concern, reviewers who raised it), merging near-duplicates."""
    raw: List[Tuple[str, str]] = []
    if isinstance(reviews, MockReview):
        for r in reviews.reviews:
            raw += [(w, r.reviewer) for w in r.weaknesses]
        stated = {_norm_q(w) for w, _ in raw}
        for r in reviews.reviews:
            raw += [(q, r.reviewer) for q in r.questions
                    if _norm_q(_QUESTION_OF.get(_unformat(q), "").format(venue=reviews.venue)) not in stated]
    elif isinstance(reviews, str):
        raw = [(c, "") for c in extract_concerns(reviews)]
    else:
        raw = [(str(c), "") for c in reviews if str(c).strip()]
    merged: List[Tuple[str, List[str]]] = []
    for c, who in raw:
        for i, (m, whos) in enumerate(merged):
            if c == m or len(_words(c) & _words(m)) >= 4:
                if who and who not in whos:
                    whos.append(who)
                break
        else:
            merged.append((c, [who] if who else []))
    return merged


def coach_rebuttal(idea: Any, reviews: Union[MockReview, str, Sequence[str]],
                   venue: str = "NeurIPS", client: Any = None,
                   max_points: int = 10) -> Rebuttal:
    d = _idea_dict(idea)
    concerns = _gather(reviews)
    points = []
    for c, who in concerns:
        k = _kind(c)
        high = k in ("new_experiment", "positioning") or len(who) > 1
        points.append(RebuttalPoint(concern=c, kind=k, priority="high" if high else "medium",
                                    response=_draft(k, c, d), reviewers=who))
    points.sort(key=lambda p: (p.priority != "high", -len(p.reviewers)))
    points = points[:max_points]
    used_llm, error = False, None
    if client is not None and points:
        try:
            resp = client.call(
                system=_REBUTTAL_SYSTEM.format(venue=venue),
                user=json.dumps({"idea": {k: d.get(k) for k in ("title", "method", "hypothesis",
                                                                 "expected_outcome")},
                                 "concerns": [p.concern for p in points]},
                                ensure_ascii=False, default=str)[:6000],
                max_tokens=1800, temperature=0.3, json_mode=True,
            )
            parsed = _parse_llm_json(getattr(resp, "text", "")) if getattr(resp, "success", False) else None
            got = (parsed or {}).get("points") if isinstance(parsed, dict) else None
            if isinstance(got, list) and got:
                for p, g in zip(points, got):
                    if isinstance(g, dict) and str(g.get("response") or "").strip():
                        p.response = str(g["response"])[:1500]
                        if g.get("kind") in KIND_LABELS:
                            p.kind = g["kind"]
                used_llm = True
            else:
                error = "LLM unavailable or unparseable; template drafts used"
        except Exception as e:
            error = f"LLM call raised: {e!r}; template drafts used"
    heads = "; ".join(f"({i}) {p.concern.rstrip('.?')[:70]}" for i, p in enumerate(points[:3], 1))
    opening = ("We thank the reviewers for their careful reading and useful comments."
               + (f" We address the main concerns first: {heads}." if heads else ""))
    return Rebuttal(venue=venue, opening=opening, points=points, used_llm=used_llm, error=error)


# ── UI ──────────────────────────────────────────────────────────────────────

def render_panel(st, ideas: Sequence[Dict[str, Any]], venue: str, client: Any = None) -> None:
    """Mock review + rebuttal coach for one idea, inside the Reviewer Lens."""
    if not ideas:
        return
    ranked = sorted(ideas, key=lambda x: x.get("quality_score", 0), reverse=True)[:30]
    titles = [i.get("title") or f"Idea {n + 1}" for n, i in enumerate(ranked)]
    c1, c2 = st.columns([3, 1])
    pick = c1.selectbox("Idea to review", range(len(ranked)),
                        format_func=lambda n: titles[n], key="mr_idea")
    n_rev = c2.number_input("Reviewers", min_value=1, max_value=len(PERSONAS),
                            value=3, step=1, key="mr_n")
    idea = ranked[int(pick)]
    # Key on the idea itself, not its list position: re-ranking or adding
    # ideas must not show one idea's review under another's title.
    idea_id = hashlib.sha1(json.dumps(
        [idea.get("title"), idea.get("method") or idea.get("description")],
        default=str).encode("utf-8")).hexdigest()[:12]
    state_key = f"_mr_{venue}_{idea_id}_{int(n_rev)}_{bool(client)}"
    if st.button(f"🧑‍⚖️ Run a mock {venue} review", key="mr_run", use_container_width=True):
        with st.spinner("Reviewers are reading…"):
            st.session_state[state_key] = mock_review(idea, venue, int(n_rev), client=client)
    mr = st.session_state.get(state_key)
    if mr is None:
        st.caption(CAVEAT)
        return
    a, b, c = st.columns(3)
    a.metric("Panel", mr.decision.title())
    b.metric("Mean rating", f"{mr.rating_mean:.1f}/{mr.rating_max}")
    c.metric("Reviewers", f"{len(mr.reviews)} · {mr.consensus}")
    st.caption(f"{mr.form}. {CAVEAT}")
    if mr.top_concerns:
        st.markdown("**Fix these first**")
        for x in mr.top_concerns:
            st.markdown(f"- {x}")
    for col, r in zip(st.columns(len(mr.reviews)), mr.reviews):
        with col:
            st.markdown(f"**{r.reviewer}** · {r.rating:g}/{mr.rating_max}")
            st.caption(f"{r.focus} · confidence {r.confidence} · "
                       + ", ".join(f"{k} {v}" for k, v in r.scores.items()))
            for head, items in (("➕", r.strengths), ("➖", r.weaknesses), ("❓", r.questions)):
                for x in items:
                    st.markdown(f"{head} {x}")
            if r.error:
                st.caption(f"⚠️ {r.error}")
    st.download_button("📥 Reviews (.md)", data=mr.to_markdown(idea.get("title", "")),
                       file_name="mock_review.md", mime="text/markdown", key="mr_dl")

    st.markdown("#### ✍️ Rebuttal coach")
    pasted = st.text_area(
        "Paste real reviews here (optional). Leave empty to answer the mock reviews.",
        key="mr_paste", height=140,
    )
    if st.button("Draft a rebuttal", key="mr_rebut", use_container_width=True):
        with st.spinner("Drafting…"):
            st.session_state[state_key + "_rb"] = coach_rebuttal(
                idea, pasted if pasted.strip() else mr, venue, client=client)
    rb = st.session_state.get(state_key + "_rb")
    if rb is None:
        return
    if not rb.points:
        st.info("No concerns found. Paste the weaknesses and questions as a list.")
        return
    st.caption(f"{len(rb.points)} points · {rb.char_count} characters. Fill every "
               "[BRACKET] and check your venue's rebuttal length limit."
               + (f" ⚠️ {rb.error}" if rb.error else ""))
    for i, p in enumerate(rb.points, 1):
        tag = "🔴" if p.priority == "high" else "🟡"
        with st.expander(f"{tag} {i}. {KIND_LABELS.get(p.kind, p.kind)}: {p.concern[:90]}"):
            st.markdown(p.response)
    st.download_button("📥 Rebuttal draft (.md)", data=rb.to_markdown(),
                       file_name="rebuttal_draft.md", mime="text/markdown", key="mr_rb_dl")
