"""B5: compare an idea with each kept paper, one pair at a time, and the grade.

Question 1: same study, close study or different study?
Question 2 (after same or close): four part questions, one part at a time, each
answered SAME, DIFFERENT or NOT STATED. A part is different only on DIFFERENT.
Decision, in this order:
  1. broader study: only the third part is different -> the model copies the one
     sentence of the paper's title/abstract that reports a result for the idea's
     third part, or NONE. Taken only if code finds the sentence in the title or
     abstract and it names one of the two rarest words of the idea's third part.
     Else "does the paper's group or setting include the idea's?" YES -> Cannot tell.
  2. same study: question 1 says same and no part is different -> Taken.
  3. disagreement: question 1 says same and a part is different -> Cannot tell.
  4. close: question 1 says close -> a close study, shown beside the label.
Grade: from the change (words that left / came in), never from the judge:
the third part -> "small change", any other part -> "one part new".
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence

from novelty_check import text
from novelty_check.llm import Asker, choice, strip_quotes

PARTS = [("studied", "what is studied"), ("method", "the method"),
         ("third", "the place, group, material, data set or setting"), ("outcome", "the outcome that is measured")]

SYSTEM = "You compare a proposed research idea with a published paper. Answer with the label asked for, nothing else."


def _paper_block(paper: Dict[str, Any], with_abstract: bool) -> str:
    s = f"Paper title: {paper.get('title', '')}"
    if with_abstract:
        s += f"\nPaper abstract: {paper.get('abstract') or 'not found'}"
    return s


def _pair(idea: str, paper: Dict[str, Any], with_abstract: bool, paper_first: bool) -> str:
    a, b = f"Idea title: {idea}", _paper_block(paper, with_abstract)
    return (b + "\n\n" + a) if paper_first else (a + "\n\n" + b)


def q1(idea: str, paper: Dict[str, Any], ask: Asker, with_abstract: bool = True, paper_first: bool = False) -> str:
    ans = ask(SYSTEM, _pair(idea, paper, with_abstract, paper_first) +
              "\n\nCompared with the idea, is this paper the same study, a close study, or a different study?\n"
              "Answer exactly one of: SAME, CLOSE, DIFFERENT")
    return {"SAME": "same", "CLOSE": "close", "DIFFERENT": "different"}.get(choice(ans, ["SAME", "CLOSE", "DIFFERENT"]), "")


def q_part(idea: str, paper: Dict[str, Any], part: str, ask: Asker, with_abstract: bool = True,
           paper_first: bool = False) -> str:
    label = dict(PARTS)[part]
    ans = ask(SYSTEM, _pair(idea, paper, with_abstract, paper_first) +
              f"\n\nLook only at {label}. Is it the same in the idea and in the paper, different, "
              "or not stated in one of them?\nAnswer exactly one of: SAME, DIFFERENT, NOT STATED")
    return {"SAME": "same", "DIFFERENT": "different", "NOT STATED": "not stated"}.get(
        choice(ans, ["NOT STATED", "DIFFERENT", "SAME"]), "")


def idea_third_part(idea: str, ask: Asker) -> str:
    """The words of the idea title that name its place, group, material, data set or
    setting, copied by the model and kept only if they stand in the title."""
    ans = strip_quotes(ask(SYSTEM, f"Idea title: {idea}\n\nCopy, word for word, the words of this title that name its "
                                   "place, group, material, data set or setting. Write NONE if there are none."))
    if not ans or ans.upper().startswith("NONE"):
        return ""
    return ans if ans.lower() in idea.lower() else ""


def proof_sentence(idea: str, paper: Dict[str, Any], third: str, ask: Asker) -> str:
    ans = strip_quotes(ask(SYSTEM, _pair(idea, paper, True, False) +
                           f"\n\nCopy the one sentence of the paper's title or abstract that reports a result for "
                           f"\"{third}\". Copy it exactly. Write NONE if there is no such sentence."))
    return "" if not ans or ans.upper().startswith("NONE") else ans


@dataclass
class Verdict:
    outcome: str                      # taken | cannot tell | close | different | failed
    reason: str = ""
    q1: str = ""
    parts: Dict[str, str] = field(default_factory=dict)
    sentence: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return dict(self.__dict__)


def compare(idea: str, paper: Dict[str, Any], ask: Asker, *, df: Optional[Counter] = None,
            with_abstract: bool = True, both_orders: bool = False) -> Verdict:
    a = q1(idea, paper, ask, with_abstract)
    if both_orders:
        b = q1(idea, paper, ask, with_abstract, paper_first=True)
        if a != b:
            a = "close" if "" not in (a, b) else ""
    if not a:
        return Verdict("failed", "the judge gave no answer", a)
    if a == "different":
        return Verdict("different", "", a)
    parts = {p: q_part(idea, paper, p, ask, with_abstract) for p, _ in PARTS}
    diff = [p for p, v in parts.items() if v == "different"]
    if diff == ["third"]:
        third = idea_third_part(idea, ask)
        if third:
            rare = text.rarest(third, df or Counter(), 2)
            sent = proof_sentence(idea, paper, third, ask)
            if sent and text.quote_in(sent, paper.get("title", ""), paper.get("abstract", "")) and \
                    any(w in text.content(sent) for w in rare):
                return Verdict("taken", "broader study reports this group", a, parts, sent)
        inc = choice(ask(SYSTEM, _pair(idea, paper, True, False) +
                         "\n\nDoes the paper's group or setting include the idea's? Answer YES or NO."), ["YES", "NO"])
        if inc == "YES":
            return Verdict("cannot tell", "a broader study may cover this idea; its abstract does not report this "
                                          "group; full texts are not read", a, parts)
    if a == "same" and not diff:
        return Verdict("taken", "same study", a, parts)
    if a == "same":
        return Verdict("cannot tell", "two questions disagree about this paper", a, parts)
    return Verdict("close", "", a, parts)


GRADE_SYSTEM = "You name which part of a research study a change of words describes. Answer with one letter."


def grade(left: Sequence[str], came: Sequence[str], ask: Asker) -> "tuple[str, str]":
    """(part, grade). part: studied | method | third | outcome | ""."""
    ans = ask(GRADE_SYSTEM, f"Words that left the title: {', '.join(left) or 'none'}\n"
                            f"Words that came in: {', '.join(came) or 'none'}\n\n"
                            "Which part of the study do these words describe?\n"
                            "A what is studied\nB the method\nC the place, group, material, data set or setting\n"
                            "D the outcome that is measured\nAnswer with one letter: A, B, C or D.")
    m = re.search(r"\b([ABCD])\b", (ans or "").upper())
    part = {"A": "studied", "B": "method", "C": "third", "D": "outcome"}.get(m.group(1) if m else "", "")
    if not part:
        return "", ""
    return part, ("small change" if part == "third" else "one part new")


def ruler(same_pairs: List[Dict[str, Any]], change_pairs: List[Dict[str, Any]], other_pairs: List[Dict[str, Any]],
          ask: Asker, with_abstract: bool = True) -> Dict[str, Any]:
    """same_pairs/other_pairs: {"idea": title, "paper": work, "clear": bool (other only)};
    change_pairs: {"idea", "paper", "left", "came", "accepted": [parts]}."""
    def tally(pairs):
        c = Counter(compare(p["idea"], p["paper"], ask, with_abstract=with_abstract).outcome for p in pairs)
        return {"taken": c["taken"], "cannot tell": c["cannot tell"], "not the same": sum(c.values()) - c["taken"] - c["cannot tell"]}
    same = tally(same_pairs)
    other_clear = tally([p for p in other_pairs if p.get("clear", True)])
    named = sum(1 for p in change_pairs if grade(p["left"], p["came"], ask)[0] in p.get("accepted", []))
    return {"same": same, "n_same": len(same_pairs), "other_clear": other_clear,
            "n_other_clear": sum(1 for p in other_pairs if p.get("clear", True)),
            "change_part_named": named, "n_change": len(change_pairs),
            "line": f"the judge kept {same['taken']} of {len(same_pairs)} reworded papers"}
