# Submitting CrossVal-100 to TMLR

TMLR (Transactions on Machine Learning Research) is free, indexed in Scopus, and uses double-blind review on OpenReview.

## Files to upload

| OpenReview field | File |
|---|---|
| PDF | `CrossVal100_TMLR_main.pdf`: anonymous, official TMLR template, 12 pages of main text, then references and appendices A–N (26 pages in total) |
| Supplementary material | `CrossVal100_TMLR_supplementary.zip` (2.1 MB): the anonymised CrossVal-100 release (data, ratings, harness, scripts), an anonymous datasheet and a README |

Do **not** link to Zenodo, GitHub or your companion paper during review. They show your name, and TMLR rejects papers that are not anonymous. After acceptance, the camera-ready version gets your name, the Zenodo DOI (10.5281/zenodo.23865699), funding and competing-interest statements, and author contributions back.

## Steps

1. **OpenReview profile.** Create or complete your profile at https://openreview.net/signup. Add Idlib University, your e-mail and your ORCID, and fill in the "Conflicts" section. New profiles without an institutional e-mail can take up to two weeks to be approved, so do this first.
2. Go to https://openreview.net/group?id=TMLR and click **Submit**.
3. Fill in the form:
   - **Title:** CrossVal-100: Auditing Integrity Invariants in LLM-Judged Research-Ideation Comparisons
   - **Authors:** yourself, from your OpenReview profile. This is hidden from reviewers.
   - **Abstract:** paste the text below.
   - **Submission length:** Regular submission (12 pages or less).
   - **PDF:** `CrossVal100_TMLR_main.pdf`
   - **Supplementary material:** `CrossVal100_TMLR_supplementary.zip`
   - **Previous TMLR submission:** this paper was never submitted to TMLR. If the form asks about earlier submissions of the same work, it was desk-rejected at Royal Society Open Science without review, and TMLR does not require you to report that.
   - **Competing interests:** if the form asks, say that you develop IdeaGraph, the system evaluated, and plan a commercial version. Only the editors see this field.
   - **Action editor suggestions / reviewer willingness:** fill these in as the form asks. TMLR expects authors to agree to review for the journal.
4. Submit, then open the submission page and check that the PDF shows "Anonymous authors" and "Under review as submission to TMLR".

## Abstract (paste into OpenReview)

Comparisons of research ideas scored by large language model (LLM) judges can fail silently: a judge that also generated the items, a quality gate that passes everything, or arms that differ in form rather than content each yields a clean-looking number. We propose three machine-checked integrity invariants (generator–judge disjointness, gate liveness and cross-arm format parity), with a rule restricting which margins may be interpreted when parity fails, and demonstrate them by auditing our own benchmark, CrossVal-100: 50 machine-generated research ideas and 50 ideas reconstructed from published papers, compared without source labels under a pre-specified one-sided non-inferiority test. The audit found two defects in the earlier release and a parity failure in the current one: generated ideas are 2.71 times longer than published ones (median ratio; threshold 1.5). Five of six judged margins are therefore excluded, and the remaining one, feasibility, is inconclusive (−0.14 on a 1–5 scale, one-sided p = 0.056). One panel judge fails the liveness check; the live two-judge panel gives −0.29 (95% confidence interval −0.57 to −0.01), and six further judges from two providers all place feasibility further against the generated ideas. The evidence supports the framework's diagnostic value, not a ranking of the system against published research.

## What changed from the RSOS version

- TMLR template (`tmlr.sty`, author–year citations), anonymous author block, and an AI-use footnote on page 1.
- To fit 12 pages, these parts moved to appendices without changing their wording:
  - the table of ideation systems;
  - release consistency (now Appendix J);
  - later releases;
  - three discussion subsections;
  - nine detailed limitation paragraphs.

  The main text points to each one.
- The supplementary sections S1–S9 are now appendices in the same PDF.
- The ethics statement is folded into Broader impact. The reproducibility statement points to the anonymised supplementary archive.
- All CrossVal-100 numbers are unchanged. A word-by-word comparison against the RSOS PDFs showed only reference numbering, section numbering and the removed RSOS boilerplate changed.
- The supplementary release zip is the same frozen v17 release. The only change is that the login name `zo01x` in four run scripts was replaced with `anon-user`. The tables still regenerate, and the release checker passes.
- References: the same 41 audited entries. The companion paper is cited as "Anonymous (2026), Manuscript".

## Building

`tools/convert.py` regenerates `_abstract.tex`, `_main_body.tex`, `_supp_body.tex` and `_extra_app.tex` from the RSOS source (`docs/paper/rsos`):
`python3 tools/convert.py ../rsos .`. Then run `pdflatex main && bibtex main && pdflatex main && pdflatex main`.
The datasheet (`datasheet.tex`, made with `tools/datasheet.py`) reads section numbers from `main.aux`, so build it after the main paper.
