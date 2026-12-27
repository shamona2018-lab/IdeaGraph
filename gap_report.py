"""
gap_report.py — take the gap finder's result out of the app: citations for a
reference manager (BibTeX, RIS), a Word file for a supervisor, and a proposal
draft for one chosen title.

Everything here is copied from records a paper search returned. A field that
is not known is left out (citations) or shown as a blank to fill in (draft):
no name, number, method or novelty claim is ever made up.

    bibtex(papers, topic) / ris(papers)         -> str
    papers_behind(res)                          -> [paper]  (gap sources first)
    report_docx(res, lang)                      -> bytes | None
    draft_blocks(res, title, lang)              -> blocks
    blocks_markdown(blocks, esc) / blocks_docx(blocks, lang)
    novelty_lines(label, closest, sources, lang)-> [(text, paper | None)]
"""
from __future__ import annotations

import io
import re
import time
import unicodedata
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

# Records say in "authors_cut" whether names were left out. Results saved before
# that flag existed kept three names at most, so three there may be a cut list.
OLD_AUTHOR_CAP = 3

TEXT = {
    "en": {
        "report": "Research gaps: {topic}",
        "made": "Prepared with IdeaGraph on {date} from {n} papers.",
        "searched_as": "Searched as: {q}",
        "intro": "Each gap below is a sentence quoted word for word from the paper named under it. Check the paper "
                 "before building on it; later work may have filled the gap.",
        "gap": "Gap {i}", "folded": "Broader or less certain gaps", "source": "Stated in", "based_on": "Based on",
        "inferred": "A pattern IdeaGraph inferred from these papers, not a quote. Check the papers.",
        "abstract": "abstract", "read_first": "Read first (a later paper that may work on this)",
        "ai_reader": "AI reader (a model's opinion, not evidence)",
        "titles": "Titles that would fill this gap", "closest": "closest paper",
        "refs": "References",
        "refs_note": "Records come from the paper sites. Author lists stop at three names: “et al.” means there may be "
                     "more, so check the paper before citing it.",
        "topic": "Topic", "the_gap": "The gap", "novelty": "What the search found", "blank": "To fill in: {what}",
        "draft_note": "Draft made only from the title, the quoted gap and the papers found. Everything in brackets is "
                      "for you to write.",
        "question": "Research question or hypothesis", "method": "Method", "plan": "Timeline and budget",
        "b_differs": "how this study differs from the closest paper",
        "b_question": "the question or hypothesis this study tests",
        "b_population": "population, setting or data", "b_design": "study design and how it answers the question",
        "b_measures": "what is measured and how it is analysed", "b_ethics": "ethics approval, if people take part",
        "b_time": "phases and dates", "b_cost": "costs, from real quotes",
        "n_known": "A paper found by the search already does this, or something very close to it. Read it first: the "
                   "idea needs a clear difference before it is proposed as new.",
        "n_adjacent": "Close work exists. The proposal should say how it differs from the papers below.",
        "n_new": "No close paper was found in the sources searched. That is not proof that nobody has done it; the "
                 "nearest papers found are below.",
        "n_new_none": "No close paper was found in the sources searched. That is not proof that nobody has done it.",
        "n_near_unread": "The closest paper found is listed below. It has not been compared with this title for you: read it, "
                         "and say in the proposal how your study differs.",
        "n_unchecked": "The novelty of this idea has not been checked against the literature. Check it before "
                       "submitting.",
        "n_sources": "Sources searched: {s}.", "n_closest": "Closest paper", "n_near": "Also near",
    },
    "ar": {
        "report": "فجوات بحثية: {topic}",
        "made": "أُعدّ بواسطة IdeaGraph بتاريخ {date} من {n} بحثاً.",
        "searched_as": "بحثنا عن: {q}",
        "intro": "كل فجوة أدناه جملة مقتبسة حرفياً من البحث المذكور تحتها. راجع البحث قبل البناء عليها؛ فقد تكون أعمال "
                 "لاحقة قد سدّت الفجوة.",
        "gap": "الفجوة {i}", "folded": "فجوات أعمّ أو أقل يقيناً", "source": "مذكورة في", "based_on": "استناداً إلى",
        "inferred": "نمط استنتجه IdeaGraph من هذه الأبحاث، وليس اقتباساً. راجع الأبحاث.",
        "abstract": "الملخّص", "read_first": "اقرأ أولاً (بحث لاحق ربما يعمل على هذه الفجوة)",
        "ai_reader": "قارئ الذكاء الاصطناعي (رأي نموذج، لا دليل)",
        "titles": "عناوين تسدّ هذه الفجوة", "closest": "أقرب بحث",
        "refs": "المراجع",
        "refs_note": "البيانات من مواقع الأبحاث. تتوقف قوائم المؤلفين عند ثلاثة أسماء: تعني “et al.” أنه قد يوجد غيرهم، "
                     "فراجع البحث قبل الاستشهاد به.",
        "topic": "الموضوع", "the_gap": "الفجوة", "novelty": "ما وجده البحث", "blank": "للتعبئة: {what}",
        "draft_note": "مسودة مبنية فقط على العنوان والفجوة المقتبسة والأبحاث التي وُجدت. كل ما بين القوسين عليك كتابته.",
        "question": "سؤال البحث أو الفرضية", "method": "المنهج", "plan": "الجدول الزمني والميزانية",
        "b_differs": "كيف تختلف هذه الدراسة عن أقرب بحث",
        "b_question": "السؤال أو الفرضية التي تختبرها هذه الدراسة",
        "b_population": "العينة أو المكان أو البيانات", "b_design": "تصميم الدراسة وكيف يجيب عن السؤال",
        "b_measures": "ما الذي يُقاس وكيف يُحلَّل", "b_ethics": "الموافقة الأخلاقية إذا شارك أشخاص",
        "b_time": "المراحل والتواريخ", "b_cost": "التكاليف من عروض أسعار حقيقية",
        "n_known": "وجد البحث ورقة تنفّذ هذا أو شيئاً قريباً جداً منه. اقرأها أولاً: تحتاج الفكرة إلى فرق واضح قبل تقديمها "
                   "على أنها جديدة.",
        "n_adjacent": "توجد أعمال قريبة. ينبغي أن يوضح المقترح كيف يختلف عن الأبحاث أدناه.",
        "n_new": "لم نجد بحثاً قريباً في المصادر التي بُحث فيها. هذا ليس دليلاً على أن أحداً لم ينفّذه؛ وأقرب ما وُجد مذكور أدناه.",
        "n_new_none": "لم نجد بحثاً قريباً في المصادر التي بُحث فيها. هذا ليس دليلاً على أن أحداً لم ينفّذه.",
        "n_near_unread": "أقرب بحث وجدناه مذكور أدناه. لم يُقارَن بهذا العنوان نيابةً عنك: اقرأه، ووضّح في المقترح كيف تختلف دراستك.",
        "n_unchecked": "لم تُفحص جدّة هذه الفكرة مقابل الأدبيات. افحصها قبل التقديم.",
        "n_sources": "المصادر التي بُحث فيها: {s}.", "n_closest": "أقرب بحث", "n_near": "قريب أيضاً",
    },
}

_CTRL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff\ufffe\uffff"
                   "\u200b-\u200f\u202a-\u202e\u2060\u2066-\u2069\u061c\ufeff]")
_ARABIC = re.compile("[\u0600-\u06ff\u0750-\u077f\u08a0-\u08ff\ufb50-\ufdff\ufe70-\ufefc]")


def tx(lang: str, key: str, **fmt: Any) -> str:
    s = TEXT.get(lang, TEXT["en"]).get(key) or TEXT["en"][key]
    return s.format(**fmt) if fmt else s


def clean(v: Any) -> str:
    return re.sub(r"\s+", " ", _CTRL.sub("", str(v if v is not None else ""))).strip()


# ── paper records ────────────────────────────────────────────────────────────

def author_names(p: Dict[str, Any]) -> List[str]:
    """The names in a record, whatever its shape: strings, {"name": …}, or one string."""
    raw = p.get("authors")
    if isinstance(raw, str):
        raw = re.split(r"\s*;\s*|\s+and\s+", raw)
    if not isinstance(raw, (list, tuple)):
        return []
    names = [clean(a.get("name") if isinstance(a, dict) else a) for a in raw]
    names = [re.sub(r"(?i)[\s,]*\bet al\.?$|^(?:and )?others$", "", n).strip() for n in names]
    return [n for n in names if n]


def authors_cut(p: Dict[str, Any]) -> bool:
    raw = p.get("authors")
    if isinstance(raw, str):
        return bool(re.search(r"(?i)\bet al\b|\bothers$", raw.strip()))
    if "authors_cut" in p:
        return bool(p["authors_cut"])
    return len(author_names(p)) == OLD_AUTHOR_CAP


def authors_text(p: Dict[str, Any]) -> str:
    names = author_names(p)
    if len(names) > 3:
        return ", ".join(names[:3]) + " et al."
    return ", ".join(names) + (" et al." if names and authors_cut(p) else "")


def year_of(p: Dict[str, Any]) -> str:
    try:
        y = int(p.get("year") or 0)
    except (TypeError, ValueError):
        return ""
    return str(y) if 1500 < y < 2200 else ""


def doi_of(p: Dict[str, Any]) -> str:
    d = clean(p.get("doi")).split("doi.org/")[-1]
    return d if re.match(r"^10\.[^\s{}<>\"\\]+$", d) else ""


def link_of(p: Dict[str, Any]) -> str:
    """The paper's address: its DOI, its own link, or its Semantic Scholar page."""
    if doi_of(p):
        return "https://doi.org/" + doi_of(p)
    url = clean(p.get("url"))
    if re.match(r"^https?://[^\s{}<>\"\\@]+$", url):
        return url
    pid = str(p.get("id") or "")
    return f"https://www.semanticscholar.org/paper/{pid}" if re.fullmatch(r"[0-9a-f]{40}", pid) else ""


def ref_text(p: Dict[str, Any]) -> str:
    """One reference line, only from fields the record has."""
    who, yr = authors_text(p), year_of(p)
    head = " ".join(x for x in (who, f"({yr})" if yr else "") if x)
    head = head + ("" if head.endswith(".") or not head else ".")
    venue = clean(p.get("venue"))
    return " ".join(x for x in (head, clean(p.get("title")).rstrip(".") + ".", venue + "." if venue else "",
                                link_of(p)) if x)


def _key(p: Dict[str, Any]) -> str:
    return re.sub(r"\W+", " ", clean(p.get("title")).lower()).strip()


def unique_papers(papers: Sequence[Any]) -> List[Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    for p in papers or []:
        if not isinstance(p, dict) or not _key(p):
            continue
        have = out.setdefault(_key(p), dict(p))
        if have.get("authors") and "authors_cut" not in have:
            p = {k: v for k, v in p.items() if k != "authors_cut"}      # the flag belongs to its own list
        elif not have.get("authors"):
            have.pop("authors_cut", None)
        for k, v in p.items():
            if have.get(k) in (None, "", []):
                have[k] = v
    return list(out.values())


def papers_behind(res: Dict[str, Any], indexes: Optional[Sequence[int]] = None) -> List[Dict[str, Any]]:
    """The gaps' source papers, then the later papers and the titles' closest
    papers. Fields a compact record lacks come from the papers read."""
    gaps, src, rest = res.get("gaps") or [], [], []
    for i, g in enumerate(gaps):
        if indexes is not None and i not in indexes:
            continue
        src += list(g.get("sources") or [])
        rest.append(g.get("later_work"))
    for t in res.get("titles") or []:
        if indexes is None or t.get("gap_index") in indexes:
            rest.append(shown_closest(t))
    picked = unique_papers(src + rest)
    read = {_key(p): p for p in res.get("papers") or [] if isinstance(p, dict)}
    for p in picked:
        for k in ("authors", "venue", "doi", "url", "year", "type"):
            if p.get(k) in (None, "", []) and (read.get(_key(p)) or {}).get(k):
                p[k] = read[_key(p)][k]
                if k == "authors" and "authors_cut" in read[_key(p)]:
                    p["authors_cut"] = read[_key(p)]["authors_cut"]
    return picked


def shown_closest(t: Dict[str, Any]) -> Dict[str, Any]:
    c = t.get("closest") or {}
    return c if c.get("title") and t.get("label") in ("known", "adjacent", "new", "near") else {}


# ── BibTeX and RIS ───────────────────────────────────────────────────────────

_TEX = {"\\": "\\textbackslash ", "&": "\\&", "%": "\\%", "$": "\\$", "#": "\\#", "_": "\\_",
        "~": "\\textasciitilde ", "^": "\\textasciicircum ", "{": "", "}": ""}


def _tex(v: Any) -> str:
    return "".join(_TEX.get(c, c) for c in clean(v))


def _kind(p: Dict[str, Any]) -> str:
    typ, venue = clean(p.get("type")).lower(), clean(p.get("venue")).lower()
    if "preprint" in typ or "posted-content" in typ or re.search(r"\b(?:arxiv|biorxiv|medrxiv|ssrn|preprints?|research square)\b", venue):
        return "preprint"
    if "chapter" in typ:
        return "chapter"
    if "dissertation" in typ or "thesis" in typ:
        return "thesis"
    if "proceedings" in typ or re.search(r"\b(?:proceedings|conference|workshop|symposium)\b", venue):
        return "conference"
    if not venue or typ in ("book", "dataset", "report", "other") \
            or re.search(r"\b(?:zenodo|figshare|repository|osf)\b", venue):
        return "other"
    return "article"


def _cite_key(p: Dict[str, Any], used: set) -> str:
    def ascii_(s: str) -> str:
        return re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower())
    names = author_names(p)
    who = ascii_(names[0].split(",")[0].split()[-1]) if names else ""
    word = next((w for w in (ascii_(x) for x in clean(p.get("title")).split()) if len(w) > 3), "")
    base = (who or "ref") + (year_of(p) or "nd") + word
    key, n = base, 1
    while key in used:
        n += 1
        key = f"{base}{n}"
    used.add(key)
    return key


def _bib_name(n: str) -> str:
    # an organisation or a name written as one block is kept whole
    org = re.search(r"(?i)\s(?:and|for|of|the)\s|\b(?:group|consortium|organi[sz]ation|university|ministry|team|"
                    r"collaboration|committee|network|society|association)\b", n)
    return "{" + _tex(n) + "}" if org or n.count(",") > 1 else _tex(n)


def bibtex(papers: Sequence[Dict[str, Any]], topic: str = "") -> str:
    """BibTeX for real paper records. Unknown fields are left out."""
    lines = ["% Papers found by IdeaGraph" + (f" for: {clean(topic)}" if clean(topic) else ""),
             "% Long author lists are cut; \"and others\" means there may be more names. Check each paper before citing it.",
             ""]
    used: set = set()
    for p in unique_papers(papers):
        kind, venue = _kind(p), _tex(p.get("venue"))
        entry = {"article": "article", "conference": "inproceedings", "chapter": "incollection"}.get(kind, "misc")
        names = author_names(p)
        rows = [("title", "{" + _tex(p.get("title")) + "}")]
        if names:
            rows.append(("author", " and ".join([_bib_name(n) for n in names] + (["others"] if authors_cut(p) else []))))
        rows += [({"article": "journal", "conference": "booktitle", "chapter": "booktitle"}.get(kind, "howpublished"), venue),
                 ("year", year_of(p)), ("doi", doi_of(p)), ("url", link_of(p))]
        lines.append(f"@{entry}{{{_cite_key(p, used)},")
        lines += [f"  {k} = {{{v}}}," for k, v in rows if v]
        lines += ["}", ""]
    return "\n".join(lines)


def ris(papers: Sequence[Dict[str, Any]]) -> str:
    """RIS (Zotero, Mendeley, EndNote) for the same records."""
    out: List[str] = []
    types = {"article": "JOUR", "conference": "CPAPER", "chapter": "CHAP", "thesis": "THES", "preprint": "UNPB"}
    for p in unique_papers(papers):
        rows = [("TY", types.get(_kind(p), "GEN")), ("TI", clean(p.get("title")))]
        rows += [("AU", n) for n in author_names(p)]
        rows += [("PY", year_of(p)), ("T2", clean(p.get("venue"))), ("DO", doi_of(p)), ("UR", link_of(p))]
        if author_names(p) and authors_cut(p):
            rows.append(("N1", "The author list stops here; the paper may have more authors. Check it before citing."))
        out += [f"{k}  - {v}" for k, v in rows if v] + ["ER  - ", ""]
    return "\r\n".join(out)


# ── blocks: one small document model, two writers ────────────────────────────
# A block is (kind, runs); a run is (text, style, link) with style "" | "b" |
# "i" | "blank". Kinds: title, h1, p, quote, li, ref, note.

Run = Tuple[str, str, str]
Block = Tuple[str, List[Run]]


def _r(text: Any, style: str = "", link: str = "") -> Run:
    return (clean(text) if style == "" and link else re.sub(r"[\r\n\t]+", " ", _CTRL.sub("", str(text))), style, link)


def _paper_runs(p: Dict[str, Any], refs: Dict[str, int]) -> List[Run]:
    yr = f" ({year_of(p)})" if year_of(p) else ""
    n = refs.get(_key(p))
    return [_r(p.get("title"), "", link_of(p)), _r(yr + (f" [{n}]" if n else ""))]


def _blank(lang: str, what: str) -> Block:
    return ("p", [_r("[" + tx(lang, "blank", what=tx(lang, what)) + "]", "blank")])


def _refs(papers: List[Dict[str, Any]], lang: str) -> List[Block]:
    out: List[Block] = [("h1", [_r(tx(lang, "refs"))])]
    for i, p in enumerate(papers, 1):
        link = link_of(p)
        text = ref_text(p)
        out.append(("ref", [_r(f"[{i}] " + (text[: -len(link)] if link else text))] + ([_r(link, "", link)] if link else [])))
    if any(author_names(p) for p in papers):
        out.append(("note", [_r(tx(lang, "refs_note"), "i")]))
    return out


def novelty_lines(label: Any, closest: Sequence[Dict[str, Any]], sources: Sequence[Any] = (),
                  lang: str = "en") -> List[Tuple[str, Optional[Dict[str, Any]]]]:
    """What a novelty check found, in careful words: (text, paper or None)."""
    label = str(label or "").strip().lower()
    papers = [p for p in closest or [] if isinstance(p, dict) and p.get("title") and p.get("via") != "offline_index"]
    if label not in ("known", "adjacent", "new", "near") or (label != "new" and not papers):
        return [(tx(lang, "n_unchecked"), None)]
    out: List[Tuple[str, Optional[Dict[str, Any]]]] = [
        (tx(lang, "n_" + ("near_unread" if label == "near" else label) + ("_none" if label == "new" and not papers else "")), None)]
    out += [(tx(lang, "n_near" if i else "n_closest"), p) for i, p in enumerate(papers[:3])]
    src = [clean(s) for s in sources or [] if clean(s)]
    if src:
        out.append((tx(lang, "n_sources", s=", ".join(src)), None))
    return out


def _where(sx: Dict[str, Any], lang: str) -> str:
    if lang == "en":
        return clean(sx.get("section")) or tx(lang, "abstract")
    import gap_flow_ui as ui
    kind = str(sx.get("section_kind") or "")
    return ui._tx(lang, "w_" + kind) if kind in ("limitations", "future", "conclusion", "discussion") \
        else clean(sx.get("section")) or tx(lang, "abstract")


def _plain(s: str) -> str:
    """Screen wording without its coloured dot, for a printed page."""
    return re.sub(r"^[^\w“\"(]+", "", s)


def _statement_blocks(g: Dict[str, Any], lang: str) -> List[Block]:
    """The gap sentence: in quote marks only when it is an author's words."""
    import gap_flow_ui as ui
    if ui.is_quote(g):
        return [("quote", [_r("“" + clean(g.get("statement")) + "”")])]
    return [("p", [_r(clean(g.get("statement")), "b")]), ("note", [_r(tx(lang, "inferred"), "i")])]


def _gap_blocks(g: Dict[str, Any], refs: Dict[str, int], lang: str) -> List[Block]:
    import gap_flow_ui as ui
    out: List[Block] = _statement_blocks(g, lang)
    label = tx(lang, "source" if ui.is_quote(g) else "based_on")
    for sx in (g.get("sources") or [])[:3]:
        out.append(("p", [_r(label + ": ", "b")] + _paper_runs(sx, refs) + [_r(", " + _where(sx, lang))]))
    lw = g.get("later_work") or {}
    if lw.get("title"):
        out.append(("p", [_r(tx(lang, "read_first") + ": ", "b")] + _paper_runs(lw, refs)))
    else:
        status = _plain(ui.gap_status(g, lang))
        if status:
            out.append(("p", [_r(status)]))
    why = clean((g.get("judge") or {}).get("why"))
    if why:
        out.append(("p", [_r(tx(lang, "ai_reader") + ": ", "b"), _r(why, "i")]))
    return out


def report_blocks(res: Dict[str, Any], lang: str = "en") -> List[Block]:
    import gap_flow_ui as ui
    papers = papers_behind(res)
    refs = {_key(p): i for i, p in enumerate(papers, 1)}
    out: List[Block] = [("title", [_r(tx(lang, "report", topic=clean(res.get("topic"))))]),
                        ("p", [_r(tx(lang, "made", date=res.get("saved_on") or time.strftime("%Y-%m-%d"),
                                     n=len(res.get("papers") or papers)))])]
    if res.get("searched_as"):
        out.append(("p", [_r(tx(lang, "searched_as", q=clean(res["searched_as"])))]))
    out.append(("note", [_r(tx(lang, "intro"), "i")]))
    gaps = res.get("gaps") or []
    n = 0
    for gi, g in enumerate(gaps):
        if g.get("fold"):
            continue
        n += 1
        out.append(("h1", [_r(tx(lang, "gap", i=n))]))
        out += _gap_blocks(g, refs, lang)
        mine = [t for t in res.get("titles") or [] if t.get("gap_index") == gi]
        if mine:
            out.append(("p", [_r(tx(lang, "titles") + ":", "b")]))
        for t in mine:
            label = _plain(ui.LABEL_TEXT.get(lang, ui.LABEL_TEXT["en"]).get(str(t.get("label")), ""))
            runs = [_r(t.get("title"), "b"), _r(f" — {label}" if label else "")]
            c = shown_closest(t)
            if c:
                runs += [_r(f"; {tx(lang, 'closest')}: ")] + _paper_runs(c, refs)
            out.append(("li", runs))
    folded = [g for g in gaps if g.get("fold")]
    if folded:
        out.append(("h1", [_r(tx(lang, "folded"))]))
        for g in folded:
            out += _statement_blocks(g, lang)
            for sx in (g.get("sources") or [])[:1]:
                out.append(("p", [_r(tx(lang, "source" if ui.is_quote(g) else "based_on") + ": ", "b")]
                           + _paper_runs(sx, refs)
                            + [_r(", " + _where(sx, lang))]))
    return out + _refs(papers, lang)


def draft_blocks(res: Dict[str, Any], title: Dict[str, Any], lang: str = "en") -> List[Block]:
    """A proposal draft for one title, from what is known and nothing else."""
    gi = title.get("gap_index")
    gaps = res.get("gaps") or []
    g = gaps[gi] if isinstance(gi, int) and 0 <= gi < len(gaps) else {}
    one = {"gaps": [dict(g)], "titles": [dict(title, gap_index=0)], "papers": res.get("papers") or []}
    papers = papers_behind(one)
    refs = {_key(p): i for i, p in enumerate(papers, 1)}
    out: List[Block] = [("title", [_r(title.get("title"))]),
                        ("p", [_r(tx(lang, "topic") + ": ", "b"), _r(clean(res.get("topic")))]),
                        ("note", [_r(tx(lang, "draft_note"), "i")]),
                        ("h1", [_r(tx(lang, "the_gap"))])]
    out += _gap_blocks(g, refs, lang) if g else []
    out.append(("h1", [_r(tx(lang, "novelty"))]))
    c = shown_closest(title)
    for text, p in novelty_lines(title.get("label"), [c] if c else [], lang=lang):
        out.append(("p", [_r(text + ": ", "b")] + _paper_runs(p, refs) if p else [_r(text)]))
    out += [_blank(lang, "b_differs"),
            ("h1", [_r(tx(lang, "question"))]), _blank(lang, "b_question"),
            ("h1", [_r(tx(lang, "method"))])]
    out += [_blank(lang, b) for b in ("b_population", "b_design", "b_measures", "b_ethics")]
    out += [("h1", [_r(tx(lang, "plan"))]), _blank(lang, "b_time"), _blank(lang, "b_cost")]
    return out + _refs(papers, lang)


def blocks_markdown(blocks: Sequence[Block], esc: Callable[[Any], str] = str, top: int = 1) -> str:
    """Markdown. `esc` escapes text from paper records (the screen passes
    gap_flow_ui.md); `top` is the heading level of the title."""
    def run(r: Run) -> str:
        text, style, link = r
        lead, tail = text[: len(text) - len(text.lstrip())], text[len(text.rstrip()):]
        body = text.strip() if style == "blank" else esc(text.strip())      # a blank is the app's own words
        if link:
            body = f"[{body}]({link.replace('(', '%28').replace(')', '%29')})"
        if body and style in ("b", "blank"):
            body = f"**{body}**"
        elif body and style == "i":
            body = f"*{body}*"
        return lead + body + tail
    pre = {"title": "#" * top + " ", "h1": "#" * (top + 1) + " ", "quote": "> ", "li": "- "}
    return "\n\n".join(pre.get(k, "") + "".join(run(r) for r in runs).strip() for k, runs in blocks) + "\n"


# ── Word ─────────────────────────────────────────────────────────────────────

def mostly_arabic(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    return bool(letters) and sum(1 for c in letters if _ARABIC.match(c)) * 2 > len(letters)


def _on(parent: Any, tag: str, before: Sequence[str] = ()) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    if parent.find(qn(tag)) is not None:
        return
    el = OxmlElement(tag)
    at = next((c for c in parent if c.tag in {qn(b) for b in before}), None)
    if at is None:
        parent.append(el)
    else:
        at.addprevious(el)


def set_rtl(par: Any) -> None:
    """Right-to-left paragraph: reading order and side both follow."""
    _on(par._p.get_or_add_pPr(), "w:bidi", ("w:adjustRightInd", "w:snapToGrid", "w:spacing", "w:ind",
                                          "w:contextualSpacing", "w:jc", "w:outlineLvl", "w:rPr"))


def add_run(par: Any, text: str, bold: bool = False, italic: bool = False, link: str = "", blank: bool = False) -> None:
    """One run (or link), with the complex-script twins Arabic needs."""
    from docx.enum.text import WD_COLOR_INDEX
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import RGBColor
    text = _CTRL.sub("", text)
    if not text:
        return
    run = par.add_run(text)
    run.bold, run.italic = bold or None, italic or None
    if blank:
        run.font.highlight_color = WD_COLOR_INDEX.YELLOW
    if link:
        run.font.underline = True
        run.font.color.rgb = RGBColor(0x05, 0x63, 0xC1)
    if _ARABIC.search(text):
        run.font.complex_script, run.font.rtl = True, True
        run.font.cs_bold, run.font.cs_italic = bold or None, None
        fonts = run._r.get_or_add_rPr().get_or_add_rFonts()
        fonts.set(qn("w:cs"), "Arial")
    if link:
        rid = par.part.relate_to(link, "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
                                 is_external=True)
        h = OxmlElement("w:hyperlink")
        h.set(qn("r:id"), rid)
        run._r.addprevious(h)
        h.append(run._r)


def blocks_docx(blocks: Sequence[Block], lang: str = "en") -> Optional[bytes]:
    """The blocks as a Word file, or None without python-docx. In Arabic the
    page and its text run right to left; a quote or a reference in English
    keeps its own direction."""
    try:
        from docx import Document
    except ImportError:
        return None
    doc = Document()
    if lang == "ar":
        _on(doc.sections[0]._sectPr, "w:bidi", ("w:rtlGutter", "w:docGrid"))
    for kind, runs in blocks:
        text = "".join(r[0] for r in runs)
        if kind in ("title", "h1"):
            par = doc.add_heading("", level=0 if kind == "title" else 1)
        else:
            par = doc.add_paragraph(style={"quote": "Intense Quote", "li": "List Bullet"}.get(kind))
        if mostly_arabic(text) or (lang == "ar" and kind not in ("quote", "ref") and _ARABIC.search(text)):
            set_rtl(par)
        for t, style, link in runs:
            add_run(par, t, bold=style == "b", italic=style == "i", link=link, blank=style == "blank")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def report_docx(res: Dict[str, Any], lang: str = "en") -> Optional[bytes]:
    return blocks_docx(report_blocks(res, lang), lang)
