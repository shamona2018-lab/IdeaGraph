"""
grant_proposal.py — turn an idea into a grant proposal shaped for a
chosen funder, with a budget skeleton.

Each funder template lists the sections that funder's proposals are
usually organised around, in its own vocabulary (NSF "Intellectual Merit"
and "Broader Impacts", NIH "Specific Aims" and "Significance / Innovation /
Approach", ERC "Extended Synopsis", and so on), with typical length notes.
Calls change: every template says to check the current call, and limits
are marked "typical".

Sections are filled from the idea's own fields. Anything the authors must
supply (preliminary data, team, institution rates) is a [BRACKET], never
invented. With an LLM client, one extra call rewrites the filled sections
in the funder's register; on any failure the template text is kept.

The budget skeleton picks line items from what the idea needs (compute,
data, annotation, travel) using the funder's cost categories and overhead
rule. With a total, it splits it by a suggested share per line; without
one, amounts are [AMOUNT] placeholders.

Public API:
    FUNDERS
    build_proposal(idea, funder="nsf", years=3, total_budget=None, topic="",
                   overhead_rate=None, references=None, client=None) → GrantProposal
    budget_skeleton(idea, funder, years, total_budget, overhead_rate) → list[dict]
    references_from_papers(papers)                           → list[str]
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence

# ── Funder templates ────────────────────────────────────────────────────────
# Each section: (heading, idea-fill recipe key, length note)
FUNDERS: Dict[str, Dict[str, Any]] = {
    "nsf": {
        "label": "NSF (US) — research proposal",
        "sections": [
            ("Project Summary: Overview", "overview", "Project Summary is 1 page in total"),
            ("Project Summary: Intellectual Merit", "merit", ""),
            ("Project Summary: Broader Impacts", "impacts", ""),
            ("Project Description: Objectives and Hypothesis", "objectives",
             "Project Description is typically up to 15 pages"),
            ("Project Description: Background and Prior Work", "background", ""),
            ("Project Description: Research Plan", "plan", ""),
            ("Project Description: Evaluation and Risks", "risks", ""),
            ("Broader Impacts Plan", "impacts_plan", ""),
            ("Results from Prior NSF Support", "prior_support", "Required if the PI had NSF funding recently"),
            ("Timeline", "timeline", ""),
        ],
        "cost_categories": ["Senior personnel", "Other personnel", "Fringe benefits",
                            "Equipment", "Travel", "Participant support",
                            "Other direct costs", "Indirect costs"],
        "overhead": "Indirect costs at your institution's negotiated rate: [RATE]% of modified total direct costs.",
        "overhead_rate": None,
    },
    "nih": {
        "label": "NIH (US) — R21/R01-style application",
        "sections": [
            ("Specific Aims", "aims", "Typically 1 page"),
            ("Research Strategy: Significance", "significance",
             "Research Strategy is typically 6 pages for R21, 12 for R01"),
            ("Research Strategy: Innovation", "innovation", ""),
            ("Research Strategy: Approach", "plan", ""),
            ("Preliminary Data", "preliminary", "Optional for R21, expected for R01"),
            ("Potential Problems and Alternative Strategies", "risks", ""),
            ("Timeline and Milestones", "timeline", ""),
        ],
        "cost_categories": ["Personnel", "Equipment", "Supplies", "Travel",
                            "Other expenses", "Facilities & administrative (F&A)"],
        "overhead": "F&A at your institution's negotiated rate: [RATE]%. Modular budgets go in $25,000 modules when direct costs are $250,000 a year or less.",
        "overhead_rate": None,
    },
    "erc": {
        "label": "ERC (EU) — Starting/Consolidator-style proposal",
        "sections": [
            ("B1: Extended Synopsis", "overview", "Typically 5 pages"),
            ("B2a: State of the Art and Objectives", "background",
             "B2 is typically 14 pages"),
            ("B2b: Methodology", "plan", ""),
            ("B2c: High-Risk / High-Gain Rationale", "high_gain", ""),
            ("Resources", "resources_text", ""),
            ("Timeline and Work Packages", "timeline", ""),
        ],
        "cost_categories": ["Personnel", "Travel and subsistence", "Equipment",
                            "Other goods, works and services", "Indirect costs"],
        "overhead": "Indirect costs at the Horizon Europe flat rate of 25% of eligible direct costs (excluding subcontracting).",
        "overhead_rate": 0.25,
    },
    "ukri": {
        "label": "UKRI (UK) — standard research grant",
        "sections": [
            ("Vision", "overview", ""),
            ("Approach", "plan", ""),
            ("Applicant and Team Capability", "team", ""),
            ("Ethics and Responsible Research", "ethics", ""),
            ("Justification of Resources", "resources_text", ""),
            ("Timeline", "timeline", ""),
        ],
        "cost_categories": ["Directly incurred: staff", "Directly incurred: travel",
                            "Directly incurred: other", "Directly allocated",
                            "Indirect costs and estates"],
        "overhead": "Costed at full economic cost (FEC); UKRI usually funds 80% of FEC.",
        "overhead_rate": None,
    },
    "foundation": {
        "label": "Private foundation / industry research gift",
        "sections": [
            ("Summary", "overview", "Usually 1-2 pages in total for a letter of intent"),
            ("The Problem and Why It Matters", "significance", ""),
            ("Approach", "plan", ""),
            ("Milestones and Deliverables", "timeline", ""),
            ("Expected Impact", "impacts", ""),
            ("Team", "team", ""),
        ],
        "cost_categories": ["Personnel", "Compute and equipment", "Data", "Travel",
                            "Overhead"],
        "overhead": "Many foundations cap overhead (often 10-15%); check the call: [RATE]%.",
        "overhead_rate": None,
    },
}

# Budget lines: (category hint, label, share of direct costs, trigger regex or None=always)
_LINES = [
    ("person", "PI effort ([N] months/year)", 0.18, None),
    ("person", "Graduate student or postdoc ([N] FTE)", 0.42, None),
    ("equip", "GPU / cloud compute", 0.14, r"gpu|compute|train|cluster|cloud|a100|h100|tpu|simulat"),
    ("other", "Dataset licences or acquisition", 0.06, r"dataset|data|corpus|benchmark|licen"),
    ("other", "Annotation / participant payments", 0.08, r"annotat|label|crowd|participant|survey|user stud|human"),
    ("travel", "Conference travel (1-2 trips/year)", 0.07, None),
    ("other", "Publication / open-access fees", 0.03, None),
    ("equip", "Lab equipment or sensors", 0.10, r"sensor|device|hardware|robot|microscop|equipment|wet lab"),
]

_CATEGORY_FOR = {
    "nsf": {"person": "Other personnel", "equip": "Other direct costs", "travel": "Travel", "other": "Other direct costs"},
    "nih": {"person": "Personnel", "equip": "Other expenses", "travel": "Travel", "other": "Supplies"},
    "erc": {"person": "Personnel", "equip": "Other goods, works and services", "travel": "Travel and subsistence", "other": "Other goods, works and services"},
    "ukri": {"person": "Directly incurred: staff", "equip": "Directly incurred: other", "travel": "Directly incurred: travel", "other": "Directly incurred: other"},
    "foundation": {"person": "Personnel", "equip": "Compute and equipment", "travel": "Travel", "other": "Data"},
}


@dataclass
class GrantProposal:
    funder: str
    funder_label: str
    title: str
    sections: List[Dict[str, str]]          # {"heading", "note", "text"}
    budget: List[Dict[str, Any]]            # {"category", "item", "year_amount", "total"}
    budget_note: str
    years: int
    total_budget: Optional[float] = None
    references: List[str] = field(default_factory=list)
    used_llm: bool = False
    error: Optional[str] = None

    @property
    def placeholders(self) -> int:
        return len(re.findall(r"\[[A-Z][A-Z0-9 :/,'()-]*\]", self.to_markdown()))

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["placeholders"] = self.placeholders
        return d

    def to_markdown(self) -> str:
        out = [f"# {self.title}", "",
               f"**Funder template:** {self.funder_label} · **Duration:** {self.years} year(s) · "
               f"**Drafted:** {datetime.now().strftime('%B %d, %Y')}", "",
               "> Section names and typical lengths follow this funder's usual structure. "
               "Check the current call for exact requirements. Fill every [BRACKET].", ""]
        for s in self.sections:
            out.append(f"## {s['heading']}")
            if s.get("note"):
                out.append(f"_{s['note']}._")
            out += ["", s["text"].strip(), ""]
        out += ["## Budget Skeleton", "",
                "| Category | Item | Per year | Total |", "|---|---|---|---|"]
        for b in self.budget:
            out.append(f"| {b['category']} | {b['item']} | {b['year_amount']} | {b['total']} |")
        out += ["", self.budget_note, ""]
        if self.references:
            out += ["## References", ""] + [f"[{i}] {r}" for i, r in enumerate(self.references, 1)] + [""]
        return "\n".join(out)


def to_docx(proposal: "GrantProposal") -> Optional[bytes]:
    """The proposal as a .docx (headings, paragraphs, real tables); None
    when python-docx isn't installed."""
    try:
        from docx import Document
    except ImportError:
        return None
    import io
    doc = Document()
    table_rows: List[List[str]] = []

    def flush():
        if not table_rows:
            return
        t = doc.add_table(rows=len(table_rows), cols=len(table_rows[0]))
        t.style = "Table Grid"
        for i, row in enumerate(table_rows):
            for j, cell in enumerate(row[:len(table_rows[0])]):
                t.cell(i, j).text = cell.replace("**", "")
        table_rows.clear()

    for line in proposal.to_markdown().splitlines():
        line = line.rstrip()
        if line.startswith("|"):
            cells = [c.strip() for c in line.strip("|").split("|")]
            if not all(re.fullmatch(r"-+", c) for c in cells):
                table_rows.append(cells)
            continue
        flush()
        if line.startswith("# "):
            doc.add_heading(line[2:], level=0)
        elif line.startswith("## "):
            doc.add_heading(line[3:], level=1)
        elif re.match(r"^\d+\. ", line):
            doc.add_paragraph(re.sub(r"^\d+\. ", "", line), style="List Number")
        elif line:
            doc.add_paragraph(line.replace("**", "").lstrip("> ").strip("_"))
    flush()
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _first_sentences(text: str, n: int = 2) -> str:
    parts = re.split(r"(?<=[.!?])\s+", (text or "").strip())
    return " ".join(p for p in parts[:n] if p)


def _lc(s: str) -> str:
    """Lower-case a leading capital so a sentence can continue: 'Pruned' → 'pruned'
    (acronyms like 'GPU' are left alone)."""
    if len(s) > 1 and s[0].isupper() and not s[1].isupper():
        return s[0].lower() + s[1:]
    return s


def _fill(key: str, d: Dict[str, Any], topic: str, years: int) -> str:
    title = d.get("title") or "this project"
    mot = (d.get("motivation") or "").strip() or "[MOTIVATION: the problem and who has it]"
    method = (d.get("method") or "").strip() or "[METHOD]"
    hyp = (d.get("hypothesis") or "").strip() or "[HYPOTHESIS]"
    out = (d.get("expected_outcome") or "").strip() or "[EXPECTED OUTCOME]"
    risk = (d.get("risk_assessment") or "").strip()
    res = (d.get("resources") or "").strip()
    field_ = topic or "[FIELD]"
    recipes = {
        "overview": (f"{_first_sentences(mot)} We propose {title}: {_first_sentences(method, 1)} "
                     f"Our central hypothesis is that {_lc(hyp)} "
                     f"Expected outcome: {out}"),
        "merit": (f"This project advances {field_} by testing a clear, falsifiable hypothesis: {hyp} "
                  f"The approach is new because {_first_sentences(method, 1).rstrip('.')}, "
                  "which [HOW IT DIFFERS FROM THE CLOSEST PRIOR WORK]."),
        "impacts": ("Beyond the research community, the results will [SOCIETAL OR PRACTICAL BENEFIT]. "
                    "We will release code and data openly and train [N] students, including "
                    "[OUTREACH OR BROADENING-PARTICIPATION ACTIVITY]."),
        "impacts_plan": ("1. Open release of code, models and data under [LICENCE].\n"
                         "2. Training and mentoring: [N] graduate and [N] undergraduate researchers.\n"
                         "3. Outreach: [ACTIVITY, PARTNER, AUDIENCE].\n"
                         "4. How impact will be measured: [METRIC]."),
        "objectives": (f"**Hypothesis.** {hyp}\n\n**Objectives.**\n"
                       f"1. Build the method: {_first_sentences(method, 1)}\n"
                       "2. Test the hypothesis against [BASELINES] on [DATASETS].\n"
                       f"3. Establish when and why it works: {out}"),
        "aims": (f"{_first_sentences(mot)} The long-term goal is [LONG-TERM GOAL]. The objective "
                 f"of this application is to test the hypothesis that {_lc(hyp)}\n\n"
                 f"**Aim 1.** Develop and validate the approach: {_first_sentences(method, 1)}\n\n"
                 "**Aim 2.** Test the hypothesis against [COMPARATORS] in [SETTING OR COHORT].\n\n"
                 f"**Aim 3.** Characterise limits and failure modes.\n\n"
                 f"**Expected outcome.** {out}"),
        "background": (f"{mot}\n\nThe closest prior work is [CITE]. It [WHAT IT DOES], but "
                       "[WHAT IT CANNOT DO]. This project fills that gap."),
        "significance": (f"{mot}\n\nIf the hypothesis holds, the expected outcome is: {out} "
                         "This matters because [WHO BENEFITS AND HOW]."),
        "innovation": (f"{_first_sentences(method, 1)} Unlike [CITE], which [LIMITATION], this "
                       "approach [KEY DIFFERENCE]. The project also introduces [NEW TOOL, DATASET "
                       "OR CONCEPT]."),
        "plan": (f"{method}\n\n**Evaluation.** We will compare against [BASELINES] on [DATASETS], "
                 "measuring [METRICS] with [N] seeds and [STATISTICAL TEST]."),
        "preliminary": ("[PRELIMINARY RESULT: a figure or table showing the effect exists, "
                        "even at small scale]."),
        "risks": ((risk + "\n\n") if risk else "") +
                 "**Main risk:** [ASSUMPTION THAT COULD FAIL]. **Fallback:** [ALTERNATIVE]. "
                 "**Early check:** [MILESTONE BY MONTH N THAT TELLS US].",
        "high_gain": (f"The gain: {out} The risk: [WHAT COULD FAIL]. The project is structured "
                      "so that [EARLY WORK PACKAGE] yields a publishable result even if the main "
                      "hypothesis fails."),
        "prior_support": ("[AWARD NUMBER, AMOUNT, PERIOD, TITLE]; Intellectual Merit: [RESULTS]; "
                          "Broader Impacts: [RESULTS]; publications: [LIST]. Write \"None\" if not applicable."),
        "team": ("[PI NAME] brings [EXPERTISE]. [CO-I / COLLABORATOR] brings [EXPERTISE]. "
                 "Together the team has [RELEVANT TRACK RECORD]."),
        "ethics": ("[DATA PROTECTION, CONSENT, DUAL-USE OR ENVIRONMENTAL CONSIDERATIONS, and how "
                   "they are handled]."),
        "resources_text": ((f"The project needs: {res}\n\n" if res else "") +
                           "See the budget skeleton below; each line needs a one-sentence justification."),
        "timeline": _timeline(years),
    }
    return recipes.get(key, "[CONTENT]")


def _timeline(years: int) -> str:
    years = max(1, int(years))
    rows = ["| Period | Work | Milestone |", "|---|---|---|"]
    phases = [("Set-up, data and baselines", "Baselines reproduced"),
              ("Method development", "Prototype beats baseline on [DATASET]"),
              ("Full evaluation and ablations", "Main paper submitted"),
              ("Generalisation and release", "Code, data and second paper released")]
    months = years * 12
    step = months / len(phases)
    for i, (work, ms) in enumerate(phases):
        a, b = int(round(i * step)) + 1, int(round((i + 1) * step))
        rows.append(f"| Months {a}-{b} | {work} | {ms} |")
    return "\n".join(rows)


def _money(x: float) -> str:
    return f"${x:,.0f}"


def budget_skeleton(idea: Dict[str, Any], funder: str = "nsf", years: int = 3,
                    total_budget: Optional[float] = None,
                    overhead_rate: Optional[float] = None) -> List[Dict[str, Any]]:
    """Budget rows. `overhead_rate` (e.g. 0.55) is your institution's rate;
    funders with a fixed rate (ERC) use theirs. Without any rate, a given
    total is treated as direct costs and the Total row says so."""
    f = FUNDERS[funder]
    text = " ".join(str(idea.get(k) or "") for k in ("method", "resources", "hypothesis", "title")).lower()
    chosen = [(c, lbl, share) for c, lbl, share, trig in _LINES if trig is None or re.search(trig, text)]
    rate = f["overhead_rate"] if f["overhead_rate"] is not None else overhead_rate
    direct = None
    if total_budget:
        # total = direct × (1 + rate) when the rate is known; otherwise treat total as direct.
        direct = float(total_budget) / (1 + rate) if rate else float(total_budget)
    norm = sum(s for _, _, s in chosen)
    rows = []
    cats = _CATEGORY_FOR[funder]
    for c, lbl, share in chosen:
        if direct is None:
            per, tot = "[AMOUNT]", "[AMOUNT]"
        else:
            t = direct * share / norm
            per, tot = _money(t / years), _money(t)
        rows.append({"category": cats[c], "item": lbl, "year_amount": per, "total": tot})
    oh_cat = f["cost_categories"][-1]
    if rate and direct is not None:
        kind = "flat rate" if f["overhead_rate"] is not None else "your institution's rate"
        rows.append({"category": oh_cat, "item": f"{rate * 100:g}% {kind}",
                     "year_amount": _money(direct * rate / years), "total": _money(direct * rate)})
    else:
        rows.append({"category": oh_cat, "item": "[RATE]% of direct costs",
                     "year_amount": "[AMOUNT]", "total": "[AMOUNT]"})
    rows.append({"category": "**Total**" if (rate or not total_budget) else "**Total direct**",
                 "item": "" if (rate or not total_budget) else "add indirect costs on top",
                 "year_amount": _money(total_budget / years) if total_budget else "[AMOUNT]",
                 "total": _money(total_budget) if total_budget else "[AMOUNT]"})
    return rows


_LLM_SYSTEM = (
    "You edit grant proposals for {funder}. Rewrite each section below in that "
    "funder's register: concrete, confident, reviewer-friendly. Keep every [BRACKET] "
    "placeholder exactly as written and never invent results, citations, names or "
    "numbers. Return ONLY JSON: {{\"sections\": {{heading: text}}}} with the same headings."
)


def build_proposal(idea: Dict[str, Any], funder: str = "nsf", years: int = 3,
                   total_budget: Optional[float] = None, topic: str = "",
                   overhead_rate: Optional[float] = None,
                   references: Optional[Sequence[str]] = None,
                   client: Any = None) -> GrantProposal:
    if funder not in FUNDERS:
        raise ValueError(f"unknown funder {funder!r}; available: {sorted(FUNDERS)}")
    years = max(1, min(10, int(years)))
    f = FUNDERS[funder]
    d = idea.to_dict() if hasattr(idea, "to_dict") else dict(idea or {})
    sections = [{"heading": h, "note": note, "text": _fill(key, d, topic, years)}
                for h, key, note in f["sections"]]
    used_llm, error = False, None
    if client is not None:
        editable = {s["heading"]: s["text"] for s in sections if not s["heading"].startswith("Timeline")}
        try:
            from acceptance_predictor import _parse_llm_json
            resp = client.call(system=_LLM_SYSTEM.format(funder=f["label"]),
                               user=json.dumps({"idea_title": d.get("title"), "sections": {
                                   # Trim each section, not the JSON, so the payload stays valid.
                                   h: str(t)[:12000 // max(1, len(editable))] for h, t in editable.items()}},
                                   ensure_ascii=False, default=str),
                               max_tokens=3000, temperature=0.3, json_mode=True)
            parsed = _parse_llm_json(getattr(resp, "text", "")) if getattr(resp, "success", False) else None
            got = parsed.get("sections") if isinstance(parsed, dict) else None
            if isinstance(got, dict) and got:
                for s in sections:
                    new = got.get(s["heading"])
                    # Keep the template when the rewrite dropped placeholders.
                    if isinstance(new, str) and new.strip() and \
                            set(re.findall(r"\[[^\]]+\]", s["text"])) <= set(re.findall(r"\[[^\]]+\]", new)):
                        s["text"] = new
                        used_llm = True
            if not used_llm:
                error = "LLM rewrite unavailable or dropped placeholders; template text kept"
        except Exception as e:
            error = f"LLM call raised: {e!r}; template text kept"
    return GrantProposal(
        funder=funder, funder_label=f["label"],
        title=d.get("title") or "Untitled proposal",
        sections=sections,
        budget=budget_skeleton(d, funder, years, total_budget, overhead_rate),
        budget_note=(f["overhead"].replace("[RATE]", f"{overhead_rate * 100:g}")
                     if overhead_rate and f["overhead_rate"] is None else f["overhead"]) + (" Suggested split; replace with your institution's actual costs."
                                     if total_budget else ""),
        years=years, total_budget=total_budget,
        references=[str(r) for r in (references or [])][:12],
        used_llm=used_llm, error=error,
    )


def references_from_papers(papers: Sequence[Dict[str, Any]], limit: int = 8) -> List[str]:
    """Format DAG or prior-art papers as reference lines."""
    out = []
    for p in list(papers or [])[:limit]:
        if not isinstance(p, dict) or not p.get("title"):
            continue
        authors = p.get("authors") or ""
        if isinstance(authors, list):
            authors = ", ".join((a.get("name", "") if isinstance(a, dict) else str(a)) for a in authors[:3])
        year = f" ({p['year']})" if p.get("year") else ""
        out.append(f"{authors + '. ' if authors else ''}\"{p['title']}\"{year}.")
    return out
