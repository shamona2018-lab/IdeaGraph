# CrossVal-100 → Royal Society Open Science: what you do on the site

Article type: **Research article**. Submission is through ScholarOne (Royal Society Open Science "Submit" page). Initial submission is a PDF; LaTeX source is needed only at revision.

## Before you start (one-time, about 30 minutes)

1. **Create the Zenodo record** for the CrossVal-100 release (dataset + harness + ratings, the tagged commit). Copy the DOI number.
   Optional but good: before you freeze it, add the three documentation items listed in supplementary section S6 (benchmark README, table-to-script map, per-topic selection table). Then that paragraph can be shortened.
2. **Put the DOI into the source.** In `main.tex`, `supplementary.tex` and `datasheet.tex`, replace `XXXXXXX` in
   `\newcommand{\zenodoDOI}{10.5281/zenodo.XXXXXXX}`. Rebuild (see README in the zip), or ask me to do it.
3. **Have your ORCID ready** (0009-0005-4881-3363). The submitting author must give one.

## Files to upload

| Upload as | File |
|---|---|
| Main document | `CrossVal100_RSOS_main.pdf` (20 pages) |
| Electronic supplementary material | `CrossVal100_RSOS_ESM1_supplementary.pdf` (sections S1–S9, tables S1–S4) |
| Electronic supplementary material | `CrossVal100_RSOS_ESM2_datasheet.pdf` (dataset documentation, licence, maintenance plan) |
| Supplementary material for review | The companion paper "The Ideation Commons" PDF. The text says it is provided to the editor and reviewers, so it must be uploaded. If you would rather not, tell me and I will change that sentence. |
| Cover letter | Paste or upload `cover_letter_draft.md` after you edit it. |

Supplementary files are published under CC BY on figshare, so give each a clear title and description.

## Form fields in ScholarOne

- **Affiliation:** list **Idlib University, Faculty of Information Engineering, Idlib, Syria** first (primary). This is what triggers the article processing charge waiver for authors from Syria. Check the waiver on the RSOS charges page before you pay anything.
- **Subject areas:** pick from their list. Closest: artificial intelligence, computer science, statistics.
- **Keywords:** large language models, LLM-as-a-judge, evaluation methodology, benchmark integrity, non-inferiority testing, research ideation, reproducibility.
- **Ethics:** "This study involved no human participants, animals or fieldwork." (Full text is at the end of the paper; copy it.)
- **Data accessibility:** copy the statement at the end of the paper, with the real Zenodo DOI. RSOS does not accept "available on request".
- **Declaration of AI use:** copy the statement at the end of the paper. It will be published.
- **Author contributions (CRediT):** tick Conceptualization, Data curation, Formal analysis, Investigation, Methodology, Software, Validation, Visualization, Writing – original draft, Writing – review & editing.
- **Competing interests:** declare one (you develop IdeaGraph and plan a paid version); paste the statement from the end of the paper. **Funding:** none.
- **Suggested reviewers:** RSOS asks for some. Good candidates are authors of work the paper builds on, with no conflict with you, for example: Chenglei Si (Stanford; ideation and execution studies), Tim Schopf or Michael Färber (TU Dresden; RINoBench novelty judgment), Lingjiao Chen (LLM behaviour drift), Arjun Panickssery (LLM self-preference). Find current e-mails on their recent papers or homepages.
- **Open peer review:** RSOS publishes reviews with the article; nothing to choose.
- **Media summary:** not needed now; it is asked for at acceptance (up to 100 words for a general audience).

## What changed from the DMLR version

- Official RSOS template (`rsos.cls`), numbered references in order of citation (RS style), British spelling where it mattered (behaviour, favour, modelling, licence).
- Abstract cut from ~300 to 199 words (RSOS limit 200), no references, abbreviations spelled out.
- Structure: Introduction, Related work, Methods, Results, Discussion (with Broader impact and Limitations), Conclusion, then the RSOS end statements (Ethics, Data accessibility, Declaration of AI use, Authors' contributions, Competing interests, Funding).
- Appendices A–I moved to supplementary sections S1–S9; the datasheet is its own supplementary file.
- OpenReview placeholder link removed. Zenodo DOI is one clearly marked placeholder per file.
- Reproducibility paragraph (old Appendix F, now S6) rewritten: it now lists what is shipped and the three documentation items not yet archived, and says none of them is needed to recompute any reported number.
- Div-Pair is still marked provisional. Every CrossVal-100 number is unchanged (checked by a number-by-number comparison against the old source).
- Reference check: all 41 external references found and matched against primary sources; one publisher name fixed (Schopf & Färber, LREC 2026). Details: `reference_audit.md`.
