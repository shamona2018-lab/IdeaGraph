"""
gap_rank.py — order author-stated gaps by how useful they are to a student, with no AI model.

    score, reasons = rank_gap(statement, topic, year, citing_count, status, caveat)

score is 0..100 (higher is shown first); reasons are plain sentences a
screen can show. Three parts: how specific the sentence is (what it names
beyond the topic's own words), how fresh it is (year, later citing papers),
and demotions for the failure types the Round 4 critic named: a general
call for more research, a sentence that only restates the topic, a finding,
a quote that points at something it does not name, an off-topic source.

Measured in Round 5 on 43 hand-judged gaps (22 real and specific, 12 vague,
9 noise): the score separates real-and-specific from the rest with AUC 0.82
(sentence length alone: 0.64). That number is IN-SAMPLE: the word lists
were revised after seeing those 43. On 22 older judged gaps it could only
be tested in part (AUC 0.60). So the score orders and folds; it never
deletes a gap.

Gaps scoring under FOLD_BELOW are shown behind a "broader gaps" fold. At 40
the unfolded list on the 43 was 72% real-and-specific (51% before).
"""
import re
import time
from typing import List, Optional, Tuple

FOLD_BELOW = 40.0
STALE_AGE = 8          # years
STALE_CITING = 100     # later papers citing the source

_STOP = set("""a an the of in on for to and or with by from as at into via over under than that this these those is are
was were be been being it its their our we they which while both also more less most least much many there thus but
has have had not can could should would may might will how what when where whether who whose such other one all about
before after within among across between through during due either already rather often nearly today each any some
do does did so if then only even very just most own same too nor no out up off per versus vs e g i etc""".split())

# words that frame a gap or describe research in general: they do not say WHAT is missing
_CUE = set("""research researcher researchers study studies studied further future more additional needed need needs
required warranted work works investigation investigations investigate investigated knowledge understanding understand
understood evidence data literature impact impacts effect effects role roles aspect aspects issue issues question
questions topic area field various several new still yet fully well better known unclear unknown limited limiting
however nevertheless finally regarding relationship relationships relation little gap gaps remain remains exist exists
current currently clarify explore examine determine important importance significant significantly main key lack
lacks lacking absence scarce scarcity insufficient insufficiently understudied overlooked neglected neglecting
uncertain elusive mystery solved focus focused focusing number result results revealed identified addressed
conclusion conclusions review suggest suggests notably particular specifically specific although though despite
unfortunately ultimately surely urgent mandatory critical greater growing previous past present presence contrast
context concerning based associated offer provide possible possibly potential use used using made progress aimed
attention draw promising tremendous""".split())

# direction words that fit almost any paper ("adopt longitudinal, interdisciplinary approaches ...")
_FILLER = set("""approach approaches method methods methodology framework frameworks strategy strategies dynamics
mechanism mechanisms system systems factor factors process processes group groups setting settings comparison
comparisons longitudinal interdisciplinary collaboration novel comprehensive holistic diverse deepen adopt develop
establish elucidate improve integrate integrating optimizing consider nature nuances ramifications complex
commonalities specialities best treatment treatments technology technologies causal causative health""".split())

_FUTURE = re.compile(r"(?i)\b(?:future|further|more|additional)\s+(?:research|stud(?:y|ies)|work|investigations?)\b"
                     r"|\bresearch\b[^.]{0,60}\bis\s+needed\b")
_NEED = re.compile(r"(?i)\b(?:need(?:ed|s)?|future|further|should|remains?\s+to\s+be|yet\s+to\s+be|unclear|unknown|"
                   r"gap|elusive|scarce|overlooked|lack\s+of\s+(?:knowledge|understanding|stud|research|evidence))")
_FINDING = re.compile(r"(?i)^(?:the\s+)?(?:results?|findings?|analysis|data)\s+(?:revealed|show(?:ed|s)?|indicate[ds]?|"
                      r"suggest(?:ed|s)?|demonstrate[ds]?)\b|\bmay\s+(?:either\s+)?be\s+(?:due|attributed)\s+to\b|"
                      r"\bwe\s+(?:found|observed|show)\b|\bdiffer(?:ed|s)?\s+significantly\b")
_LEAD = re.compile(r"(?i)^(?:(?:however|thus|therefore|finally|notably|moreover|nevertheless|unfortunately|"
                   r"in\s+particular|conclusions?|background|objective)\s*[,:]?\s*)+")
_DANGLE_START = re.compile(r"(?i)^(?:their|its|they|these|those|this|such)\b(?!\s+as\b)"
                           r"|^(?:although|though|while)\s+(?:\w+\s+)?\w+ed\b[^,]{0,40},\s*(?:their|its|they|these|those)\b")
_DEMO = re.compile(r"(?i)\b(?:these|those|this)\s+([a-z][a-z-]{3,})")
_BARE = re.compile(r"(?i)\b(?:the|this)\s+(?:research|evidence|literature|knowledge)\s+(?:is|remains|are)\s+"
                   r"(?:still\s+|very\s+|rather\s+)*(?:limited|scarce|lacking|sparse|unclear)")
_COMPARE = re.compile(r"(?i)\b(?:compared\s+(?:to|with)|relative\s+to|versus|vs\.?|in\s+contrast\s+to|across\s+"
                      r"(?!studies)|between|among\s+different|rather\s+than)\b")
_EXAMPLE = re.compile(r"(?i)\be\.g\.|\bsuch\s+as\b|\bi\.e\.|\bnamely\b|\bparticularly\b|\bincluding\b")
_LIST = re.compile(r"\b[\w-]+,\s+[\w-]+(?:\s+[\w-]+)?,?\s+(?:and|or)\s+[\w-]+")
_FACET_SPLIT = re.compile(r"(?i)\s+(?:and|in|for|of|on|with|among|during|after)\s+")


def _stem(w: str) -> str:
    w = w.lower()
    if w.endswith("ies") and len(w) > 4:
        return w[:-3] + "y"
    if w.endswith("es") and len(w) > 4 and w[-3] in "sxzh":
        return w[:-2]
    if w.endswith("s") and not w.endswith("ss") and len(w) > 3:
        return w[:-1]
    return w


def _toks(s: str) -> List[str]:
    return re.findall(r"[A-Za-z][A-Za-z0-9]*", s or "")


_CUE_S = {_stem(w) for w in _CUE}
_FILL_S = {_stem(w) for w in _FILLER}


# Round 6: sentences that are advice to practice, the study's own limits, or a claim that the gap is filled
_ADVICE = re.compile(r"(?i)\b(?:policy\s?makers?|governments?|authorities|regulators?|practitioners|clinicians|managers?|educators|teachers|"
                    r"schools|stakeholders|institutions|organi[sz]ations|companies|firms|banks|providers|health\s+systems?)\s+(?:should|must|need\s+to|ought\s+to|are\s+(?:urged|encouraged|advised))\b|"
                    r"\b(?:practical|managerial|policy|clinical)\s+implications?\b|"
                    r"\b(?:it\s+is|we)\s+recommend(?:ed)?\b|"
                    r"\bthere\s+is\s+(?:a|an)\s+(?:urgent\s+|pressing\s+|clear\s+)?need\s+(?:to|for)\s+(?:integrat\w+|implement\w*|strengthen\w*|invest\w*|adopt\w*|promot\w+|provid\w+|rais\w+|train\w*|educat\w+|regulat\w+|enforc\w+|fund\w*|scal\w+|expand\w*|support\w*|polic\w+|awareness|legislation|guidelines)\b|"
                    r"\b(?:financial|political|institutional|government|policy)\s+support\b[^.]{0,60}\b(?:is|are)\s+(?:needed|required|essential|necessary)\b|"
                    r"\b(?:should|must)\s+be\s+(?:implemented|adopted|encouraged|promoted|strengthened|enforced|prioriti[sz]ed|made\s+available|provided|offered|integrated\s+into)\b|"
                    r"\b(?:quick|urgent|immediate|effective|new|coordinated|collective|greater|more)\s+(?:and\s+\w+\s+)?(?:actions?|efforts|measures)\s+(?:are|is)\s+(?:urgently\s+)?(?:needed|required|necessary|essential)\b|"
                    r"\b(?:it\s+is\s+)?(?:necessary|essential|important|crucial)\s+to\s+strengthen\b|"
                    r"\b(?:acting|act)\s+now\b|\burgent\s+action\b|\bcall\s+(?:to|for)\s+action\b")
_OWN_LIMIT = re.compile(r"(?i)\b(?:another|a(?:n)?\s+(?:further|second|third|main|major|key|potential|important)?|one|the\s+(?:main|major|first|second|primary))\s*limitation\s+(?:is|was|of)\b|"
                       r"\blimitations?\s+of\s+(?:this|our|the\s+(?:present|current))\b|"
                       r"\b(?:we|our\s+(?:study|analysis|review|search))\s+(?:did|could|were|was|do|does)\s+not\b|"
                       r"\bwe\s+(?:were\s+unable|lacked|had\s+no)\b|"
                       r"\b(?:our|this|the\s+present|the\s+current)\s+(?:study|review|analysis|sample|dataset|data|search|model|method|approach|work|findings|results)\b[^.]{0,80}\b(?:limited|limitation|lack(?:s|ed)?|small|not\s+(?:include|generali[sz]|possible|available|able))\b|"
                       r"\b(?:was|were)\s+not\s+(?:possible|available|collected|recorded|measured|assessed|included)\b[^.]{0,40}\b(?:in\s+(?:this|our)|for\s+this)\b")
_FILLS = re.compile(r"(?i)\b(?:this|the\s+present(?:ed)?|the\s+current|our)\s+(?:study|paper|work|review|article|research)\s+"
                    r"(?:fills?|filled|addresses|addressed|bridges|bridged|closes|closed)\s+(?:the|a|this|that)\s+(?:\w+\s+){0,2}gap\b")


def _topic_stems(topic: str) -> set:
    return {_stem(w) for w in _toks(topic) if w.lower() not in _STOP and len(w) > 2}


def _is_topic(w: str, tw: set) -> bool:
    return w in tw or any(len(t) > 3 and len(w) > 3 and (w.startswith(t) or t.startswith(w)) for t in tw)


def object_words(statement: str, topic: str) -> Tuple[List[str], List[str]]:
    """(specific, filler): distinct content words beyond the topic, stop words and gap-cue words."""
    tw = _topic_stems(topic)
    spec, fill = [], []
    for x in _toks(statement):
        w = _stem(x)
        if len(w) <= 2 or x.lower() in _STOP or w in _CUE_S or _is_topic(w, tw):
            continue
        (fill if w in _FILL_S else spec).append(w)
    return sorted(set(spec)), sorted(set(fill))


def named_things(statement: str, topic: str) -> List[str]:
    """Proper names and acronyms inside the sentence (not its first word, not the topic's own)."""
    tw = _topic_stems(topic)
    body = _LEAD.sub("", statement.strip())
    words = re.findall(r"[A-Za-z][A-Za-z0-9-]*", body)
    out = []
    for i, w in enumerate(words):
        if i == 0 or w.lower() in _STOP or _stem(w) in _CUE_S:
            continue
        if (w[0].isupper() or sum(c.isupper() for c in w) >= 2) and not _is_topic(_stem(w.split("-")[0]), tw):
            out.append(w)
    return out


_GENERIC_HEADS = {"management", "self-management", "effects", "effect", "use", "study", "studies", "stability",
                  "forecasting", "answering", "reconstruction", "wellbeing", "well-being", "apps", "app"}


def facet_heads(topic: str) -> List[List[str]]:
    """For each side of the topic ("X in Y", "X and Y", "X for Y"), the words
    that can stand for it; generic words ("effects", "management") cannot."""
    out = []
    for facet in re.split(r"\s+(?:in|of|and|for|among|on)\s+", str(topic or "").strip()):
        words = [w for w in re.findall(r"[a-z0-9-]+", facet.lower()) if len(w) > 2 and w not in _STOP]
        cand = [w for w in words if w not in _GENERIC_HEADS]
        if cand:
            out.append(cand)
    return out


def missing_side(topic: str, text: str) -> Optional[str]:
    """A whole side of the topic that `text` (the gap with its paper's title;
    and opening) never mentions, else None. Field-best round 1: 8 of 30 gaps
    on the test topics were about a neighbouring field reached by a shared
    word (the judge's count)."""
    have = {_stem(w) for w in _toks(text)}
    for cand in facet_heads(topic):
        if not any(_stem(w) in have or any(len(h) > 4 and h.startswith(_stem(w)[:5]) for h in have) for w in cand):
            return " ".join(cand)
    return None


def missing_whole_facet(topic: str, caveat: str) -> Optional[str]:
    """The topic word the app says the paper lacks, when that word is a whole
    side of the topic ("X in aquaculture", "X and depression"), else None."""
    m = re.search(r"does not mention [“\"']?([\w-]+)", caveat or "")
    if not m:
        return None
    miss = _stem(m.group(1))
    for facet in _FACET_SPLIT.split(topic.strip()):
        words = [_stem(w) for w in _toks(facet) if w.lower() not in _STOP and len(w) > 2]
        if len(words) == 1 and words[0] == miss:
            return m.group(1)
    return None


def rank_gap(statement: str, topic: str, year: Optional[int] = None, citing_count: Optional[int] = None,
             status: str = "open", caveat: str = "", now_year: Optional[int] = None) -> Tuple[float, List[str]]:
    s = (statement or "").strip()
    now_year = int(now_year or time.gmtime().tm_year)
    reasons: List[str] = []
    flags: List[str] = []
    spec, fill = object_words(s, topic)
    n = len(spec)
    body = _LEAD.sub("", s)

    # ── specificity (0..60) ──
    pts = 6.0 * min(n, 5) + 2.0 * min(max(n - 5, 0), 7)   # first few named things count most
    reasons.append(f"names {n} thing{'s' if n != 1 else ''} beyond the topic"
                   + (f" ({', '.join(spec[:5])}{'…' if n > 5 else ''})" if n else ""))
    names = named_things(s, topic)
    if names:
        pts += 6; reasons.append("names a particular thing or place: " + ", ".join(sorted(set(names))[:3]))
    if _COMPARE.search(s):
        pts += 6; reasons.append("asks for a comparison")
    if _EXAMPLE.search(s) or _LIST.search(s):
        pts += 5; reasons.append("lists concrete items")
    nums = [x for x in re.findall(r"\b\d+(?:\.\d+)?\b", s) if x not in re.findall(r"\b\d+(?:\.\d+)?\b", topic)]
    if nums:
        pts += 3; reasons.append("contains a number")
    nwords = len(s.split())
    if nwords < 12:
        pts -= 6; reasons.append(f"very short ({nwords} words)")
    pts = max(0.0, min(60.0, pts))

    # ── demotions for the named failure types ──
    pen = 0.0
    if _FUTURE.search(s) and (n <= 1 or len(fill) >= n):
        pen += 22; flags.append("boilerplate")
        reasons.append("a general call for more research: directions that fit any paper, little named (boilerplate)")
    elif n < 3:
        pen += 14; flags.append("restates_topic")
        reasons.append("adds almost nothing to the topic itself")
    dang = bool(_DANGLE_START.search(body)) or bool(_BARE.search(s))
    if not dang:
        tw = _topic_stems(topic)
        for m in _DEMO.finditer(s):
            noun = _stem(m.group(1))
            before = {_stem(w) for w in _toks(s[:m.start()])}
            if noun not in before and not _is_topic(noun, tw) and noun not in ("study", "review", "paper", "gap"):
                dang = True
    if dang:
        pen += 10; flags.append("dangling")
        reasons.append("points at something the sentence does not name (cannot stand alone)")
    if _FINDING.search(s):
        if _NEED.search(s):
            pen += 5; flags.append("finding_mixed")
            reasons.append("opens with a finding before the gap")
        else:
            pen += 25; flags.append("finding")
            reasons.append("reads as a result, not a gap")
    if _FILLS.search(s):
        pen += 30; flags.append("filled")
        reasons.append("the paper says it fills this gap itself")
    if not _FUTURE.search(s):
        if _ADVICE.search(s):
            pen += 30; flags.append("advice")
            reasons.append("advice for policy or practice, not a question for research")
        elif _OWN_LIMIT.search(s):
            pen += 25; flags.append("own_limit")
            reasons.append("a limit of the paper's own study, not a gap in the field")
    facet = missing_whole_facet(topic, caveat)
    if facet:
        pen += 35; flags.append("off_topic_facet")
        reasons.append(f"the source paper never mentions “{facet}”, half of the topic (likely off-topic)")
    elif "does not mention" in (caveat or ""):
        pen += 6; flags.append("off_topic_word")
        reasons.append("the source paper misses one topic word (adjacent work)")
    if len(s) >= 399 and not re.search(r"[.!?]$", s):
        pen += 4; flags.append("truncated"); reasons.append("the quote is cut off")

    # ── freshness (0..25) ──
    fresh = 12.0
    if year:
        age = max(0, now_year - int(year))
        fresh = max(0.0, 25.0 - 3.0 * max(0, age - 2))
        if is_stale(year, citing_count, now_year):
            pen += 10; flags.append("stale")
            reasons.append(f"old and much cited ({year}, {citing_count} citing papers): probably worked on since")
        elif age >= STALE_AGE:
            reasons.append(f"old ({year})")
        elif age <= 2:
            reasons.append(f"recent ({year})")
    # ── status (0..15) ──
    st = 15.0 if (status or "open") == "open" else 7.0
    if st < 15:
        reasons.append("stated as the paper's own starting point, so that paper may fill it")

    score = max(0.0, min(100.0, pts + fresh + st - pen))
    reasons.append("flags: " + (", ".join(flags) if flags else "none"))
    return round(score, 1), reasons


def is_stale(year: Optional[int], citing_count: Optional[int], now_year: Optional[int] = None) -> bool:
    """Old and much cited: the gap has probably been worked on since. A
    mark for the reader, not proof (nobody checked that it was filled)."""
    try:
        age = int(now_year or time.gmtime().tm_year) - int(year or 0)
    except (TypeError, ValueError):
        return False
    return bool(year) and age >= STALE_AGE and int(citing_count or 0) >= STALE_CITING


def flags_of(reasons: List[str]) -> List[str]:
    f = reasons[-1][len("flags: "):] if reasons else "none"
    return [] if f == "none" else f.split(", ")
