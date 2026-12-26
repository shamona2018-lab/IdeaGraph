"""Protocol Studio: from a research question to a study protocol a supervisor can check.

"You design, it checks." The student decides the question, the outcome and the
smallest effect that matters. This module:

* suggests a framing (population, exposure, comparator, outcome) from the words
  of the question, for the student to correct;
* suggests one of five supported designs and says why;
* computes the sample size in code, with the formula and every input shown;
* checks references against OpenAlex (does the DOI resolve, does the title
  match, is the paper retracted) and finds the closest real papers;
* lists threats to validity, an analysis plan and an ethics checklist for the
  chosen design;
* scores the protocol against a supervisor checklist and says what is missing;
* exports Markdown and Word, in English or Arabic.

No AI model is needed for any of this. Nothing here invents a reference: every
paper shown came back from a search or a DOI lookup.
"""
from __future__ import annotations

import io
import math
import re
from statistics import NormalDist
from typing import Any, Dict, List, Optional, Tuple

_Z = NormalDist()

# ── designs ──────────────────────────────────────────────────────────────────

DESIGNS: Dict[str, Dict[str, Dict[str, str]]] = {
    "cross_sectional": {
        "name": {"en": "Cross-sectional survey", "ar": "دراسة مقطعية (مسح)"},
        "when": {"en": "You want to know how common something is, or which factors go with it, at one point in time.",
                 "ar": "تريد معرفة مدى انتشار أمر ما، أو العوامل المرتبطة به، في وقت واحد."},
    },
    "cohort": {
        "name": {"en": "Cohort study", "ar": "دراسة أترابية (متابعة)"},
        "when": {"en": "You compare how often an outcome happens in people who were exposed and people who were not, over time.",
                 "ar": "تقارن حدوث نتيجة ما بين من تعرّضوا لعامل ومن لم يتعرّضوا له، مع المتابعة عبر الزمن."},
    },
    "rct": {
        "name": {"en": "Randomised controlled trial (two arms)", "ar": "تجربة عشوائية مضبوطة (مجموعتان)"},
        "when": {"en": "You give an intervention to one group and not to another, chosen at random, and compare the outcome.",
                 "ar": "تطبّق تدخلاً على مجموعة دون أخرى، مع توزيع عشوائي، ثم تقارن النتيجة."},
    },
    "cluster_rct": {
        "name": {"en": "Cluster randomised trial", "ar": "تجربة عشوائية عنقودية"},
        "when": {"en": "The intervention is given to whole groups (schools, clinics, villages), so you randomise groups, not people.",
                 "ar": "يُطبَّق التدخل على مجموعات كاملة (مدارس، عيادات، قرى)، فتوزَّع المجموعات عشوائياً لا الأفراد."},
    },
    "pre_post": {
        "name": {"en": "Before-and-after study (same people)", "ar": "دراسة قبل وبعد (الأشخاص أنفسهم)"},
        "when": {"en": "You measure the same people before and after an intervention, with no separate control group.",
                 "ar": "تقيس الأشخاص أنفسهم قبل التدخل وبعده، دون مجموعة ضابطة منفصلة."},
    },
}

OUTCOME_TYPES = ("binary", "continuous")

_RCT_WORDS = ("effect of", "effectiveness", "efficacy", "intervention", "programme", "program", "training",
              "randomi", "trial", "improve", "reduce", "does ", "can a", "fعالية", "فعالية", "أثر", "تأثير",
              "برنامج", "تدخل", "تدريب")
_CLUSTER_WORDS = ("school", "schools", "clinic", "clinics", "village", "villages", "classroom", "hospital wards",
                  "camps", "communities", "district", "مدارس", "مدرسة", "عيادات", "قرى", "مخيمات", "صفوف")
_COHORT_WORDS = ("risk of", "risk factor", "exposure", "exposed", "incidence", "develop", "predict", "follow-up",
                 "longitudinal", "over time", "خطر", "التعرض", "حدوث", "متابعة", "تنبؤ")
_SURVEY_WORDS = ("prevalence", "how common", "proportion", "knowledge", "attitude", "practice", "awareness",
                 "factors associated", "associated with", "perception", "انتشار", "معرفة", "اتجاهات", "ممارسات",
                 "وعي", "العوامل المرتبطة", "نسبة")
_PREPOST_WORDS = ("before and after", "pre-post", "pre and post", "pretest", "قبل وبعد", "قبلي وبعدي")
_CONT_WORDS = ("score", "level", "mean", "pressure", "weight", "bmi", "hba1c", "time", "length", "scale",
               "concentration", "درجة", "مستوى", "متوسط", "ضغط", "وزن", "مقياس")


def _has(text: str, words: Tuple[str, ...]) -> int:
    t = f" {text.lower()} "
    return sum(1 for w in words if w in t)


def suggest_design(question: str) -> Dict[str, str]:
    """{"design", "why"} from the words of the question. A suggestion only."""
    q = question or ""
    if _has(q, _PREPOST_WORDS):
        return {"design": "pre_post", "why": "the question talks about before and after"}
    rct, clus, coh, sur = _has(q, _RCT_WORDS), _has(q, _CLUSTER_WORDS), _has(q, _COHORT_WORDS), _has(q, _SURVEY_WORDS)
    if rct and clus:
        return {"design": "cluster_rct", "why": "an intervention delivered through whole groups (schools, clinics, villages)"}
    if rct and rct >= max(coh, sur):
        return {"design": "rct", "why": "the question asks whether an intervention works"}
    if coh and coh >= sur:
        return {"design": "cohort", "why": "the question is about risk or exposure over time"}
    return {"design": "cross_sectional", "why": "the question asks how common something is, or what goes with it"}


def suggest_outcome_type(question: str, outcome: str = "") -> str:
    return "continuous" if _has(f"{outcome} {question}", _CONT_WORDS) else "binary"


_POP_RE = re.compile(r"\b(?:among|in|for)\s+((?:[a-z0-9'\-]+\s){0,6}?(?:[a-z0-9'\-]+))(?=\s+(?:in|at|who|with|from|living|attending|during)\b|[?.,;]|$)", re.I)
_EFFECT_RE = re.compile(r"\b(?:effect|impact|influence|role)\s+of\s+(.+?)\s+on\s+(.+?)(?=\s+(?:among|in|for)\b|[?.,;]|$)", re.I)
_ASSOC_RE = re.compile(r"\b(?:association|relationship|link)\s+between\s+(.+?)\s+and\s+(.+?)(?=\s+(?:among|in|for)\b|[?.,;]|$)", re.I)
_PREV_RE = re.compile(r"\b(?:prevalence|proportion|level)\s+of\s+(.+?)(?=\s+(?:among|in|for)\b|[?.,;]|$)", re.I)


def frame_question(question: str) -> Dict[str, str]:
    """Population / exposure / comparator / outcome guessed from an English
    question. Empty strings where nothing is found: the student fills them."""
    q = " ".join(str(question or "").split())
    out = {"population": "", "exposure": "", "comparator": "", "outcome": "", "setting": ""}
    assoc = _EFFECT_RE.search(q) is None and _ASSOC_RE.search(q) is not None
    m = _EFFECT_RE.search(q) or _ASSOC_RE.search(q)
    if m:
        out["exposure"], out["outcome"] = m.group(1).strip(), m.group(2).strip()
    else:
        m = _PREV_RE.search(q)
        if m:
            out["outcome"] = m.group(1).strip()
    m = re.search(r"\bamong\s+(.+?)(?:[?.;]|$)", q, re.I) or _POP_RE.search(q)
    if m:
        pop = m.group(1).strip()
        parts = re.split(r"\s+(?:in|at|from|attending|living in)\s+", pop, maxsplit=1)
        out["population"] = parts[0].strip()
        if len(parts) > 1:
            out["setting"] = parts[1].strip().rstrip("?.")
    if out["exposure"] and len(out["exposure"]) < 80:
        bare = re.sub(r"^(?:a|an|the)\s+", "", out["exposure"], flags=re.I)
        out["comparator"] = f"low or no {bare}" if assoc else f"usual practice (no {bare})"
    return out


# ── sample size (every function returns its inputs and formula) ──────────────

def _z(p: float) -> float:
    return _Z.inv_cdf(p)


def _check_prob(name: str, p: float, open_ends: bool = True) -> None:
    if not (0 < p < 1) if open_ends else not (0 <= p <= 1):
        raise ValueError(f"{name} must be between 0 and 1 (got {p})")


def n_one_proportion(p: float, margin: float, confidence: float = 0.95,
                     population: Optional[int] = None) -> Dict[str, Any]:
    """Cochran (1977): n0 = z² p(1−p) / d², with the finite population
    correction n = n0 / (1 + (n0 − 1)/N) when N is given."""
    _check_prob("expected proportion", p)
    _check_prob("margin of error", margin)
    _check_prob("confidence", confidence)
    z = _z(1 - (1 - confidence) / 2)
    n0 = z * z * p * (1 - p) / (margin * margin)
    n = n0
    steps = [f"z = {z:.3f}", f"n0 = {z:.3f}² × {p} × {1 - p:.3f} / {margin}² = {n0:.1f}"]
    if population:
        n = n0 / (1 + (n0 - 1) / int(population))
        steps.append(f"finite population N = {int(population)}: n = n0 / (1 + (n0 − 1)/N) = {n:.1f}")
    return {"n_total": math.ceil(n - 1e-9), "per_group": None, "groups": 1,
            "formula": "n = z² p(1−p) / d²" + (" with finite population correction" if population else ""),
            "source": "Cochran WG. Sampling Techniques, 3rd ed. Wiley, 1977",
            "inputs": {"expected proportion p": p, "margin of error d": margin, "confidence": confidence,
                       **({"population size N": int(population)} if population else {})},
            "steps": steps}


def n_two_proportions(p1: float, p2: float, alpha: float = 0.05, power: float = 0.8,
                      ratio: float = 1.0) -> Dict[str, Any]:
    """Two independent proportions, two-sided (Fleiss, Levin & Paik 2003,
    without continuity correction). ratio = n2/n1."""
    _check_prob("p1", p1)
    _check_prob("p2", p2)
    if abs(p1 - p2) < 1e-9:
        raise ValueError("the two proportions must differ: that difference is the smallest effect that matters")
    _check_prob("alpha", alpha)
    _check_prob("power", power)
    k = float(ratio) if ratio and ratio > 0 else 1.0
    za, zb = _z(1 - alpha / 2), _z(power)
    pbar = (p1 + k * p2) / (1 + k)
    num = (za * math.sqrt(pbar * (1 - pbar) * (1 + 1 / k)) + zb * math.sqrt(p1 * (1 - p1) + p2 * (1 - p2) / k)) ** 2
    n1 = num / (p1 - p2) ** 2
    n1c, n2c = math.ceil(n1 - 1e-9), math.ceil(k * n1 - 1e-9)
    return {"n_total": n1c + n2c, "per_group": n1c if k == 1 else None, "groups": 2, "n_by_group": [n1c, n2c],
            "formula": "n1 = [z₁₋α/₂ √(p̄(1−p̄)(1+1/k)) + z₁₋β √(p1(1−p1) + p2(1−p2)/k)]² / (p1 − p2)²",
            "source": "Fleiss JL, Levin B, Paik MC. Statistical Methods for Rates and Proportions, 3rd ed. Wiley, 2003",
            "inputs": {"p1 (comparison group)": p1, "p2 (study group)": p2, "alpha (two-sided)": alpha,
                       "power": power, "ratio n2/n1": k},
            "steps": [f"z₁₋α/₂ = {za:.3f}, z₁₋β = {zb:.3f}, p̄ = {pbar:.3f}", f"n1 = {n1:.1f} → {n1c}"]}


def n_two_means(delta: float, sd: float, alpha: float = 0.05, power: float = 0.8,
                ratio: float = 1.0) -> Dict[str, Any]:
    """Two independent means, two-sided, normal approximation plus the
    Guenther (1981) correction z²/4 so results match a t-test (G*Power)."""
    if sd <= 0:
        raise ValueError("standard deviation must be above 0")
    if delta == 0:
        raise ValueError("the smallest difference that matters cannot be 0")
    _check_prob("alpha", alpha)
    _check_prob("power", power)
    k = float(ratio) if ratio and ratio > 0 else 1.0
    za, zb = _z(1 - alpha / 2), _z(power)
    d = abs(delta) / sd
    n1 = (1 + 1 / k) * (za + zb) ** 2 / d ** 2 + za ** 2 / 4
    n1c, n2c = math.ceil(n1 - 1e-9), math.ceil(k * n1 - 1e-9)
    return {"n_total": n1c + n2c, "per_group": n1c if k == 1 else None, "groups": 2, "n_by_group": [n1c, n2c],
            "formula": "n1 = (1 + 1/k)(z₁₋α/₂ + z₁₋β)² / (Δ/σ)² + z₁₋α/₂²/4",
            "source": "Chow SC, Shao J, Wang H. Sample Size Calculations in Clinical Research, 2nd ed. 2008; "
                      "Guenther WC. Am Stat 1981;35:243",
            "inputs": {"smallest difference Δ": delta, "standard deviation σ": sd, "alpha (two-sided)": alpha,
                       "power": power, "ratio n2/n1": k},
            "steps": [f"effect size Δ/σ = {d:.3f}", f"n1 = {n1:.1f} → {n1c}"]}


def n_paired_means(delta: float, sd_diff: float, alpha: float = 0.05, power: float = 0.8) -> Dict[str, Any]:
    """Same people measured twice (paired t-test), with the Guenther correction."""
    if sd_diff <= 0:
        raise ValueError("standard deviation of the change must be above 0")
    if delta == 0:
        raise ValueError("the smallest change that matters cannot be 0")
    za, zb = _z(1 - alpha / 2), _z(power)
    d = abs(delta) / sd_diff
    n = (za + zb) ** 2 / d ** 2 + za ** 2 / 2
    nc = math.ceil(n - 1e-9)
    return {"n_total": nc, "per_group": None, "groups": 1,
            "formula": "n = (z₁₋α/₂ + z₁₋β)² / (Δ/σ_d)² + z₁₋α/₂²/2",
            "source": "Chow SC, Shao J, Wang H. Sample Size Calculations in Clinical Research, 2nd ed. 2008",
            "inputs": {"smallest change Δ": delta, "SD of the change σ_d": sd_diff, "alpha (two-sided)": alpha,
                       "power": power},
            "steps": [f"effect size Δ/σ_d = {d:.3f}", f"n = {n:.1f} → {nc}"]}


def n_paired_proportions(p_before: float, p_after: float, alpha: float = 0.05, power: float = 0.8,
                         discordant: Optional[float] = None) -> Dict[str, Any]:
    """McNemar test (Connor 1987). Without a known discordant share, the
    conservative value p10 + p01 = p_b(1−p_a) + p_a(1−p_b) is used."""
    _check_prob("proportion before", p_before)
    _check_prob("proportion after", p_after)
    diff = abs(p_after - p_before)
    if diff < 1e-9:
        raise ValueError("before and after proportions must differ")
    psi = discordant if discordant else p_before * (1 - p_after) + p_after * (1 - p_before)
    if psi <= diff:
        psi = min(0.999, diff + 0.01)
    za, zb = _z(1 - alpha / 2), _z(power)
    n = (za * math.sqrt(psi) + zb * math.sqrt(psi - diff ** 2)) ** 2 / diff ** 2
    nc = math.ceil(n - 1e-9)
    return {"n_total": nc, "per_group": None, "groups": 1,
            "formula": "n = [z₁₋α/₂ √ψ + z₁₋β √(ψ − δ²)]² / δ², ψ = share of discordant pairs",
            "source": "Connor RJ. Biometrics 1987;43:207-211",
            "inputs": {"proportion before": p_before, "proportion after": p_after, "discordant share ψ": round(psi, 4),
                       "alpha (two-sided)": alpha, "power": power},
            "steps": [f"δ = {diff:.3f}, ψ = {psi:.3f}", f"n = {n:.1f} → {nc}"]}


def apply_cluster(result: Dict[str, Any], cluster_size: int, icc: float) -> Dict[str, Any]:
    """Multiply by the design effect 1 + (m − 1) ICC (Donner & Klar 2000)."""
    m = int(cluster_size)
    if m < 1:
        raise ValueError("cluster size must be at least 1")
    if not (0 <= icc < 1):
        raise ValueError("ICC must be between 0 and 1")
    deff = 1 + (m - 1) * icc
    out = dict(result)
    groups = result.get("n_by_group") or [result["n_total"]]
    new = [math.ceil(g * deff - 1e-9) for g in groups]
    clusters = [math.ceil(g / m) for g in new]
    new = [c * m for c in clusters]
    out.update({"n_total": sum(new), "n_by_group": new, "per_group": new[0] if len(set(new)) == 1 and len(new) > 1 else None,
                "clusters_by_group": clusters, "design_effect": round(deff, 3),
                "inputs": {**result["inputs"], "people per cluster m": m, "ICC": icc},
                "steps": list(result["steps"]) + [f"design effect = 1 + ({m} − 1) × {icc} = {deff:.3f}",
                                                  f"clusters per group = {clusters}"],
                "source": result["source"] + "; Donner A, Klar N. Design and Analysis of Cluster Randomization "
                                             "Trials in Health Research. Arnold, 2000"})
    return out


def apply_attrition(result: Dict[str, Any], rate: float) -> Dict[str, Any]:
    """Recruit n / (1 − rate) so that n remain after drop-out or non-response."""
    if not (0 <= rate < 0.9):
        raise ValueError("drop-out rate must be between 0 and 0.9")
    out = dict(result)
    if rate <= 0:
        out["n_recruit"] = result["n_total"]
        return out
    groups = result.get("n_by_group") or [result["n_total"]]
    rec = [math.ceil(g / (1 - rate) - 1e-9) for g in groups]
    out["n_recruit"] = sum(rec)
    out["n_recruit_by_group"] = rec
    out["inputs"] = {**result["inputs"], "expected drop-out / non-response": rate}
    out["steps"] = list(result["steps"]) + [f"recruit n / (1 − {rate}) = {sum(rec)}"]
    return out


def sample_size(design: str, outcome_type: str, p: Dict[str, Any]) -> Dict[str, Any]:
    """Dispatch to the right formula for a design and outcome type.

    `p` keys: alpha, power, confidence, margin, population, p1, p2, delta, sd,
    cluster_size, icc, attrition."""
    alpha = float(p.get("alpha", 0.05))
    power = float(p.get("power", 0.8))
    if design == "cross_sectional":
        if outcome_type == "continuous":
            # mean estimated to within ±d: n = z² σ² / d²
            sd, margin = float(p.get("sd", 1)), float(p.get("margin", 0.1))
            if sd <= 0 or margin <= 0:
                raise ValueError("SD and margin must be above 0")
            z = _z(1 - (1 - float(p.get("confidence", 0.95))) / 2)
            n = z * z * sd * sd / (margin * margin)
            res = {"n_total": math.ceil(n - 1e-9), "per_group": None, "groups": 1,
                   "formula": "n = z² σ² / d²", "source": "Cochran WG. Sampling Techniques, 3rd ed. Wiley, 1977",
                   "inputs": {"standard deviation σ": sd, "margin of error d": margin,
                              "confidence": float(p.get("confidence", 0.95))},
                   "steps": [f"z = {z:.3f}", f"n = {n:.1f}"]}
        else:
            res = n_one_proportion(float(p.get("p1", 0.5)), float(p.get("margin", 0.05)),
                                   float(p.get("confidence", 0.95)), p.get("population") or None)
        if p.get("cluster_size") and int(p["cluster_size"]) > 1:
            res = apply_cluster(res, int(p["cluster_size"]), float(p.get("icc", 0.05)))
    elif design == "pre_post":
        if outcome_type == "continuous":
            res = n_paired_means(float(p.get("delta", 0.5)), float(p.get("sd", 1)), alpha, power)
        else:
            res = n_paired_proportions(float(p.get("p1", 0.3)), float(p.get("p2", 0.5)), alpha, power)
    else:
        if outcome_type == "continuous":
            res = n_two_means(float(p.get("delta", 0.5)), float(p.get("sd", 1)), alpha, power)
        else:
            res = n_two_proportions(float(p.get("p1", 0.3)), float(p.get("p2", 0.2)), alpha, power)
        if design == "cluster_rct":
            res = apply_cluster(res, int(p.get("cluster_size", 20)), float(p.get("icc", 0.05)))
    return apply_attrition(res, float(p.get("attrition", 0) or 0))


# ── design-specific content ──────────────────────────────────────────────────

def analysis_plan(design: str, outcome_type: str) -> List[str]:
    bin_ = outcome_type == "binary"
    plans = {
        "cross_sectional": [
            "Describe the sample (counts and percentages; means and SDs or medians and IQRs).",
            ("Report the proportion with its 95% confidence interval." if bin_
             else "Report the mean with its 95% confidence interval."),
            ("Factors associated with the outcome: chi-square tests, then multivariable logistic regression "
             "(adjusted odds ratios with 95% CI)." if bin_ else
             "Factors associated with the outcome: t-tests or ANOVA, then multiple linear regression."),
            "If sampling was by clusters, use survey weights or robust standard errors for clustering.",
        ],
        "cohort": [
            "Compare baseline characteristics of exposed and unexposed groups.",
            ("Risk ratio with 95% CI; adjusted with Poisson regression with robust errors or logistic regression. "
             "If follow-up time differs, Kaplan-Meier curves and Cox regression (hazard ratios)." if bin_ else
             "Compare outcome means; adjust with linear regression or mixed models for repeated measures."),
            "Adjust for the confounders listed below, chosen before seeing the data.",
            "Report loss to follow-up by group and do a sensitivity analysis for it.",
        ],
        "rct": [
            "Primary analysis by intention to treat (everyone analysed in the arm they were randomised to).",
            ("Risk difference and risk ratio with 95% CI; logistic regression adjusted for stratification factors."
             if bin_ else "Difference in means with 95% CI; ANCOVA adjusted for the baseline value of the outcome."),
            "Per-protocol analysis as a secondary check.",
            "Missing outcomes: multiple imputation as a sensitivity analysis.",
        ],
        "cluster_rct": [
            "Analyse at the individual level with the clustering taken into account.",
            ("Mixed-effects logistic regression (random intercept for cluster) or GEE." if bin_
             else "Linear mixed model with a random intercept for cluster, adjusted for baseline."),
            "Report the observed ICC so later studies can use it.",
            "Intention to treat at the cluster level; sensitivity analysis for missing data.",
        ],
        "pre_post": [
            ("McNemar test for the change in proportion, with the paired difference and 95% CI." if bin_
             else "Paired t-test (or Wilcoxon signed-rank if the changes are not normal), mean change with 95% CI."),
            "State clearly that without a control group, change cannot be attributed to the intervention alone.",
            "Where possible, compare with an outside trend (routine data, an earlier cohort).",
        ],
    }
    return plans.get(design, plans["cross_sectional"])


def threats(design: str) -> List[str]:
    common = ["Measurement: is the outcome tool validated in this population and language? Cite the validation study.",
              "Missing data: how much is expected, and how will it be handled?"]
    by = {
        "cross_sectional": ["Selection bias: who is reachable for the survey, and who is missed (non-response)?",
                            "Reverse causation: exposure and outcome are measured at the same time.",
                            "Social-desirability bias in self-reported answers."],
        "cohort": ["Confounding: exposed and unexposed people differ in other ways. List the main confounders.",
                   "Loss to follow-up that differs between groups.",
                   "Exposure misclassification."],
        "rct": ["Allocation concealment: who generates and holds the random sequence?",
                "Blinding: who knows the allocation (participants, staff, outcome assessors)?",
                "Contamination: control participants getting part of the intervention."],
        "cluster_rct": ["Recruitment bias: people recruited after clusters are randomised may differ by arm.",
                        "Too few clusters: with fewer than about 4-6 per arm, randomisation may not balance them.",
                        "Contamination between nearby clusters."],
        "pre_post": ["No control group: time trends, seasonality and other events can explain the change.",
                     "Regression to the mean if people were chosen for extreme baseline values.",
                     "Testing effect: answering the same questionnaire twice can change answers."],
    }
    return by.get(design, []) + common


ETHICS_AR = {
    "base": ["موافقة لجنة الأخلاقيات في المؤسسة قبل جمع أي بيانات.",
             "موافقة مستنيرة (مكتوبة، أو شفهية حيث تقل القراءة والكتابة) مع حق الانسحاب.",
             "حماية البيانات: ما البيانات الشخصية المجموعة، وأين تُحفظ، ومن يطّلع عليها، ومتى تُحذف.",
             "حماية إضافية إن كان المشاركون أطفالاً أو لاجئين أو مرضى أو فئات هشة أخرى."],
    "trial": "تسجيل التجربة قبل ضم أول مشارك (ClinicalTrials.gov أو ISRCTN أو سجل أولي لمنظمة الصحة العالمية).",
    "cluster": "إذن المسؤول عن العنقود (مدير المدرسة، مدير العيادة) إضافة إلى موافقة الأفراد.",
}

READY_AR = {
    "question": ("سؤال بحث واضح", "اكتب السؤال جملة كاملة: مَن، وماذا، مقارنةً بماذا، وكيف يُقاس."),
    "population": ("المجتمع محدد", "حدّد بدقة مَن يُدرس (العمر، المكان، الحالة)."),
    "outcome": ("النتيجة الأساسية مسمّاة", "سمِّ نتيجة أساسية واحدة."),
    "measure": ("أداة قياس النتيجة مسمّاة", "سمِّ الاستبيان أو المقياس أو الاختبار واذكر دراسة صدقه."),
    "comparator": ("مجموعة المقارنة محددة", "اذكر ما تُقارن به مجموعة الدراسة."),
    "effect": ("أصغر أثر مهم مُبرَّر", "اذكر مصدر القيم المتوقعة: دراسة مذكورة، أو بيانات تجريبية، أو حكم سريري."),
    "n": ("حجم العينة محسوب", "املأ المدخلات ليُحسب حجم العينة."),
    "attrition": ("أُخذ الانسحاب / عدم الاستجابة بالحسبان", "أضف نسبة انسحاب أو عدم استجابة متوقعة."),
    "sampling": ("طريقة الاختيار مذكورة", "اذكر كيف يُختار المشاركون (عشوائي، متتالٍ، عنقودي، ملائم) ومن أي قائمة."),
    "confounders": ("المتغيرات المربكة الرئيسية مذكورة", "اذكر ثلاثة متغيرات على الأقل قد تشوّه المقارنة."),
    "refs": ("3 مراجع على الأقل، كلها مُتحقق منها", "أضف المراجع برقم DOI واحذف ما لم يُعثر عليه أو المسحوب أو غير المطابق."),
    "ethics": ("خطة الأخلاقيات مؤكدة", "ضع علامة على بنود الأخلاقيات التي خططت لها."),
}


def ethics_items(design: str, lang: str = "en") -> List[str]:
    if lang == "ar":
        items = list(ETHICS_AR["base"])
        if design in ("rct", "cluster_rct"):
            items.append(ETHICS_AR["trial"])
        if design == "cluster_rct":
            items.append(ETHICS_AR["cluster"])
        return items
    return _ethics_en(design)


def _ethics_en(design: str) -> List[str]:
    items = ["Approval from the institutional ethics committee before any data collection.",
             "Informed consent (written, or verbal where literacy is low), with the right to withdraw.",
             "Data protection: what personal data is collected, where it is stored, who can see it, when it is deleted.",
             "Extra protections if participants are children, refugees, patients or other vulnerable groups."]
    if design in ("rct", "cluster_rct"):
        items.append("Trial registration before the first participant is enrolled (ClinicalTrials.gov, ISRCTN or a "
                     "WHO primary registry).")
    if design == "cluster_rct":
        items.append("Cluster gatekeeper permission (school head, clinic director) and individual consent.")
    return items


def timeline(design: str) -> List[Tuple[str, int]]:
    """(step, months) for a master's-sized study."""
    follow = {"cohort": 6, "rct": 4, "cluster_rct": 5, "pre_post": 3}.get(design, 0)
    rows = [("Ethics approval and permissions", 2), ("Tool translation, pilot test, final tool", 1),
            ("Recruitment and data collection", 3)]
    if follow:
        rows.append(("Follow-up / intervention period", follow))
    rows += [("Data cleaning and analysis", 2), ("Writing the thesis and defence", 2)]
    return rows


# ── references: verified, never invented ─────────────────────────────────────

_DOI_RE = re.compile(r"\b(10\.\d{4,9}/[^\s\"<>|,;]+)", re.I)


def find_dois(text: str) -> List[str]:
    out: List[str] = []
    for m in _DOI_RE.finditer(text or ""):
        d = m.group(1).rstrip(".)]}").lower()
        if d not in out:
            out.append(d)
    return out[:30]


def _norm_words(s: str) -> set:
    return {w for w in re.findall(r"[a-z0-9\u0600-\u06ff]+", (s or "").lower()) if len(w) > 2}


def title_match(a: str, b: str) -> float:
    wa, wb = _norm_words(a), _norm_words(b)
    if not wa or not wb:
        return 0.0
    return len(wa & wb) / max(1, min(len(wa), len(wb)))


def _fetch_dois(dois: List[str]) -> Optional[List[Dict[str, Any]]]:
    """Raw OpenAlex records for DOIs, or None if the site did not answer."""
    from tools import openalex
    params: Dict[str, Any] = {"filter": "doi:" + "|".join(dois[:50]), "per-page": 50,
                              "select": "id,doi,display_name,publication_year,is_retracted,authorships,"
                                        "primary_location,cited_by_count,type"}
    if openalex._mailto():
        params["mailto"] = openalex._mailto()
    data = openalex._http_get(params)
    if data is None:
        return None
    return list(data.get("results") or [])


def verify_references(dois: List[str], claimed_titles: Optional[Dict[str, str]] = None,
                      fetch: Any = None) -> List[Dict[str, Any]]:
    """One row per DOI: status "verified", "title_mismatch", "retracted",
    "not_found" or "unchecked" (the site did not answer). A reference is
    only "verified" when OpenAlex returned the record."""
    clean = [d.lower().split("doi.org/")[-1].strip() for d in dois if d]
    clean = [d for i, d in enumerate(clean) if d.startswith("10.") and d not in clean[:i]]
    if not clean:
        return []
    raw = (fetch or _fetch_dois)(clean)
    rows: List[Dict[str, Any]] = []
    if raw is None:
        return [{"doi": d, "status": "unchecked", "title": (claimed_titles or {}).get(d, "")} for d in clean]
    by: Dict[str, Dict[str, Any]] = {}
    for item in raw:
        d = str(item.get("doi") or "").lower().split("doi.org/")[-1]
        if d:
            by[d] = item
    for d in clean:
        item = by.get(d)
        if not item:
            rows.append({"doi": d, "status": "not_found", "title": (claimed_titles or {}).get(d, "")})
            continue
        authors = [((a or {}).get("author") or {}).get("display_name") or "" for a in item.get("authorships") or []]
        venue = (((item.get("primary_location") or {}).get("source") or {}) or {}).get("display_name") or ""
        row = {"doi": d, "title": str(item.get("display_name") or ""), "year": item.get("publication_year"),
               "authors": [a for a in authors if a][:6], "venue": venue, "url": f"https://doi.org/{d}",
               "cited_by_count": item.get("cited_by_count") or 0, "status": "verified"}
        claimed = (claimed_titles or {}).get(d)
        if item.get("is_retracted"):
            row["status"] = "retracted"
        elif claimed and title_match(claimed, row["title"]) < 0.5:
            row["status"] = "title_mismatch"
            row["claimed_title"] = claimed
        rows.append(row)
    return rows


def closest_papers(question: str, limit: int = 6, search: Any = None) -> List[Dict[str, Any]]:
    """Real papers closest to the question (OpenAlex search). Each comes back
    from the site, so each is a real record; retracted ones are dropped."""
    if not (question or "").strip():
        return []
    if search is None:
        from tools import openalex
        search = openalex.search_works
    try:
        found = search(question, limit=max(limit * 2, 10)) or []
    except Exception:  # noqa: BLE001
        return []
    out = []
    for p in found:
        if not p.get("title") or p.get("is_retracted"):
            continue
        out.append({"doi": (p.get("doi") or "").lower(), "title": p["title"], "year": p.get("year"),
                    "authors": list(p.get("authors") or [])[:6], "venue": p.get("venue") or "",
                    "url": p.get("url") or "", "cited_by_count": p.get("cited_by_count") or 0,
                    "status": "verified" if p.get("doi") else "found", "abstract": p.get("abstract") or ""})
        if len(out) >= limit:
            break
    return out


_STOP = {"what", "which", "the", "effect", "impact", "of", "on", "among", "in", "for", "a", "an", "is", "are",
         "and", "does", "do", "how", "with", "to", "at", "programme", "program", "usual", "practice", "no",
         "between", "association", "relationship", "prevalence", "level", "levels", "low"}


def search_queries(question: str, frame: Optional[Dict[str, str]] = None) -> List[str]:
    """Short keyword queries for a paper search, most specific first. A full
    question sentence finds few papers; its key terms find many more."""
    f = frame or {}

    def words(*parts: str) -> str:
        out: List[str] = []
        for part in parts:
            for w in re.findall(r"[\w'-]+", part or ""):
                if w.lower() not in _STOP and w.lower() not in [o.lower() for o in out]:
                    out.append(w)
        return " ".join(out[:8])
    qs = [words(f.get("exposure", ""), f.get("outcome", ""), f.get("population", "")),
          words(f.get("exposure", ""), f.get("outcome", "")),
          words(f.get("outcome", ""), f.get("population", ""), f.get("setting", "")),
          words(question)]
    seen: List[str] = []
    for q in qs:
        if q and len(q.split()) >= 2 and q not in seen:
            seen.append(q)
    return seen or ([question] if question else [])


def closest_for(question: str, frame: Optional[Dict[str, str]] = None, limit: int = 6,
                search: Any = None, fetch: Any = None) -> List[Dict[str, Any]]:
    """Closest real papers over the keyword queries, then one DOI lookup that
    drops retracted papers and marks the rest verified."""
    out: List[Dict[str, Any]] = []
    for q in search_queries(question, frame):
        for p in closest_papers(q, limit=limit, search=search):
            if not any((p.get("doi") and p["doi"] == o.get("doi")) or p["title"] == o["title"] for o in out):
                out.append(p)
        if len(out) >= limit:
            break
    out = out[:limit]
    dois = [p["doi"] for p in out if p.get("doi")]
    if dois:
        try:
            checked = {r["doi"]: r for r in verify_references(dois, fetch=fetch)}
        except Exception:  # noqa: BLE001
            checked = {}
        keep = []
        for p in out:
            r = checked.get(p.get("doi", ""))
            if r and r["status"] == "retracted":
                continue
            if r and r["status"] == "verified":
                p["status"] = "verified"
            elif r and r["status"] == "unchecked":
                p["status"] = "found"
            keep.append(p)
        out = keep
    return out


def cite(r: Dict[str, Any]) -> str:
    """A plain APA-like line built only from the record's own fields."""
    au = list(r.get("authors") or [])
    who = ", ".join(au[:3]) + (" et al." if len(au) > 3 else "") if au else "Unknown author"
    year = r.get("year") or "n.d."
    venue = f" {r['venue']}." if r.get("venue") else ""
    link = f" https://doi.org/{r['doi']}" if r.get("doi") else (f" {r['url']}" if r.get("url") else "")
    return f"{who} ({year}). {r.get('title', '').rstrip('.')}.{venue}{link}"


# ── the supervisor checklist ─────────────────────────────────────────────────

def readiness(proto: Dict[str, Any], lang: str = "en") -> Dict[str, Any]:
    """Score the protocol on twelve items a supervisor checks. Returns
    {"score", "total", "items": [{"key", "ok", "label", "fix"}]}."""
    f = proto.get("frame") or {}
    ss = proto.get("sample_size") or {}
    refs = proto.get("references") or []
    ver = [r for r in refs if r.get("status") == "verified"]
    bad = [r for r in refs if r.get("status") in ("not_found", "retracted", "title_mismatch")]
    design = proto.get("design", "")
    items = [
        ("question", bool(len((proto.get("question") or "").split()) >= 6), "A clear research question",
         "Write the question as one full sentence: who, what, compared with what, measured how."),
        ("population", bool(f.get("population")), "Population defined", "Say exactly who is studied (age, place, condition)."),
        ("outcome", bool(f.get("outcome")), "Primary outcome named", "Name one primary outcome."),
        ("measure", bool((proto.get("outcome_tool") or "").strip()), "Outcome measurement tool named",
         "Name the questionnaire, scale or test, and cite its validation study."),
        ("comparator", design in ("cross_sectional", "pre_post") or bool(f.get("comparator")),
         "Comparison group defined", "Say what the study group is compared with."),
        ("effect", bool(proto.get("effect_basis")), "Smallest effect that matters is justified",
         "Say where the expected values come from: a cited study, pilot data or a clinical judgement."),
        ("n", bool(ss.get("n_total")), "Sample size computed", "Fill in the inputs so the sample size can be computed."),
        ("attrition", "n_recruit" in ss and ss.get("n_recruit", 0) > ss.get("n_total", 0),
         "Drop-out / non-response allowed for", "Add an expected drop-out or non-response rate."),
        ("sampling", bool((proto.get("sampling") or "").strip()), "Sampling method stated",
         "Say how participants are chosen (random, consecutive, cluster, convenience) and from which list."),
        ("confounders", len([c for c in (proto.get("confounders") or []) if c.strip()]) >= (0 if design in ("rct", "pre_post") else 3),
         "Main confounders listed", "List at least three variables that could distort the comparison."),
        ("refs", len(ver) >= 3 and not bad, "At least 3 references, all checked against real records",
         "Add references by DOI; remove any that are not found, retracted or mismatched."),
        ("ethics", bool(proto.get("ethics_ok")), "Ethics plan confirmed", "Tick the ethics items you have planned."),
    ]
    out = [{"key": k, "ok": bool(ok), "label": READY_AR[k][0] if lang == "ar" else lab,
            "fix": READY_AR[k][1] if lang == "ar" else fix} for k, ok, lab, fix in items]
    return {"score": sum(1 for i in out if i["ok"]), "total": len(out), "items": out}


# ── export ───────────────────────────────────────────────────────────────────

HEAD = {
    "title": {"en": "Study protocol", "ar": "بروتوكول الدراسة"},
    "question": {"en": "1. Research question", "ar": "1. سؤال البحث"},
    "frame": {"en": "2. Framing", "ar": "2. عناصر السؤال"},
    "design": {"en": "3. Study design", "ar": "3. تصميم الدراسة"},
    "sampling": {"en": "4. Participants and sampling", "ar": "4. المشاركون وطريقة الاختيار"},
    "n": {"en": "5. Sample size", "ar": "5. حجم العينة"},
    "measure": {"en": "6. Outcome and measurement", "ar": "6. النتيجة وأداة القياس"},
    "analysis": {"en": "7. Analysis plan", "ar": "7. خطة التحليل"},
    "threats": {"en": "8. Threats to validity", "ar": "8. مهددات الصدق"},
    "confounders": {"en": "Confounders to adjust for", "ar": "المتغيرات المربكة التي سيُضبط لها"},
    "ethics": {"en": "9. Ethics", "ar": "9. الأخلاقيات"},
    "timeline": {"en": "10. Timeline", "ar": "10. الجدول الزمني"},
    "refs": {"en": "11. References (each checked against OpenAlex)", "ar": "11. المراجع (كل مرجع تم التحقق منه في OpenAlex)"},
    "check": {"en": "Supervisor checklist", "ar": "قائمة تحقق المشرف"},
    "disclosure": {"en": "AI-use statement", "ar": "بيان استخدام الذكاء الاصطناعي"},
    "population": {"en": "Population", "ar": "المجتمع"},
    "exposure": {"en": "Exposure / intervention", "ar": "التعرض / التدخل"},
    "comparator": {"en": "Comparison", "ar": "المقارنة"},
    "outcome": {"en": "Primary outcome", "ar": "النتيجة الأساسية"},
    "setting": {"en": "Setting", "ar": "المكان"},
    "recruit": {"en": "Recruit", "ar": "يُجنَّد"},
    "analysed": {"en": "needed for analysis", "ar": "مطلوب للتحليل"},
    "formula": {"en": "Formula", "ar": "المعادلة"},
    "source": {"en": "Source of the formula", "ar": "مصدر المعادلة"},
    "basis": {"en": "Where the expected values come from", "ar": "مصدر القيم المتوقعة"},
    "months": {"en": "months", "ar": "أشهر"},
    "need_you": {"en": "Still needs your judgement", "ar": "ما زال يحتاج إلى حكمك"},
}

STATUS = {
    "verified": {"en": "✓ verified", "ar": "✓ تم التحقق"},
    "found": {"en": "✓ found (no DOI)", "ar": "✓ موجود (بلا DOI)"},
    "retracted": {"en": "✗ RETRACTED", "ar": "✗ مسحوب"},
    "title_mismatch": {"en": "⚠ title does not match the DOI", "ar": "⚠ العنوان لا يطابق DOI"},
    "not_found": {"en": "✗ DOI not found", "ar": "✗ لم يُعثر على DOI"},
    "unchecked": {"en": "? not checked (site did not answer)", "ar": "? لم يُتحقق (لم يستجب الموقع)"},
}


def _h(key: str, lang: str) -> str:
    return HEAD[key].get(lang) or HEAD[key]["en"]


def disclosure(lang: str = "en", ai_drafted: bool = False) -> str:
    if lang == "ar":
        base = ("أُعدّ هذا البروتوكول باستخدام IdeaGraph Protocol Studio. حُسب حجم العينة بالشيفرة من المدخلات المذكورة، "
                "وتم التحقق من كل مرجع في OpenAlex. قرر الباحث السؤال والتصميم والنتيجة وأصغر أثر مهم.")
        return base + (" صيغت فقرة الخلفية بمساعدة نموذج ذكاء اصطناعي وراجعها الباحث." if ai_drafted else "")
    base = ("This protocol was prepared with IdeaGraph Protocol Studio. The sample size was computed in code from "
            "the inputs shown, and every reference was checked against OpenAlex. The researcher chose the question, "
            "the design, the outcome and the smallest effect that matters.")
    return base + (" The background paragraph was drafted with an AI model and reviewed by the researcher."
                   if ai_drafted else "")


def to_markdown(proto: Dict[str, Any], lang: str = "en") -> str:
    f = proto.get("frame") or {}
    d = proto.get("design", "cross_sectional")
    ot = proto.get("outcome_type", "binary")
    ss = proto.get("sample_size") or {}
    L: List[str] = [f"# {_h('title', lang)}: {proto.get('title') or proto.get('question', '')}", ""]
    L += [f"## {_h('question', lang)}", proto.get("question", ""), ""]
    if proto.get("background"):
        L += [proto["background"], ""]
    L += [f"## {_h('frame', lang)}"]
    for k in ("population", "exposure", "comparator", "outcome", "setting"):
        if f.get(k):
            L.append(f"- **{_h(k, lang)}:** {f[k]}")
    L += ["", f"## {_h('design', lang)}", f"**{DESIGNS[d]['name'][lang if lang in ('en', 'ar') else 'en']}.** "
          f"{DESIGNS[d]['when'][lang if lang in ('en', 'ar') else 'en']}", ""]
    L += [f"## {_h('sampling', lang)}", proto.get("sampling") or "—", ""]
    L += [f"## {_h('n', lang)}"]
    if ss.get("n_total"):
        rec = ss.get("n_recruit", ss["n_total"])
        L.append(f"**{_h('recruit', lang)} {rec}** ({ss['n_total']} {_h('analysed', lang)}"
                 + (f"; {ss['n_by_group'][0]} + {ss['n_by_group'][1]}" if len(ss.get("n_by_group") or []) == 2 else "")
                 + (f"; clusters {ss['clusters_by_group']}" if ss.get("clusters_by_group") else "") + ").")
        L += ["", f"- {_h('formula', lang)}: `{ss.get('formula', '')}`"]
        for k, v in (ss.get("inputs") or {}).items():
            L.append(f"- {k}: {v}")
        for s in ss.get("steps") or []:
            L.append(f"- {s}")
        L.append(f"- {_h('source', lang)}: {ss.get('source', '')}")
        if proto.get("effect_basis"):
            L.append(f"- {_h('basis', lang)}: {proto['effect_basis']}")
    L += ["", f"## {_h('measure', lang)}", f"{f.get('outcome', '')} ({ot})" + (f" — {proto['outcome_tool']}" if proto.get("outcome_tool") else ""), ""]
    L += [f"## {_h('analysis', lang)}"] + [f"- {a}" for a in analysis_plan(d, ot)]
    conf = [c for c in proto.get("confounders") or [] if c.strip()]
    if conf:
        L += ["", f"**{_h('confounders', lang)}:** " + ", ".join(conf)]
    L += ["", f"## {_h('threats', lang)}"] + [f"- {t}" for t in threats(d)]
    L += ["", f"## {_h('ethics', lang)}"] + [f"- {e}" for e in ethics_items(d, lang)]
    L += ["", f"## {_h('timeline', lang)}"]
    total = 0
    for step, mo in timeline(d):
        total += mo
        L.append(f"- {step}: {mo} {_h('months', lang)}")
    L += [f"- **Total: {total} {_h('months', lang)}**", ""]
    L += [f"## {_h('refs', lang)}"]
    for i, r in enumerate(proto.get("references") or [], 1):
        st_ = STATUS.get(r.get("status", ""), {}).get(lang, r.get("status", ""))
        L.append(f"{i}. {cite(r)} [{st_}]")
    rd = readiness(proto, lang)
    L += ["", f"## {_h('check', lang)} — {rd['score']}/{rd['total']}"]
    for it in rd["items"]:
        L.append(f"- [{'x' if it['ok'] else ' '}] {it['label']}" + ("" if it["ok"] else f" — {it['fix']}"))
    L += ["", f"## {_h('disclosure', lang)}", disclosure(lang, bool(proto.get("ai_drafted"))), ""]
    return "\n".join(L)


def to_docx(proto: Dict[str, Any], lang: str = "en") -> bytes:
    """Word file of the same content; right-to-left paragraphs for Arabic."""
    from docx import Document
    from docx.oxml.ns import qn
    from docx.oxml import OxmlElement
    doc = Document()
    rtl = lang == "ar"

    def _rtl(par: Any) -> None:
        if not rtl:
            return
        ppr = par._p.get_or_add_pPr()
        bidi = OxmlElement("w:bidi")
        bidi.set(qn("w:val"), "1")
        ppr.append(bidi)
        for run in par.runs:
            rpr = run._r.get_or_add_rPr()
            el = OxmlElement("w:rtl")
            el.set(qn("w:val"), "1")
            rpr.append(el)

    for line in to_markdown(proto, lang).splitlines():
        s = line.rstrip()
        if not s:
            continue
        if s.startswith("# "):
            par = doc.add_heading(s[2:], level=0)
        elif s.startswith("## "):
            par = doc.add_heading(s[3:], level=1)
        elif s.startswith("- [x] ") or s.startswith("- [ ] "):
            par = doc.add_paragraph(("☑ " if s[3] == "x" else "☐ ") + s[6:].replace("**", ""))
        elif s.startswith("- "):
            par = doc.add_paragraph(s[2:].replace("**", "").replace("`", ""), style="List Bullet")
        elif re.match(r"^\d+\. ", s):
            par = doc.add_paragraph(s.split(". ", 1)[1], style="List Number")
        else:
            par = doc.add_paragraph(s.replace("**", "").replace("`", ""))
        _rtl(par)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def background_prompt(question: str, refs: List[Dict[str, Any]], lang: str = "en") -> str:
    """Prompt for an optional AI-drafted background that may cite only the
    numbered, verified papers given."""
    lines = []
    for i, r in enumerate(refs, 1):
        abs_ = (r.get("abstract") or "")[:600]
        lines.append(f"[{i}] {r.get('title')} ({r.get('year')}). {abs_}")
    language = "Arabic" if lang == "ar" else "English"
    return (f"Write a background paragraph (120-180 words, {language}) for a study protocol on this question:\n"
            f"{question}\n\nUse ONLY the papers below and cite them as [1], [2] etc. Do not cite anything else, do "
            "not invent numbers, and say plainly what is not yet known.\n\n" + "\n".join(lines))


def keep_only_known_citations(text: str, n_refs: int) -> str:
    """Strip any [k] citation that does not point to one of the n verified papers."""
    def fix(m: re.Match) -> str:
        nums = [x.strip() for x in m.group(1).split(",")]
        good = [x for x in nums if x.isdigit() and 1 <= int(x) <= n_refs]
        return f"[{', '.join(good)}]" if good else ""
    return re.sub(r"\[(\d+(?:\s*,\s*\d+)*)\]", fix, text or "").strip()
