# CrossVal-100: Royal Society Open Science submission source

Three documents, built with pdfLaTeX (TeX Live 2024 or 2025, as the Royal Society asks):

| File | What it is | Build |
|---|---|---|
| `main.tex` | The article, in the official RSOS template (`rsos.cls`, references with `RS.bst`) | `pdflatex main && bibtex main && pdflatex main && pdflatex main` |
| `supplementary.tex` | Electronic supplementary material 1: sections S1-S9, tables S1-S4 (the former appendices) | build `main` first, then the same four steps with `supplementary` |
| `datasheet.tex` | Electronic supplementary material 2: dataset documentation, licence and maintenance plan | `pdflatex datasheet` (twice) |

`refs_rsos.bib` is `refs.bib` with each DOI moved into the `note` field (RS.bst prints no DOI field) plus the Zenodo dataset entry. `main.bbl` and `supplementary.bbl` are included, as the Royal Society asks for LaTeX submissions.

**Before submitting:** replace `XXXXXXX` in `\newcommand{\zenodoDOI}{10.5281/zenodo.XXXXXXX}` in all three .tex files with your Zenodo record number, then rebuild.

The template's own title page produces a few overfull-box warnings (logo and sidebar) and one overfull-vbox warning per page (running head). They come from `rsos.cls` itself and appear with its sample file too.
