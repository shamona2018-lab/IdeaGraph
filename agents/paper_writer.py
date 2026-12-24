"""
agents/paper_writer.py - Stage 6: Generate full LaTeX scientific papers.

Produces complete academic papers with 8 sections, figures, tables, and references.
"""

from __future__ import annotations
import re
from typing import Any, Callable, Dict, List, Optional

from agents.base_agent import BaseAgent


# "We achieve 92%", "Accuracy rose from 71% to 89%", "results show ...": claims
# a proposal cannot make. Plans ("we will show", "should improve") and cited
# prior work are kept.
_OWN = re.compile(r"\b(?:we|our|ours|(?:the|this) (?:proposed|presented)|this (?:paper|work|study))\b", re.I)
_TALK = re.compile(r"\b(?:results?|experiments?|evaluations?)\b", re.I)
_PRIOR = re.compile(r"\b(?:previous|prior|earlier|existing|past|other|published|recent)\b", re.I)
_STRONG = re.compile(
    r"\b(?:achiev|attain|outperform|surpass|exceed)(?:es|e|s|ed|ing)?\b|\bbeat(?:s|en|ing)?\b"
    r"|\b(?:rose|risen|rises|fell|fallen|climb(?:s|ed)|scor(?:es|ed)(?=\s+(?:an?\s+|about\s+)?\d))\b", re.I)
_VERB = re.compile(
    _STRONG.pattern + r"|\b(?:obtain(?:s|ed)?|observ(?:e|es|ed)|found|find|show(?:s|ed|n)?|"
    r"demonstrat(?:e|es|ed)|improv(?:e|es|ed|ing)|reduc(?:e|es|ed|ing)|reach(?:es|ed|ing)?|"
    r"yield(?:s|ed|ing)?|confirm(?:s|ed)?|indicat(?:e|es|ed)|reveal(?:s|ed)?)\b", re.I)
_CHANGE = re.compile(
    r"\b(?:increas|decreas)(?:e|es|ed|ing)\b|\b(?:boost|gain|lower|drop|deliver|rais|grow|jump)"
    r"(?:e|s|es|ed|ped|ing)?\b|\b(?:grew|cuts?|halv(?:es|ed)|doubl(?:es|ed)|went|recorded|reported|measured|hits?|match(?:es|ed)|led|leads|"
    r"(?:is|are|was|were)\b(?=[^.]*\b(?:more|less|higher|lower|better|worse|faster|slower|smaller|larger)\b))", re.I)
_METRIC = re.compile(
    r"\b(?:accurac(?:y|ies)|precision|recall|f1|auc|auroc|bleu|rouge|perplexity|error(?: rate)?s?|loss|"
    r"latency|throughput|performance|speed-?up|sensitivity|specificity|rmse|mae|map|miou)\b", re.I)
_NUM = r"(?<![\w.\-])\d[\d,]*(?:\.\d+)?"
_NUM_WORD = r"(?:one|two|three|four|five|six|seven|eight|nine|ten|twenty|thirty|forty|fifty|half)"
_UNIT = r"(?:\s*\\?%|[\s-]*(?:percent(?:age)?|points?|times|fold)\b|\s?[x×](?![\w]))"
_ANY_NUM = re.compile(
    r"(?<!table )(?<!figure )(?<!section )(?<!equation )(?<!step )(?<!stage )(?<!phase )(?<!in )(?<!top-)" + _NUM
    + r"|\b" + _NUM_WORD + _UNIT + r"|\b(?:two|three|four|five|ten)fold\b|\b(?:halved|halves|doubled|doubles)\b", re.I)
_MEASURED = re.compile(
    _NUM + _UNIT + r"|(?<![\w.\-])0?\.\d+|\b" + _NUM_WORD + _UNIT + r"|\b(?:two|three|four|five|ten)fold\b", re.I)
_FROM_TO = re.compile(r"\bfrom\s+(?:about\s+|roughly\s+)?(" + _NUM + r")(\s*\\?%)?[^.;]{0,20}?\bto\s+"
                      r"(?:about\s+|roughly\s+)?(" + _NUM + ")", re.I)
_METRIC_IS = re.compile(_METRIC.pattern + r"[^.;,]{0,30}?(?:\b(?:is|was|were|are|of|at)\b|[=:])\s*(?:about\s+)?(?:"
                        + _MEASURED.pattern + r")|(?:" + _MEASURED.pattern + r")\s*(?:more|less|higher|lower|better|worse|faster|"
                        r"slower|smaller|larger|improvement|reduction|gain|increase|decrease)\b", re.I)
_GOAL = re.compile(r"\b(?:target|goal|at least|threshold|minimum|required|desired|chance|smallest)\b", re.I)
# Settings of the experiment, not something it measured.
_SETTING = re.compile(r"\b(?:learning rate|lr|dropout|batch size|weight decay|temperature|epochs?|warm-?up|"
                      r"dimension\w*|resolution|(?:mask|sampling|sample|noise) \w+|samples?|images|sequence length)\b", re.I)
_CITED = r"(?:\\cite\w*\*?(?:\[[^\]]*\])*\{[^}]+\}|\[\s*P?\s*\d+(?:\s*[,–-]\s*P?\s*\d+)*\s*\]|\bet al\b\.?" \
         r"|\([^()]*[^\W\d_][^()]*,?\s(?:19|20)\d\d[a-z]?\)|[^\W\d_]+ \((?:19|20)\d\d[a-z]?\))"
_CITATION = re.compile(_CITED, re.I)
_CITED_SUBJECT = re.compile(_CITED + r"\s*(?:,?\s*(?:who|which|that)\s+)?(?:\w+ly\s+)?$", re.I)
# A plan word counts only where it governs the verb that follows it.
_PLANNED = re.compile(
    r"\b(?:will|would|should|could|may|might|can|cannot|must|shall)\s+(?:not\s+)?(?:be\s+|have\s+)?(?:\w+ly\s+)*$"
    r"|(?<!able )(?<!managed )(?<!known )(?<!shown )(?<!found )(?<!observed )(?<!seen )(?<!proven )(?<!helped )"
    r"(?<!proved )\bto\s+(?:\w+ly\s+)?$"
    r"|\b(?:whether|if|we (?:hypothesi[sz]e|expect|predict)(?: that)?|hypothesis(?: is)?(?: that|:))"
    r"(?:\s+(?!that\b|and\b|but\b)[\w-]+){1,8}\s+$", re.I)
# "We will show that it improves recall": the second verb hangs on the first.
_PLANNED_THAT = re.compile(r"\b(?:will|would|should|could|to)\s+(?:\w+ly\s+)?\w+\s+(?:that|how)"
                           r"(?:\s+(?!that\b|and\b|but\b)[\w-]+){1,8}\s+$", re.I)
_NOT_AN_END = r"(?<!\bal\.)(?<!\be\.g\.)(?<!\bi\.e\.)(?<!\bvs\.)(?<!\bcf\.)(?<!\b[Ff]ig\.)(?<!\b[Ee]q\.)(?<!\b[Ss]ec\.)"
# A sentence may run over a line break; a list item, heading or new paragraph ends it.
_SENTENCES = re.compile(r"((?<=[.!?])" + _NOT_AN_END + r"\s+|\n\s*\n|\n(?![ \t]*[a-z0-9(\[$])|\n(?=[ \t]*\d+[.)]\s))")


def _claims_result(s: str, own_only: bool = False) -> bool:
    """Does this sentence report a result as if it had been measured?"""
    number, measured, metric = _ANY_NUM.search(s), _MEASURED.search(s), _METRIC.search(s)
    cited, setting = _CITATION.search(s), _SETTING.search(s) and not metric
    planned = False
    for m in sorted([*_VERB.finditer(s), *_CHANGE.finditer(s)], key=lambda m: m.start()):
        before = s[:m.start()]
        if _PLANNED.search(before) or (not number and _PLANNED_THAT.search(before)):
            planned = True
            continue
        listed = _VERB.fullmatch(m.group())
        if _OWN.search(before) and not _CITED_SUBJECT.search(before):
            if listed and (number or not own_only) or measured and not setting:
                return True
        if own_only or cited:
            continue
        if listed and (_TALK.search(before) or number and _STRONG.fullmatch(m.group())) \
                and (number or not _PRIOR.search(before)):
            return True
        if number and (measured or metric) and not setting:
            return True
    if own_only or cited or planned:
        return False
    ft = _FROM_TO.search(s)
    if ft and (metric or ft.group(2)) and not setting and (ft.group(1), ft.group(3)) not in (("0", "1"), ("0", "100")) \
            and (metric or not re.search(r"\b(?:rang|var|sweep|span)\w*\b", s, re.I)):
        return True
    return bool(_METRIC_IS.search(s)) and not _GOAL.search(s)


def _drop_result_claims(text: str, own_only: bool = False) -> str:
    """Remove sentences that report a result nobody measured. `own_only`: just
    those that give a number for this paper's own method (Related Work)."""
    parts = _SENTENCES.split(str(text or ""))
    out: List[str] = []
    for i in range(0, len(parts), 2):
        gap = parts[i + 1] if i + 1 < len(parts) else ""
        if not _claims_result(parts[i], own_only):
            out += [parts[i], gap]
        elif "\n" in gap and out and "\n" not in out[-1]:
            out[-1] = gap
    return "".join(out).rstrip(" ") if len(out) < len(parts) else str(text or "")


class PaperWriter(BaseAgent):
    """Generate full LaTeX scientific papers from research artifacts."""

    SECTIONS = [
        "abstract", "introduction", "related_work", "method",
        "experimental_setup", "results", "discussion", "conclusion",
    ]

    def __init__(self):
        super().__init__(temperature=0.4)

    def write(
        self,
        idea: Dict[str, Any],
        experiment_plan: Dict[str, Any],
        analysis: Dict[str, Any],
        dag_summary: Optional[Dict[str, Any]] = None,
        on_progress: Optional[Callable[[str], None]] = None,
    ) -> Dict[str, str]:
        """
        Generate a full paper.

        Returns dict with:
        - "latex": full LaTeX source
        - "markdown": markdown version
        - "title": paper title
        - "sections": dict of {section_name: content}
        """
        if on_progress:
            on_progress(f"Writing paper: {idea.get('title', '')[:50]}")

        # Without a finished experiment nothing was measured: the sections that
        # would carry results are written here, not by the model.
        no_results = not analysis.get("execution_success")
        fixed = self._sections_without_results(idea, experiment_plan, analysis) if no_results else {}

        sections = {}
        for section_name in self.SECTIONS:
            if section_name in fixed:
                sections[section_name] = fixed[section_name]
                continue
            if on_progress:
                on_progress(f"  Writing section: {section_name}...")
            text = self._write_section(
                section_name, idea, experiment_plan, analysis, dag_summary
            )
            sections[section_name] = (
                _drop_result_claims(text, own_only=section_name == "related_work") if no_results else text)

        # Build references from DAG
        references = self._build_references(dag_summary)

        # Compile full LaTeX
        title = idea.get("title", "Untitled Research Paper")
        latex = self._compile_latex(title, sections, references)
        markdown = self._compile_markdown(title, sections)

        if on_progress:
            on_progress(f"Paper complete: {len(latex)} chars LaTeX, 8 sections")

        return {
            "latex": latex,
            "markdown": markdown,
            "title": title,
            "sections": sections,
        }

    @staticmethod
    def _sections_without_results(idea: Dict, plan: Dict, analysis: Dict) -> Dict[str, str]:
        """Abstract, results, discussion and conclusion of a proposal whose
        experiment has not produced results. Only the idea's own text is used."""
        why = str(analysis.get("summary") or "The experiment has not produced results.")
        hypothesis = str(plan.get("hypothesis") or idea.get("hypothesis") or "")

        def paras(*parts: str) -> str:
            return "\n\n".join(p for p in parts if p)

        return {
            "abstract": paras(
                str(idea.get("motivation") or ""),
                f"Proposed method: {idea.get('method')}" if idea.get("method") else "",
                f"Hypothesis, not yet tested: {hypothesis}" if hypothesis else "", why,
            ),
            "results": f"{why} This section is left empty on purpose.",
            "discussion": paras(
                why,
                f"Expected outcome, not measured: {idea.get('expected_outcome')}"
                if idea.get("expected_outcome") else "",
                f"Main risks: {idea.get('risk_assessment')}" if idea.get("risk_assessment") else "",
            ),
            "conclusion": (
                "This paper proposes a method and an experiment to test it. " + why
                + " The next step is to run the experiment and report what it measures."
            ),
        }

    def _write_section(
        self, section_name: str, idea: Dict, plan: Dict,
        analysis: Dict, dag: Optional[Dict],
    ) -> str:
        """Write a single paper section."""
        context = self._build_section_context(section_name, idea, plan, analysis, dag)

        section_instructions = {
            "abstract": "Write a concise abstract (150-250 words) summarizing the problem, method, key results, and conclusions.",
            "introduction": "Write the introduction: motivate the problem, state contributions (3-4 bullet points), and outline the paper structure.",
            "related_work": "Write the related work section: discuss relevant prior work, identify gaps, and position this work's contribution.",
            "method": "Write the method section: describe the proposed approach in detail with mathematical notation where appropriate.",
            "experimental_setup": "Write the experimental setup: datasets, evaluation metrics, baselines, implementation details, hyperparameters.",
            "results": "Write the results section: present quantitative results, comparison tables, and key observations from figures.",
            "discussion": "Write the discussion: interpret results, explain why the method works, address limitations, and suggest future work.",
            "conclusion": "Write the conclusion: summarize main contributions and findings in 1-2 paragraphs.",
        }

        system = (
            "You are an expert scientific paper writer. Write the specified section "
            "of an academic paper. Use formal academic prose. Be precise and concise. "
            "Use LaTeX formatting for math ($equation$). Reference figures and tables "
            "where appropriate (Figure 1, Table 1, etc.).\n\n"
            "Output the section content directly (no section header)."
        )
        if analysis.get("execution_success"):
            system += (
                "\n\nReport only numbers listed under METRICS, KEY FINDINGS or SUMMARY. "
                "If a number is not listed, say it was not measured."
            )
        else:
            system += (
                "\n\nNO EXPERIMENT HAS PRODUCED RESULTS. Write this as a proposal, in the "
                "future tense. Do not state or imply any result, measurement or comparison, "
                "and do not refer to figures or tables."
            )

        user = (
            f"SECTION: {section_name.replace('_', ' ').title()}\n"
            f"INSTRUCTIONS: {section_instructions.get(section_name, 'Write this section.')}\n\n"
            f"{context}"
        )

        return self._call(system, user, max_tokens=1500, temperature=0.4)

    def _build_section_context(
        self, section: str, idea: Dict, plan: Dict,
        analysis: Dict, dag: Optional[Dict],
    ) -> str:
        """Build context string relevant to the section being written."""
        base = (
            f"TITLE: {idea.get('title', '')}\n"
            f"METHOD: {idea.get('method', '')}\n"
            f"HYPOTHESIS: {plan.get('hypothesis', idea.get('hypothesis', ''))}\n"
        )

        if section in ("abstract", "introduction", "conclusion"):
            findings = analysis.get("key_findings", [])
            findings_str = "\n".join(
                f"  - {f.get('finding', '')}" for f in findings[:5]
            ) if findings else "No specific findings available"
            base += (
                f"MOTIVATION: {idea.get('motivation', '')}\n"
                f"KEY FINDINGS:\n{findings_str}\n"
                f"SUMMARY: {analysis.get('summary', '')}\n"
            )

        if section == "related_work" and dag:
            papers = dag.get("papers", [])[:10]
            refs = "\n".join(
                f"  - {p.get('title', '')} ({p.get('year', '?')})"
                for p in papers
            )
            base += f"RELATED PAPERS:\n{refs}\n"

        if section in ("method", "experimental_setup"):
            steps = "\n".join(f"  {i+1}. {s}" for i, s in enumerate(plan.get("steps", [])))
            datasets = "\n".join(
                f"  - {d.get('name', '')}: {d.get('description', '')}"
                for d in plan.get("datasets", [])
            )
            base += f"STEPS:\n{steps}\nDATASETS:\n{datasets}\n"

        if section in ("results", "discussion"):
            metrics = analysis.get("raw_metrics", {})
            metrics_str = "\n".join(
                [f"  {k}: {v}" for k, v in metrics.items() if isinstance(v, (int, float))]
                + [f"  {k}.{kk}: {vv}" for k, v in metrics.items() if isinstance(v, dict)
                   for kk, vv in v.items() if isinstance(vv, (int, float))]
            )
            base += (
                f"METRICS:\n{metrics_str or '  none were reported by the experiment'}\n"
                f"SUPPORTS HYPOTHESIS: {analysis.get('supports_hypothesis', 'unknown')}\n"
                f"LIMITATIONS: {', '.join(analysis.get('limitations', []))}\n"
            )

        return base

    def _build_references(self, dag: Optional[Dict]) -> str:
        """Build BibTeX references from DAG papers."""
        if not dag:
            return ""
        refs = []
        for i, p in enumerate(dag.get("papers", [])[:15]):
            pid = p.get("id", f"ref{i}")[:20]
            title = p.get("title", "Untitled")
            year = p.get("year", 2024)
            refs.append(
                f"@article{{{pid},\n"
                f"  title={{{title}}},\n"
                f"  year={{{year}}},\n"
                f"}}"
            )
        return "\n\n".join(refs)

    def _compile_latex(self, title: str, sections: Dict[str, str], references: str) -> str:
        """Compile sections into a full LaTeX document."""
        section_tex = ""
        for name in self.SECTIONS:
            heading = name.replace("_", " ").title()
            if name == "abstract":
                section_tex += f"\\begin{{abstract}}\n{sections.get(name, '')}\n\\end{{abstract}}\n\n"
            else:
                section_tex += f"\\section{{{heading}}}\n{sections.get(name, '')}\n\n"

        return (
            "\\documentclass{article}\n"
            "\\usepackage[utf8]{inputenc}\n"
            "\\usepackage{amsmath,amssymb}\n"
            "\\usepackage{graphicx}\n"
            "\\usepackage{booktabs}\n"
            "\\usepackage{hyperref}\n"
            "\\usepackage[margin=1in]{geometry}\n\n"
            f"\\title{{{title}}}\n"
            "\\author{IdeaGraph Automated Scientist}\n"
            "\\date{\\today}\n\n"
            "\\begin{document}\n"
            "\\maketitle\n\n"
            f"{section_tex}"
            "\\bibliographystyle{plain}\n"
            "\\end{document}\n"
        )

    def _compile_markdown(self, title: str, sections: Dict[str, str]) -> str:
        """Compile sections into markdown."""
        md = f"# {title}\n\n*Generated by IdeaGraph Automated Scientist*\n\n"
        for name in self.SECTIONS:
            heading = name.replace("_", " ").title()
            md += f"## {heading}\n\n{sections.get(name, '')}\n\n"
        return md
