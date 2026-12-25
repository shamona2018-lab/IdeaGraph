"""A small local reader that tells a real research gap from a sentence that
only looks like one.

The cue rules in gap_mining find sentences such as "future studies should
…". Many of them are the authors' own next step, advice for practice, a
finding, or point at something the reader cannot see. Five linear models
answer, for one sentence in its paper and for one topic:

  real      a gap in the field's knowledge (not an own next step or limit,
            advice, or a finding)
  specific  … that names what is unknown
  alone     the sentence can be understood without the one before it
  on        it is about the user's topic
  open      its own paper does not go on to answer it

They were trained on sentences labelled one by one by reading
(benchmarks/train_gap_reader.py); the weights are in
gap_reader_weights.json. Nothing is downloaded, nothing leaves the machine,
and there is no library to install. `IDEAGRAPH_GAP_READER=off` turns the
reader off and the word rules of Round 6 decide again.

There are two sets of weights: "meaning" also uses the similarities from
relevance.py; "words" is for a server where that model is not ready.
"""
from __future__ import annotations

import json
import math
import os
import re
import threading
from typing import Any, Dict, List, Optional, Sequence

HEADS = ("real", "specific", "alone", "on", "open")
WEIGHTS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gap_reader_weights.json")

_FIELD_QUESTION = re.compile(r"(?i)\b(whether|how|why|which|what|effects?|impact|role|relationship|associations?|"
                             r"mechanisms?|compar\w+|between|differences?|long[- ]term|causal\w*)\b")
_OWN_THING = re.compile(r"(?i)\b(?:our|the\s+(?:proposed|present|current|developed|suggested)|this)\s+(?:\w+[- ]){0,3}"
                        r"(?:model|framework|method|approach|system|tool|algorithm|dataset|app|platform|scale|instrument|"
                        r"architecture|pipeline|intervention|program(?:me)?|protocol|sample|study|review)\b")
_POINTS_BACK = re.compile(r"(?i)\b(therefore|thus|hence|additionally|moreover|furthermore|also|second(?:ly)?|"
                          r"third(?:ly)?|finally|these|this|such|those|their|they|it)\b")
_PAPER_AIM = re.compile(r"(?i)\b(?:this|the present|our|here,? we|therefore,? we|we)\b.{0,60}\b(?:aims?|aimed|"
                        r"investigat\w+|examin\w+|explor\w+|review(?:s|ed)?|address\w*|propos\w+|evaluat\w+)")
_COINED = re.compile(r"\b[A-Za-z0-9-]*[a-z][A-Z][A-Za-z0-9-]*\b|\b[A-Z]{3,}[a-z0-9-]*\b")
_FLAGS = ("boilerplate", "restates_topic", "dangling", "finding", "finding_mixed", "filled", "advice", "own_limit")
_KINDS = ("abstract", "limitations", "future", "conclusion", "discussion")

_weights: Optional[Dict[str, Any]] = None
_failed = False
_lock = threading.Lock()


def _load() -> Optional[Dict[str, Any]]:
    global _weights, _failed
    if _weights is None and not _failed:
        with _lock:
            if _weights is None and not _failed:
                try:
                    with open(WEIGHTS_FILE, "r", encoding="utf-8") as fh:
                        _weights = json.load(fh)
                except (OSError, ValueError):
                    _failed = True            # no weights file: the word rules decide
    return _weights


def ready() -> bool:
    if str(os.getenv("IDEAGRAPH_GAP_READER", "on")).strip().lower() in ("off", "0", "false", "no"):
        return False
    return _load() is not None


def is_aim(sentence: str) -> bool:
    """The sentence says what its own paper sets out to do."""
    return bool(_PAPER_AIM.search(str(sentence or "")))


def ngrams(sentence: str) -> List[str]:
    """Word sequences of one to three words; numbers become "0"."""
    words = [re.sub(r"\d+", "0", w) for w in re.findall(r"\w+", str(sentence or "").lower())]
    return [" ".join(words[i:i + n]) for n in (1, 2, 3) for i in range(len(words) - n + 1)]


def features(rec: Dict[str, Any], topic: str, sims: Optional[Dict[str, float]] = None) -> Dict[str, float]:
    """Named numbers for one candidate.

    rec: {"sent", "title", "kind" (abstract or a section kind), "pos" (0..1
    in its section), "next_is_aim" (see is_aim), "review", "year"}.
    sims: cosines with the topic: {"sent", "title", "both"}."""
    import gap_flow
    import gap_mining as gm
    import gap_rank as gr
    sent, title = str(rec.get("sent") or ""), str(rec.get("title") or "")
    tw = list(dict.fromkeys(gm._topic_words(topic)))
    score, reasons = gr.rank_gap(sent, topic, rec.get("year"), now_year=2026)
    flags = gr.flags_of(reasons)
    spec, fill = gr.object_words(sent, topic)
    f: Dict[str, float] = {"in:" + k: float(rec.get("kind") == k) for k in _KINDS}
    f.update({"flag:" + k: float(k in flags) for k in _FLAGS})
    m = gm.gap_cue(sent)
    f.update({
        "review": float(bool(rec.get("review"))), "pos": float(rec.get("pos") or 0.0),
        "n_specific": min(len(spec), 12) / 12, "n_filler": min(len(fill), 8) / 8,
        "length": len(sent.split()) / 40, "rule_score": score / 100,
        "own_study": float(bool(gm._OWN_STUDY.search(sent))), "own_work": float(bool(gm._OWN_WORK.search(sent))),
        "own_next": float(bool(gm._OWN_NEXT.search(sent))), "own_thing": float(bool(_OWN_THING.search(sent))),
        "own_name": float(any(w in title for w in _COINED.findall(sent))),
        "demonstrative": float(bool(gm._DEMONSTRATIVE.search(sent))),
        "asks_research": float(bool(gm._ASKS_RESEARCH.search(sent))),
        "rule_drops": float(bool(gm.is_meta(sent) or (m and gm.not_a_gap(sent, m)))),
        "cover_both": gap_flow._coverage(sent + " " + title, tw), "cover_sent": gap_flow._coverage(sent, tw),
        "cover_title": gap_flow._coverage(title, tw),
        "questions": len(_FIELD_QUESTION.findall(sent)) / 4, "points_back": len(_POINTS_BACK.findall(sent)) / 3,
        "starts_back": float(bool(_POINTS_BACK.match(sent))), "next_is_aim": float(bool(rec.get("next_is_aim"))),
        "commas": min(sent.count(","), 8) / 8,
    })
    for k in ("sent", "title", "both"):
        if sims is not None:
            f["sim:" + k] = float(sims.get(k) or 0.0)
    return f


def _sigmoid(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-max(-30.0, min(30.0, x))))


def read(recs: Sequence[Dict[str, Any]], topic: str,
         sims: Optional[Sequence[Dict[str, float]]] = None) -> Optional[List[Dict[str, float]]]:
    """For each candidate, the five probabilities and "value" (0..1): how
    much it is worth showing. None when the reader is off or has no weights."""
    if not ready():
        return None
    w = _load() or {}
    part = w.get("meaning" if sims is not None else "words")
    if not part:
        return None
    mean, scale, names, idf = part["mean"], part["scale"], part["names"], w["idf"]
    out: List[Dict[str, float]] = []
    for i, rec in enumerate(recs):
        f = features(rec, topic, sims[i] if sims is not None else None)
        x = [(f.get(n, 0.0) - mean[j]) / scale[j] * w["dense_weight"] for j, n in enumerate(names)]
        counts: Dict[str, int] = {}
        for g in ngrams(rec.get("sent") or ""):
            if g in idf:
                counts[g] = counts.get(g, 0) + 1
        tf = {g: (1 + math.log(c)) * idf[g] for g, c in counts.items()}
        norm = math.sqrt(sum(v * v for v in tf.values())) or 1.0
        res: Dict[str, float] = {}
        for h in HEADS:
            head = part["heads"][h]
            z = head["bias"] + sum(a * b for a, b in zip(head["dense"], x))
            grams = head["grams"]
            z += sum(v / norm * grams.get(g, 0.0) for g, v in tf.items())
            res[h] = _sigmoid(z)
        # The product of all five put the card graders liked first more often
        # than 11 learned mixtures did (Round 8, 1,197 graded sentences, topics held out).
        res["value"] = res["real"] * res["specific"] * res["alone"] * res["on"] * res["open"]
        out.append(res)
    return out
