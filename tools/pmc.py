"""
tools/pmc.py — the closing sections of open-access full texts, from PubMed Central.

Abstracts rarely say what is still missing; the Limitations, Future-work and
Conclusion sections do (Round 5 probe: 25 full texts held 15 gap sentences
in closing sections against 8 in the same papers' abstracts, and 5 papers
had one only there). This module fetches the full-text XML of papers that
PubMed Central may hand to programs, and returns those sections as text.

Route: NCBI E-utilities `efetch db=pmc`, one of the services PMC names for
automated retrieval. Article pages are never scraped. Several ids go in ONE
request: NCBI allows 3 requests a second per address without a key.

Safety (Round 5 security review):
  - the host is a constant; ids must be digits; redirects are refused
  - the body is read as a stream and dropped past MAX_BYTES
  - XML with an entity declaration is refused before parsing
  - text is taken from paragraphs only; tables, figures, formulas and
    reference marks are left out, format characters are stripped
  - whole articles are never stored: only the closing sections, cut to
    MAX_SECTION_CHARS each, are cached (by PMC id, no user data in the key)

Licence: each record's <license> decides what may be quoted, see
`licence_class`. A record whose publisher withholds the XML body has no
sections and is skipped.

Public API:
    fetch_sections(pmcids) → {pmcid digits: doc}
    parse_articles(xml_bytes) → [doc]
    licence_class(href, text) → "cc" | "cc-nc" | ""
    doc = {"pmcid", "doi", "title", "year", "type", "licence", "licence_url",
           "sections": [{"kind", "title", "text"}]}
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
import unicodedata
import xml.etree.ElementTree as ET
from typing import Any, Dict, Iterable, List, Optional

from tools import pubmed as _pm

MAX_IDS = 10
MAX_BYTES = 8 * 1024 * 1024          # one batch of 10 measured 2.4–2.8 MB
MAX_SECTION_CHARS = 8000
MAX_SECTIONS = 6
FETCH_TIMEOUT = (5.0, 12.0)
WALL_CLOCK_S = 15.0
FOUND_TTL_S = 90 * 86400.0           # the text of a published article does not change
EMPTY_TTL_S = 7 * 86400.0            # "no body for programs" may change when a publisher opens up

_XLINK = "{http://www.w3.org/1999/xlink}href"
_ID_RE = re.compile(r"^[0-9]{1,9}$")
_SKIP_TAGS = {"xref", "table-wrap", "table", "fig", "inline-formula", "disp-formula", "tex-math", "math",
              "ext-link", "uri", "supplementary-material", "media", "graphic", "label", "fn"}
_KINDS = (
    ("limitations", re.compile(r"(?i)\blimitation|\bstrengths?\s+and\s+(?:weakness|limitation)|\bcaveats?\b")),
    ("future", re.compile(r"(?i)\bfuture\b|\boutlook\b|\bperspectives?\b|\brecommendations?\b|\bopen\s+"
                          r"(?:questions?|problems?|challenges?|issues?)\b|\bresearch\s+(?:agenda|gaps?|directions?|needs?)\b"
                          r"|\bknowledge\s+gaps?\b|\bunanswered\b|\bnext\s+steps?\b|\bchallenges\s+(?:ahead|and)\b")),
    ("conclusion", re.compile(r"(?i)\bconclu|\bsummary\b|\bconcluding\b|\bclosing\s+remarks?\b")),
    ("discussion", re.compile(r"(?i)\bdiscussion\b")),
)
_CACHE_LOCK = threading.Lock()
_MEM: Dict[str, Any] = {}


def clean_id(pmcid: Any) -> str:
    """'PMC7029158', a pmc URL or '7029158' → '7029158'; '' when it is not an id."""
    s = str(pmcid or "").strip()
    m = re.fullmatch(r"(?i)(?:https?://[\w.-]+/(?:pmc/)?articles/)?(?:PMC)?(\d{1,9})/?", s)   # the whole string, or nothing
    d = m.group(1) if m else ""
    return d if _ID_RE.match(d) else ""


def enabled() -> bool:
    return os.getenv("IDEAGRAPH_FULLTEXT", "1").strip().lower() not in ("0", "false", "no", "off")


def licence_class(href: str, text: str = "") -> str:
    """"cc" for CC0 / public domain / CC BY / BY-SA / BY-ND, "cc-nc" for the
    non-commercial Creative Commons licences, "" for anything else (custom
    or no licence: nothing is quoted from such a text)."""
    h = (str(href or "") + " " + str(text or "")[:400]).lower()
    m = re.search(r"creativecommons\.org/(licenses|publicdomain)/([a-z0-9-]+)", h)
    if not m:
        if re.search(r"\bcc0\b|public\s+domain", h):
            return "cc"
        m2 = re.search(r"\bcc[ -]by(?:[ -](nc|sa|nd))*\b", h)
        if not m2:
            return ""
        return "cc-nc" if "nc" in m2.group(0) else "cc"
    if m.group(1) == "publicdomain":
        return "cc"
    return "cc-nc" if "nc" in m.group(2).split("-") else "cc"


def licence_name(href: str, text: str = "") -> str:
    h = (str(href or "") + " " + str(text or "")[:400]).lower()
    m = re.search(r"creativecommons\.org/licenses/([a-z-]+)(?:/(\d\.\d))?", h)
    if m:
        return "CC " + m.group(1).upper() + (" " + m.group(2) if m.group(2) else "")
    if "publicdomain" in h or re.search(r"\bcc0\b|public\s+domain", h):
        return "Public domain"
    m2 = re.search(r"\bcc[ -]by(?:[ -](?:nc|sa|nd))*\b", h)
    return m2.group(0).upper().replace(" ", "-").replace("CC-", "CC ", 1) if m2 else ""


def _licence_url(href: str) -> str:
    m = re.match(r"(?i)^https?://creativecommons\.org/(licenses|publicdomain)/[a-z0-9./-]{1,40}$", str(href or "").strip())
    return ("https://" + m.group(0).split("://", 1)[1]) if m else ""


def _plain(s: str) -> str:
    s = unicodedata.normalize("NFKC", str(s or ""))
    s = "".join(ch for ch in s if unicodedata.category(ch) not in ("Cf", "Cc", "Co", "Cs") or ch in "\n\t ")
    return re.sub(r"\s+", " ", s).strip()


def _text(el: ET.Element) -> str:
    """Text of an element without reference marks, tables, figures or formulas."""
    parts: List[str] = []

    def walk(e: ET.Element) -> None:
        tag = e.tag.split("}")[-1] if isinstance(e.tag, str) else ""
        if tag in _SKIP_TAGS:
            if e.tail:
                parts.append(e.tail)
            return
        if e.text:
            parts.append(e.text)
        for c in e:
            walk(c)
        if e.tail:
            parts.append(e.tail)

    if el.text:
        parts.append(el.text)
    for c in el:
        walk(c)
    out = _plain("".join(parts))
    out = re.sub(r"\s*\[\s*(?:[,;–−-]\s*)*\]", "", out)        # "[ , ]" left by removed reference marks
    out = re.sub(r"\s*\(\s*(?:(?:e\.g\.|i\.e\.|see|cf\.)?\s*[,;–−-]?\s*)*\)", "", out)
    out = re.sub(r"(?:\s*[,;]){2,}", ",", out)                    # ",,," where three marks stood
    out = re.sub(r"\.\s*,\s*[–−-]?\s*(?=[A-Z]|$)", ". ", out)       # ".,− Next sentence"
    out = re.sub(r"[,;]\s*[–−-]?\s*\.", ".", out)                 # ",."
    return re.sub(r"\s+([.,;:])", r"\1", out)


# A "summary of related work" or "research gaps in the literature review" is
# not a closing section (Round 5 critic: 7 of 86 gaps named the wrong section).
_NOT_CLOSING = re.compile(r"(?i)\brelated\s+work|\bliterature\b|\bbackground\b|\bintroduction\b|\bstate\s+of\s+the\s+art"
                          r"|\bprevious\b|\bprior\b|\btheor(?:y|etical)\b|\boverview\b|\bmethod|\bmaterials\b|\bresults?\b"
                          r"|\bhypothes|\bframework\b|\bcase\s+stud")


def _kind(title: str) -> str:
    if _NOT_CLOSING.search(title or ""):
        return ""
    for kind, rx in _KINDS:
        if rx.search(title or ""):
            return kind
    return ""


def _section_text(sec: ET.Element) -> str:
    """Paragraphs and list items of a section, each ending a sentence (list
    items and run-in headings have no full stop in the XML, so two
    limitations would otherwise read as one sentence)."""
    chunks: List[str] = []

    def walk(e: ET.Element) -> None:
        for c in e:
            tag = c.tag.split("}")[-1] if isinstance(c.tag, str) else ""
            if tag in _SKIP_TAGS or tag == "title":
                continue
            if tag == "p":
                has_list = any((x.tag.split("}")[-1] if isinstance(x.tag, str) else "") == "list" for x in c)
                if has_list:
                    walk(c)
                else:
                    t = _text(c)
                    if t:
                        chunks.append(t if re.search(r"[.!?]$", t) else t + ".")
            elif tag in ("sec", "list", "list-item", "boxed-text", "disp-quote"):
                walk(c)

    walk(sec)
    full = " ".join(chunks)
    if len(full) <= MAX_SECTION_CHARS:
        return full
    # what is still missing is said at the end of a long section: keep its tail, from a sentence start
    tail = full[-MAX_SECTION_CHARS:]
    cut = tail.find(". ")
    return tail[cut + 2:] if 0 <= cut < 600 else tail


def _article(a: ET.Element) -> Optional[Dict[str, Any]]:
    meta = a.find("./front/article-meta")
    if meta is None:
        return None
    ids = {str(i.get("pub-id-type") or ""): str(i.text or "").strip() for i in meta.findall("article-id")}
    pmcid = clean_id(ids.get("pmcid") or ids.get("pmc") or ids.get("pmcaid") or "")
    if not pmcid:
        return None
    t_el = meta.find("./title-group/article-title")
    title = _text(t_el) if t_el is not None else ""
    years = []
    for d in meta.findall("pub-date"):
        try:
            years.append(int(str(d.findtext("year") or "").strip()))
        except ValueError:
            pass
    href, ltext = "", ""
    for lic in meta.iter("license"):
        href = str(lic.get(_XLINK) or "")
        ltext = _plain("".join(lic.itertext()))
        if not href:
            for x in lic.iter():
                if x.get(_XLINK) and "creativecommons" in str(x.get(_XLINK)).lower():
                    href = str(x.get(_XLINK))
                    break
        break
    sections: List[Dict[str, str]] = []
    body = a.find("body")
    if body is not None:
        def visit(sec: ET.Element, inherited: str) -> None:
            st = _text(sec.find("title")) if sec.find("title") is not None else ""
            kind = _kind(st) or inherited
            subs = [s for s in sec.findall("sec")]
            own = _kind(st)
            if own and own != "discussion" or (own == "discussion" and not any(
                    _kind(_text(s.find("title")) if s.find("title") is not None else "") for s in subs)):
                txt = _section_text(sec)
                if txt:
                    sections.append({"kind": own, "title": st[:120], "text": txt})
                return
            for s in subs:
                visit(s, kind)
            if own == "discussion":
                # a Discussion whose sub-sections include Limitations / Future: keep those, plus its own paragraphs
                only = ET.Element("sec")
                for c in sec:
                    if (c.tag.split("}")[-1] if isinstance(c.tag, str) else "") == "p":
                        only.append(c)
                txt = _section_text(only)
                if txt:
                    sections.append({"kind": "discussion", "title": st[:120], "text": txt})

        for sec in body.findall("sec"):
            visit(sec, "")
    order = {"limitations": 0, "future": 1, "conclusion": 2, "discussion": 3}
    sections.sort(key=lambda s: order.get(s["kind"], 9))
    return {"pmcid": pmcid, "doi": ids.get("doi", "").lower(), "title": title[:300],
            "year": min(years) if years else None, "type": str(a.get("article-type") or ""),
            "licence": licence_class(href, ltext), "licence_name": licence_name(href, ltext),
            "licence_url": _licence_url(href), "sections": sections[:MAX_SECTIONS]}


def parse_articles(data: bytes) -> List[Dict[str, Any]]:
    """Closing sections of every article in a PMC efetch answer. [] when the
    XML declares an entity (real PMC XML has none), is not XML, or holds no
    article. Never raises."""
    if not data or b"<!ENTITY" in data or len(data) > MAX_BYTES:
        return []
    if data[:2] in (b"\xff\xfe", b"\xfe\xff") or b"\x00" in data[:200]:
        return []                      # not UTF-8: the entity check above could not have seen an "<!ENTITY"
    try:
        root = ET.fromstring(data)
    except Exception:  # noqa: BLE001
        return []
    out = []
    for a in ([root] if root.tag == "article" else list(root.iter("article"))):
        try:
            doc = _article(a)
        except Exception:  # noqa: BLE001
            doc = None
        if doc:
            out.append(doc)
    return out


# ── cache (extracted sections only, by PMC id) ───────────────────────────────

def _cache_dir() -> str:
    base = os.getenv("IDEAGRAPH_LIT_CACHE_DIR") or os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "cache", "literature")
    return os.path.join(base, "fulltext")


def _cache_path(pmcid: str) -> str:
    return os.path.join(_cache_dir(), hashlib.sha256(("pmc:" + pmcid).encode()).hexdigest()[:24] + ".json")


def _cache_get(pmcid: str) -> Optional[Dict[str, Any]]:
    with _CACHE_LOCK:
        hit = _MEM.get(pmcid)
    if hit is None:
        try:
            with open(_cache_path(pmcid), "r", encoding="utf-8") as f:
                hit = json.load(f)
        except Exception:  # noqa: BLE001
            return None
    try:
        ttl = FOUND_TTL_S if (hit.get("doc") or {}).get("sections") else EMPTY_TTL_S
        if time.time() - float(hit.get("at") or 0) > ttl or hit.get("id") != pmcid:
            return None
    except Exception:  # noqa: BLE001
        return None
    with _CACHE_LOCK:
        if len(_MEM) > 2000:
            _MEM.clear()
        _MEM[pmcid] = hit
    return hit


def _cache_put(pmcid: str, doc: Optional[Dict[str, Any]]) -> None:
    rec = {"id": pmcid, "at": time.time(), "doc": doc}
    with _CACHE_LOCK:
        _MEM[pmcid] = rec
    try:
        os.makedirs(_cache_dir(), exist_ok=True)
        tmp = _cache_path(pmcid) + f".{os.getpid()}.{threading.get_ident()}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(rec, f, ensure_ascii=False)
        os.replace(tmp, _cache_path(pmcid))
    except Exception:  # noqa: BLE001
        pass


def clear_cache() -> None:
    with _CACHE_LOCK:
        _MEM.clear()


def _download(ids: List[str]) -> Optional[bytes]:
    """One efetch for all ids. None on any failure (rate limit, size, time)."""
    if not _pm._BREAKER.allow():
        return None
    params = {"db": "pmc", "id": ",".join(ids), "rettype": "xml", **_pm._ident()}
    # Paced by PubMed's request gap but not queued behind its one-at-a-time
    # gate: a PubMed search waiting out a rate limit holds that gate for
    # seconds, and the first build lost every full text to it.
    for attempt in range(2):
        t0 = time.time()
        _pm._wait_for_slot()
        try:
            r = _pm._SESSION.get(_pm._BASE + "efetch.fcgi", params=params, timeout=FETCH_TIMEOUT,
                                 stream=True, allow_redirects=False)
        except Exception:  # noqa: BLE001
            return None
        try:
            if r.status_code == 429 and attempt == 0:
                time.sleep(1.0)
                continue
            if r.status_code != 200 or "xml" not in str(r.headers.get("content-type") or "").lower():
                return None
            buf = bytearray()
            for chunk in r.iter_content(65536):
                buf.extend(chunk)
                if len(buf) > MAX_BYTES or time.time() - t0 > WALL_CLOCK_S:
                    return None
            return bytes(buf)
        except Exception:  # noqa: BLE001
            return None
        finally:
            r.close()
    return None


def fetch_sections(pmcids: Iterable[Any]) -> Dict[str, Dict[str, Any]]:
    """{pmcid digits: doc} for up to MAX_IDS ids, cached ones without a
    request, the rest in one request. A paper with no body for programs is
    cached as empty and left out. Never raises."""
    want: List[str] = []
    for x in pmcids or []:
        d = clean_id(x)
        if d and d not in want:
            want.append(d)
    want = want[:MAX_IDS]
    out: Dict[str, Dict[str, Any]] = {}
    need: List[str] = []
    for d in want:
        hit = _cache_get(d)
        if hit is None:
            need.append(d)
        elif (hit.get("doc") or {}).get("sections"):
            out[d] = hit["doc"]
    if need and enabled():
        data = _download(need)
        if data is not None:
            got = {doc["pmcid"]: doc for doc in parse_articles(data)}
            for d in need:
                doc = got.get(d)
                _cache_put(d, doc if doc and doc.get("sections") else None)
                if doc and doc.get("sections"):
                    out[d] = doc
    return out
