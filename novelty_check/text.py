"""Exact word steps (code, no model): content words, the change cut, rare words."""
from __future__ import annotations

import math
import re
from collections import Counter
from typing import Dict, Iterable, List, Sequence, Tuple

SMALL = frozenset("""a an the of and or to in on for by with from at as into onto over under via vs versus than then
that this these those is are was were be been being it its their our we they which who whom whose when where how what
why whether can could may might will would should do does did not no using use used toward towards across between
among within without through about after before during per""".split())

_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9\-']*")


def stem(w: str) -> str:
    """Lower case without common endings ("small steps": plural and -ing/-ed)."""
    w = w.lower().strip("'-")
    for suf in ("ies", "es", "s"):
        if len(w) > 4 and w.endswith(suf) and not w.endswith("ss"):
            return w[: -len(suf)] + ("y" if suf == "ies" else "")
    return w


def words(text: str) -> List[str]:
    return _WORD.findall(re.sub(r"[-\u2010-\u2015/]", " ", text or ""))


def content(text: str) -> List[str]:
    """Stemmed content words, in order, small words removed."""
    return [stem(w) for w in words(text) if w.lower() not in SMALL and len(w) > 1]


def cut_change(old: str, new: str) -> Dict[str, List[str]]:
    """Compare the old part and the new part word by word: the words that
    left and the words that came in (stemmed content words)."""
    a, b = content(old), content(new)
    ca, cb = Counter(a), Counter(b)
    left = [w for w in dict.fromkeys(a) if ca[w] > cb.get(w, 0)]
    came = [w for w in dict.fromkeys(b) if cb[w] > ca.get(w, 0)]
    return {"left": left, "came": came}


def without(title: str, drop: Iterable[str]) -> str:
    """The title with every word whose stem is in `drop` taken out (blank search, B3)."""
    d = set(drop)
    return " ".join(w for w in words(title) if stem(w) not in d)


def n_content(text: str) -> int:
    return len(content(text))


def doc_freq(titles: Sequence[str]) -> Counter:
    df: Counter = Counter()
    for t in titles:
        df.update(set(content(t)))
    return df


def rare_words(title: str, df: Counter, n_docs: int, max_share: float = 0.01) -> List[str]:
    """Words of the title that are rare in paper titles: system names, acronyms,
    coined terms (route 1b). A word is rare when it is in at most `max_share`
    of the reference titles, or looks like a name (capitals or digits inside)."""
    out = []
    for w in words(title):
        s = stem(w)
        if w.lower() in SMALL or len(w) < 3:
            continue
        looks_like_name = bool(re.search(r"[A-Z].*[A-Z]|\d", w[1:] if len(w) > 1 else w))
        share = df.get(s, 0) / max(1, n_docs)
        if (looks_like_name or share <= max_share) and w not in out:
            out.append(w)
    return out


def rare_candidates(title: str) -> List[str]:
    """Every distinct word of the title that route 1b looks up (not small words)."""
    out: List[str] = []
    for w in words(title):
        if w.lower() not in SMALL and len(w) >= 3 and w.lower() not in (x.lower() for x in out):
            out.append(w)
    return out


def rarest(text: str, df: Counter, k: int = 2) -> List[str]:
    c = list(dict.fromkeys(content(text)))
    return sorted(c, key=lambda w: (df.get(w, 0), w))[:k]


def quote_in(sentence: str, *texts: str) -> bool:
    """A copied sentence stands in one of the texts (spaces and case ignored)."""
    norm = lambda s: re.sub(r"\W+", " ", (s or "").lower()).strip()
    q = norm(sentence)
    return bool(q) and len(q.split()) >= 4 and any(q in norm(t) for t in texts)
