"""Anonymous datasheet for the TMLR supplementary: pointers re-targeted to the TMLR paper via xr."""
import re, sys
src, out = sys.argv[1], sys.argv[2]
d = open(src).read()
num2lab = {'1':'sec:intro','2':'sec:related','3':'sec:methods','4':'sec:resultsall','5':'sec:discussion','6':'sec:conclusion',
 '3(a)':'sec:system','3(b)':'sec:crossval','3(c)':'sec:selection','3(d)':'sec:metrics','3(e)':'sec:judging','3(f)':'sec:invariants',
 '4(a)':'sec:disjoint','4(b)':'sec:liveness','4(c)':'sec:parity','4(d)':'sec:consistency','4(e)':'sec:topic','4(f)':'sec:results',
 '4(g)':'sec:parity-rule','4(h)':'sec:judge-sens','4(i)':'sec:judge-live','5(e)':'sec:elsewhere','5(f)':'sec:broader','5(g)':'sec:limitations'}
S = {1:'app:pipeline',2:'app:examples',3:'app:rubric',4:'app:sensitivity',5:'app:stats',6:'app:repro',7:'app:crossprovider',8:'app:ablation',9:'app:engine'}
d = re.sub(r'ESM~1 \\S S(\d)', lambda m: f"App.~\\ref{{M-{S[int(m.group(1))]}}}", d)
d = re.sub(r'(?<![\w(])(\d\([a-i]\)|[1-6])(?![\w(]|--)(?=[,;) }]|--|\Z)', lambda m: f"\\ref{{M-{num2lab[m.group(1)]}}}" , d) if False else d
# targeted: only inside \src{...} / \srcn{...} arguments
def fix(arg):
    return re.sub(r'(\d\([a-i]\)|(?<![\d.])[1-6](?![\d(]))', lambda m: f"\\ref{{M-{num2lab[m.group(1)]}}}", arg)
d = re.sub(r'\\(src|srcn)\{((?:[^{}]|\{[^{}]*\})*)\}', lambda m: f"\\{m.group(1)}{{{fix(m.group(2))}}}", d)
d = d.replace("Table~4", "Table~\\ref{M-tab:tests}")
# header, anonymity, access
i = d.index('{\\normalsize\\bfseries Mohammad Alobed\\par}'); j = d.index('\\end{center}', i)
d = d[:i] + '{\\normalsize Anonymous authors (paper under double-blind review)\\par}\n' + d[j:]
d = d.replace('pdfauthor={Mohammad Alobed}', 'pdfauthor={Anonymous}')
d = re.sub(r'% Archive link:.*\n% ZENODO DOI.*\n\\newcommand\{\\zenodoDOI\}\{[^}]*\}\n\\newcommand\{\\zenodourl\}\{[^\n]*\}\n', '\\\\usepackage{xr-hyper}\n\\\\externaldocument[M-]{main}\n', d)
d = re.sub(r'This document \(electronic supplementary material~2\) accompanies the Royal Society Open Science\narticle', 'This document is part of the supplementary material of the paper', d)
d = d.replace("each fact is followed by the section (\\S) of the\nmain text, or the section of electronic supplementary material~1 (App.~\\ref{M-app:pipeline}--S9), it comes from.",
              "each fact is followed by the section (\\S) or appendix of the paper it comes from.")
d = d.replace("The dataset, the harness and all released records are archived at \\zenodourl. Reviewers and the\npublic can view and download them there without logging in.",
              "For review, the dataset, the harness and all released records are provided as an anonymised archive in the supplementary material. On acceptance they will be published in a public archive with a DOI, where anyone can download them without logging in.")
d = d.replace("The author bears all responsibility in case of violation of rights and confirms the data license\nstated above.",
              "The authors bear all responsibility in case of violation of rights and confirm the data license\nstated above.")
d = d.replace("The dataset is archived on Zenodo with a DOI (\\zenodourl). Corrections are issued as new versions of\nthe same record, with a changelog. The author maintains the dataset and answers questions at\n\\texttt{zo01x@outlook.com}.",
              "On acceptance the dataset will be archived with a DOI. Corrections are issued as new versions of\nthe same record, with a changelog. The authors maintain the dataset; contact details are withheld for review.")
d = d.replace("The dataset was created by the paper's author, and", "The dataset was created by the paper's authors, and")
d = d.replace("corrected entry by entry by the author (", "corrected entry by entry by the authors (")
print([m for m in re.findall(r'.{60}electronic\s+supplementary.{60}', d, re.S)])
d = d.replace("The dataset was created by the paper's authors, and the work received no external funding\n\\srcn{title page; Funding statement}", "The dataset was created by the paper's authors")
assert 'Funding statement' not in d
for bad in ['Alobed','zo01x','Idlib','Madinah','zenodo','Royal','ESM','electronic supplementary','\\zenodourl']:
    assert bad not in d.replace('\n',' '), (bad, re.findall('.{40}'+re.escape(bad)+'.{40}', d))
open(out, 'w').write(d)
print('ok')
