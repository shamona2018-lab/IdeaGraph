#!/usr/bin/env python3
"""Desk-rejection red-flag check for a paper PDF (front page + visible scaffolding).

Usage: python3 frontpage_check.py PAPER.pdf
Checks:
  1. Page 1: nothing between the author block and the "Abstract" heading.
  2. Abstract is a single paragraph.
  3. No evidence-status scaffolding anywhere (STATUS RULE, claims ledger before the
     references, "Status:" caption lines, DERIVED/PROTOCOL/LOGGED tags).
  4. No internal draft-version labels (v0.1, v2.0 ...) or review-process references
     ("our reviewer response", "author response", "earlier draft").
  5. Whole sentences set in bold inside body text (a common "machine-written" tell).
Prints PASS/WARN lines; exit code 1 if any hard failure (checks 1-3).
"""
import sys, re, pymupdf

doc = pymupdf.open(sys.argv[1])
hard, warn = [], []

def lines(page):
    out = []
    for b in page.get_text("dict")["blocks"]:
        if b["type"] != 0: continue
        for l in b["lines"]:
            t = "".join(s["text"] for s in l["spans"]).strip()
            if t: out.append((l["bbox"][1], t, l["spans"]))
    return sorted(out, key=lambda x: x[0])

p1 = lines(doc[0])
abs_y = next((y for y, t, _ in p1 if t == "Abstract"), None)
if abs_y is None:
    hard.append("page 1: no 'Abstract' heading found")
else:
    auth_y = max((y for y, t, _ in p1 if re.search(r"double-blind review|Anonymous", t) and y < abs_y), default=None)
    if auth_y is not None:   # anonymous version: nothing may sit between the author block and the abstract
        between = [t for y, t, _ in p1 if auth_y < y < abs_y]
        if between:
            hard.append("page 1: content between author block and Abstract: " + " | ".join(between)[:300])
    else:                    # named version: look for boxes/rules/tables or scaffolding words above the abstract
        shapes = [d for d in doc[0].get_drawings() if 60 < d["rect"].y0 < abs_y]
        words = [t for y, t, _ in p1 if y < abs_y and re.search(r"STATUS|[Ll]edger|Status:|DERIVED|LOGGED|PROTOCOL", t)]
        if shapes or words:
            hard.append(f"page 1: boxes/rules ({len(shapes)}) or status words above the abstract: " + " | ".join(words)[:200])

text = "\n".join(p.get_text() for p in doc)
ref_pos = text.find("\nReferences\n")
body = text if ref_pos < 0 else text[:ref_pos]

for pat, msg in [(r"STATUS RULE", "status box text"),
                 (r"\bStatus:\s*(DERIVED|PROTOCOL|LOGGED)", "evidence-status caption lines"),
                 (r"\((LOGGED|DERIVED|PROTOCOL)\b", "evidence-status tags in headings"),
                 (r"^Claims ledger\s*$", "claims ledger in the main text")]:
    if re.search(pat, body, re.M):
        hard.append(f"{msg} found in main text")

for pat, msg in [(r"\bv0\.\d\b|\(v\d\.\d\)", "internal draft-version label"),
                 (r"reviewer response|author response|earlier draft", "review/draft-history wording")]:
    for m in re.finditer(pat, body):
        warn.append(f"{msg}: ...{body[max(0,m.start()-50):m.end()+40].replace(chr(10),' ')}...")

# abstract paragraphs: the abstract is an indented block between the "Abstract" heading and the
# first section heading on page 1; a new paragraph shows as a vertical gap well above the line pitch.
if abs_y is not None:
    def is_heading(t, sp):
        f = sp[0]["font"]
        return (re.match(r"^1\s*[A-Z]", t) or t in ("1", "Introduction")
                or (("Bold" in f or "Medi" in f) and sp[0]["size"] >= 11.5 and t != "Abstract"))
    intro_y = next((y for y, t, sp in p1 if y > abs_y + 5 and is_heading(t, sp)), None)
    ys = sorted({round(y, 1) for y, t, sp in p1
                 if y > abs_y + 5 and (intro_y is None or y < intro_y - 5) and sp[0]["bbox"][0] > 85})
    if len(ys) > 3:
        diffs = [b2 - a2 for a2, b2 in zip(ys, ys[1:]) if b2 - a2 > 3]
        med = sorted(diffs)[len(diffs) // 2]
        paras = 1 + sum(1 for d in diffs if d > 1.35 * med)
        if intro_y is None:
            warn.append("abstract continues past page 1 (very long abstract)")
        if paras > 1:
            warn.append(f"abstract has {paras} paragraphs (TMLR's template asks for one)")
    nwords = len(" ".join(t for y, t, sp in p1 if y > abs_y and (intro_y is None or y < intro_y) and sp[0]["bbox"][0] > 85).split())
    if nwords > 300:
        warn.append(f"abstract is long (~{nwords} words); 150-250 is typical")

# bold sentences in body text: join consecutive bold spans (PDF text often stores one word per span)
for pno, page in enumerate(doc):
    # Only runs that come AFTER ordinary text in the same paragraph are flagged: bold at the
    # start of a paragraph is a run-in heading (normal), sans-serif bold is a section heading.
    for blk in page.get_text("dict")["blocks"]:
        if blk["type"] != 0: continue
        run, plain_before = [], [0]
        def flush():
            words = " ".join(run).split()
            if len(words) >= 6 and plain_before[0] >= 3:
                warn.append(f"p{pno+1}: whole sentence in bold inside a paragraph: '{' '.join(words)[:80]}'")
            run.clear()
        for l in blk["lines"]:
            for sp in l["spans"]:
                f = sp["font"]; t = sp["text"]
                heading = "Sans" in f or "NimbusSanL" in f
                bold = ("Bold" in f or "Medi" in f) and sp["size"] < 11.5 and not heading
                if bold:
                    run.append(t)
                elif t.strip():
                    flush()
                    plain_before[0] += len(t.split())
        flush()

for h in hard: print("FAIL:", h)
for w in warn: print("WARN:", w)
if not hard and not warn: print("PASS: front page and scaffolding checks clean")
elif not hard: print("PASS (hard checks); review warnings above")
sys.exit(1 if hard else 0)
