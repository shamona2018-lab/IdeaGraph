"""
paper_index.py — an offline index of existing papers, so every swarm idea
can cite its nearest neighbours even when no live search is reachable.

Live prior-art search (prior_art.py: arXiv, Semantic Scholar, OpenAlex) is
the real check, but it needs the network and is slow. This index answers
instantly from two local sources:

  seed   the published arm of the CrossVal benchmark that ships with the
         repo (data/crossval/crossval_published.jsonl): structured summaries
         of real papers with their title, venue and identifier.
  cache  every paper a live prior-art search has returned on this install
         (data/paper_index.jsonl, gitignored). The index grows as people
         use the live check, so offline answers get better over time.

It is honest about what it is: results say how many papers were searched,
and the swarm never turns an offline lookup into a novelty score. A paper
that is not in the index can still exist.

Public API:
    default_path() → str (cache file)
    load(path=None) → List[Dict]   seed + cache, deduplicated by title
    remember(hits, path=None) → int   add live hits to the cache
    nearest(text, k=3, papers=None) → List[Dict]   with "similarity"
"""
from __future__ import annotations

import ast
import json
import os
import re
import threading
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

_HERE = os.path.dirname(os.path.abspath(__file__))
SEED_PATH = os.path.join(_HERE, "data", "crossval", "crossval_published.jsonl")
MIN_SIMILARITY = 0.05      # below this a "neighbour" shares only filler words
_lock = threading.Lock()
_seed_cache: Optional[List[Dict[str, Any]]] = None
_titles: Dict[str, Tuple[Optional[Tuple[int, int, int]], Set[str]]] = {}   # file → (its stamp, known titles)


def default_path() -> str:
    return os.environ.get("IDEAGRAPH_PAPER_INDEX") or os.path.join(_HERE, "data", "paper_index.jsonl")


def _norm(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).strip()


def _provenance(raw: Any) -> Dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip().startswith("{"):
        try:
            v = ast.literal_eval(raw)          # stored as a Python dict repr
            return v if isinstance(v, dict) else {}
        except Exception:
            return {}
    return {}


def _seed() -> List[Dict[str, Any]]:
    global _seed_cache
    if _seed_cache is not None:
        return _seed_cache
    out: List[Dict[str, Any]] = []
    try:
        with open(SEED_PATH, "r", encoding="utf-8") as fh:
            for line in fh:
                try:
                    r = json.loads(line)
                except Exception:
                    continue
                prov = _provenance(r.get("provenance"))
                title = str(prov.get("paper_title") or r.get("title") or "").strip()
                if not title:
                    continue
                ident = str(prov.get("identifier") or prov.get("arxiv_id") or prov.get("doi") or "")
                url = str(prov.get("url") or "")
                if not url and re.match(r"^\d{4}\.\d{4,5}(v\d+)?$", ident):
                    url = f"https://arxiv.org/abs/{ident}"
                out.append({
                    "title": title,
                    "abstract": " ".join(str(r.get(k) or "") for k in ("motivation", "hypothesis", "method_sketch")),
                    "venue": re.sub(r"^per arXiv comment:\s*", "", str(prov.get("venue") or "")),
                    "year": prov.get("year"),
                    "url": url, "source": "seed",
                })
    except OSError:
        pass
    _seed_cache = out
    return out


def load(path: Optional[str] = None) -> List[Dict[str, Any]]:
    papers = list(_seed())
    p = path or default_path()
    if os.path.exists(p):
        try:
            with open(p, "r", encoding="utf-8") as fh:
                for line in fh:
                    try:
                        d = json.loads(line)
                    except Exception:
                        continue
                    if isinstance(d, dict) and str(d.get("title") or "").strip():
                        papers.append(d)
        except OSError:
            pass
    seen, out = set(), []
    for d in papers:
        key = _norm(d["title"])
        if key and key not in seen:
            seen.add(key)
            out.append(d)
    return out


def _known_titles(p: str) -> Set[str]:
    """Normalised titles of the seed and of file `p`. Kept in memory and read
    again only when the file's size or time changed. Call with _lock held."""
    try:
        s = os.stat(p)
        stamp = (s.st_size, s.st_mtime_ns, s.st_ino)
    except OSError:
        stamp = None
    kept = _titles.get(p)
    if kept is None or kept[0] != stamp:
        kept = _titles[p] = (stamp, {_norm(d["title"]) for d in load(p)})
    return kept[1]


def remember(hits: Iterable[Any], path: Optional[str] = None) -> int:
    """Append live prior-art hits (PriorArtHit or dict) the index lacks.
    Returns how many were added. Never raises."""
    p = path or default_path()
    try:
        with _lock:
            known = _known_titles(p)
            rows, new = [], set()
            for h in hits:
                d = h.to_dict() if hasattr(h, "to_dict") else dict(h or {})
                title = str(d.get("title") or "").strip()
                if not title or _norm(title) in known or _norm(title) in new:
                    continue
                new.add(_norm(title))
                rows.append({"title": title, "abstract": str(d.get("abstract") or "")[:1500],
                             "venue": d.get("venue") or "", "year": d.get("year"),
                             "url": d.get("url") or "", "source": d.get("source") or "live"})
            if rows:
                os.makedirs(os.path.dirname(os.path.abspath(p)), exist_ok=True)
                data = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows).encode("utf-8")
                before = _titles[p][0]
                with open(p, "ab") as fh:
                    fh.write(data)
                    fh.flush()
                    s = os.fstat(fh.fileno())
                # Only our own lines were added: keep the set. If another
                # process wrote too, the size differs and the next call reads
                # the file again.
                if s.st_size == (before[0] if before else 0) + len(data):
                    known |= new
                    _titles[p] = ((s.st_size, s.st_mtime_ns, s.st_ino), known)
            return len(rows)
    except Exception:
        return 0


def nearest(text: str, k: int = 3, papers: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    """The k most lexically similar papers, best first, each with a
    "similarity" in 0..1. Papers below MIN_SIMILARITY are left out."""
    from prior_art import _tf_vector, cosine
    papers = load() if papers is None else papers
    v = _tf_vector(text or "")
    if not v:
        return []
    scored = []
    for d in papers:
        sim = cosine(v, _tf_vector(f"{d.get('title', '')} {d.get('abstract', '')}"))
        if sim >= MIN_SIMILARITY:
            scored.append((sim, d))
    scored.sort(key=lambda t: t[0], reverse=True)
    return [{"title": d.get("title", ""), "venue": d.get("venue", ""), "year": d.get("year"),
             "url": d.get("url", ""), "source": d.get("source", ""), "similarity": round(s, 4)}
            for s, d in scored[:max(1, int(k))]]
