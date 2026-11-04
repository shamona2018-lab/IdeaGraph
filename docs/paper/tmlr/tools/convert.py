"""Convert the RSOS manuscript (main.tex + supplementary.tex) into one anonymous TMLR source."""
import re, sys
src, out = sys.argv[1], sys.argv[2]
main = open(f'{src}/main.tex').read()
supp = open(f'{src}/supplementary.tex').read()
bib = open(f'{src}/refs_rsos.bib').read()

# ---- 1. \citet back (RS.bst forced written-out names)
def forms(k):
    body = re.search(r'@\w+\{' + re.escape(k) + r',(.*?)\n\}', bib, re.S).group(1)
    a = re.search(r'author\s*=\s*\{(.*?)\},?\s*\n', body, re.S).group(1)
    sur = [x.split(',')[0].strip() for x in re.split(r'\s+and\s+', a)]
    if len(sur) == 1: return [sur[0]]
    if len(sur) == 2: return [f"{sur[0]} \\& {sur[1]}"]
    return [f"{sur[0]} et al.", f"{sur[0]} \\emph{{et al.}}"]
def uncite(t):
    for k in set(re.findall(r'~\\citep\{([^},]+)\}', t)):
        for f in forms(k):
            t = t.replace(f"{f}~\\citep{{{k}}}", f"\\citet{{{k}}}")
    return t
main = uncite(main)
assert '~\\citep' not in main, re.findall(r'.{30}~\\citep\{[^}]*\}', main)
for a, b in [('(a MiniLM model \\citep{reimers2019sbert,wang2020minilm})', '(a MiniLM model; \\citealp{reimers2019sbert,wang2020minilm})'),
             ('(on non-inferiority comparisons generally, see \\citep{piaggio2012})', '(on non-inferiority comparisons generally, see \\citealp{piaggio2012})'),
             ('(two-way random effects, absolute agreement \\citep{mcgraw1996})', '(two-way random effects, absolute agreement; \\citealp{mcgraw1996})')]:
    for name in ('main', 'supp'):
        pass
    main = main.replace(a, b); supp = supp.replace(a, b)

# ---- 2. ESM pointers -> appendix refs
S = {1:'app:pipeline',2:'app:examples',3:'app:rubric',4:'app:sensitivity',5:'app:stats',6:'app:repro',7:'app:crossprovider',8:'app:ablation',9:'app:engine'}
T = {1:'tab:lojo',2:'tab:icc',3:'tab:crossprov',4:'tab:engine'}
main = main.replace('\\esmref{sections~S1--S8}', 'Appendices~\\ref{app:pipeline}--\\ref{app:ablation}')
main = re.sub(r'\\esmref\{section~S(\d)\}', lambda m: f"Appendix~\\ref{{{S[int(m.group(1))]}}}", main)
main = re.sub(r'\\esmref\{table~S(\d)\}', lambda m: f"Table~\\ref{{{T[int(m.group(1))]}}}", main)
assert '\\esmref' not in main[main.index('\\begin{document}'):]

# ---- 3. body of main: from \section{Introduction} to before end statements
body = main[main.index('\\section{Introduction}'):main.index('%%%% End statements')]
abstract = re.search(r'\\begin\{abstract\}(.*?)\\end\{abstract\}', main, re.S).group(1).strip()

# anonymise: companion paper, the author, Zenodo
body = body.replace("A companion paper by the same author \\citep{alobed2026commons} is provided to the editor and reviewers as supplementary material. It studies",
                    "A companion manuscript \\citep{alobed2026commons} studies")
body = body.replace('corrected entry by entry by the author;', 'corrected entry by entry by the authors;').replace('entry-by-entry by the author (', 'entry-by-entry by the authors (')
body = body.replace('Our companion study corroborates', 'A companion study corroborates')
body = body.replace('matches the companion protocol,', 'matches the protocol of the companion manuscript \\citep{alobed2026commons},')
body = body.replace('is the subject of the companion work.', 'is the subject of a companion manuscript \\citep{alobed2026commons}.')
assert not re.search(r'the author\b', body) and 'same author' not in body, re.findall(r'.{40}the author.{20}', body)

# ---- 4. supplementary body -> appendices
sb = supp[supp.index('\\section{The IdeaGraph Pipeline}'):supp.index('\\end{document}')]
sb = re.sub(r'main text \\S\\ref\{M-([^}]*)\}', r'Section~\\ref{\1}', sb)
sb = re.sub(r'main text \\S\\S\\ref\{M-([^}]*)\}', r'Sections~\\ref{\1}', sb)
sb = re.sub(r'table~\\ref\{M-([^}]*)\}', r'Table~\\ref{\1}', sb)
sb = re.sub(r'tables~\\ref\{M-([^}]*)\}', r'Tables~\\ref{\1}', sb)
sb = re.sub(r'figure~\\ref\{M-([^}]*)\}', r'Figure~\\ref{\1}', sb)
sb = re.sub(r'\\ref\{M-([^}]*)\}', r'\\ref{\1}', sb)
sb = re.sub(r'\s*(of )?(the )?main text\b', ' ', sb).replace('  ', ' ')
sb = re.sub(r'\\bibliographystyle\{RS\}\s*\\bibliography\{refs_rsos\}', '', sb)
sb = uncite(sb)
sb = sb.replace('Artifacts: \\zenodourl{} (data under CC~BY~4.0 and code under the MIT License; the dataset documentation, licence and maintenance plan are in electronic supplementary material~2).',
  'Artifacts: an anonymised archive of the release is provided as supplementary material, and a public archive with a DOI will be linked on acceptance (data under CC~BY~4.0 and code under the MIT License; the dataset documentation, licence and maintenance plan are in the datasheet included in the supplementary material).')
sb = sb.replace('and the archived snapshot at \\zenodourl{} is an export of that commit.', 'and the archived snapshot is an export of that commit.')
assert 'zenodourl' not in sb and 'electronic supplementary' not in sb
open(out + '/_supp_body.tex', 'w').write(sb)
open(out + '/_main_body.tex', 'w').write(body)
open(out + '/_abstract.tex', 'w').write(abstract)
print('ok')

# ---- 5. TMLR length (12 pages before references): move detail to appendices
body = open(out + '/_main_body.tex').read()
def cut(t, start, end):
    i = t.index(start); j = t.index(end, i)
    return t[:i] + t[j:], t[i:j]
# (a) related work: system-comparison table and the three system-family paragraphs
body, rw = cut(body, '\\paragraph{Knowledge-graph-based ideation.}', '\\paragraph{Benchmarks for ideation.}')
body = body.replace('\\paragraph{Benchmarks for ideation.}',
    'Ideation systems themselves (knowledge-graph, chain-based, diversity-focused and end-to-end) are compared on three design axes in Appendix~\\ref{app:relatedsystems}.\n\n\\paragraph{Benchmarks for ideation.}', 1)
# (b) discussion: diversity, harness use, invariants elsewhere
body, disc = cut(body, '\\subsection{Diversity is not a component effect', '\\subsection{Broader impact}')
body = body.replace('\\subsection{Broader impact}',
    'Appendix~\\ref{app:discussion} discusses diversity in the ablations, how to run the harness on a new system, and the invariants outside ideation.\n\n\\subsection{Broader impact}', 1)
# (c) limitations: keep the four that bound the main claims, move the rest
body, lim = cut(body, '\\paragraph{Judge non-determinism and judge dependence.}', '\\section{Conclusion}')
lim_keep_human = re.search(r'\\paragraph\{No human panel in this release\.\}.*?(?=\\paragraph\{)', lim, re.S).group(0)
lim = lim.replace(lim_keep_human, '')
body = body.replace('\\section{Conclusion}', lim_keep_human.rstrip() + '\n\n\\paragraph{Further limitations.} Judge non-determinism and dependence, artifact--manuscript alignment, the panel that can no longer be re-run, the scope of disjointness, confounded generator changes, selection asymmetry, the FD thresholds, generator version and descriptor validity are discussed in Appendix~\\ref{app:limitations}.\n\n\\section{Conclusion}', 1)
# (d) later releases and release consistency
body, later = cut(body, '\\paragraph{Later releases.}', '\\subsection{The CrossVal-100 dataset}')
SPLIT = "The current release of IdeaGraph has a different default engine, which CrossVal-100 has not judged."
k = later.index(SPLIT) + len(SPLIT)
stub = later[:k].replace('CrossVal-100 has not judged.', 'CrossVal-100 has not judged (Appendix~\\ref{app:later}).')
later = '\\paragraph{Later releases.} ' + SPLIT + later[k:]
body = body.replace('\\subsection{The CrossVal-100 dataset}', stub + '\n\n\\subsection{The CrossVal-100 dataset}', 1)
body, cons = cut(body, '\\subsection{Release consistency', '\\subsection{Parity of the judge payload')
body = body.replace('\\subsection{Parity of the judge payload', 'A fourth check, release consistency (every released output recomputes from the released inputs), failed on first contact with our own artifact and is reported in Appendix~\\ref{sec:consistency}.\n\n\\subsection{Parity of the judge payload', 1)
cons = cons.replace('\\subsection{', '\\section{', 1)
later = later.replace('\\paragraph{Later releases.}', '\\section{Later releases of the system}\n\\label{app:later}\n\n', 1)
extra_more = cons + later
extra = (extra_more + '\\section{Ideation systems compared}\n\\label{app:relatedsystems}\n\n' + rw +
         '\\section{Further discussion}\n\\label{app:discussion}\n\n' + disc +
         '\\section{Further limitations}\n\\label{app:limitations}\n\n' + lim)
body = body.replace('central frontier in large language model (LLM) research.', 'central frontier in large language model (LLM) research.\\aiusenote{}', 1)
body = body.replace('\\subsection{Broader impact}', '\\subsection{Broader impact}\n\\label{sec:broader}', 1)
i = body.index('\\subsection{Broader impact}'); j = body.index('\\subsection{Limitations}', i)
body = body[:j].rstrip() + ' No human participants were involved and no personal information was processed; the published half redistributes 7-field reconstructions and provenance metadata of public papers, each traceable to its public arXiv record, not the source documents.\n\n' + body[j:]
assert '\\aiusenote' in body
open(out + '/_main_body.tex', 'w').write(body)
open(out + '/_extra_app.tex', 'w').write(extra)
print('moved', len(rw), len(disc), len(lim))
