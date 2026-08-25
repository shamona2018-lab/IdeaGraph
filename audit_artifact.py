#!/usr/bin/env python3
"""Hostile-reviewer audit of the CrossVal-100 artifact. READ ONLY.

Makes no network calls, no API calls, and writes nothing. Run from the
repository root:

    python audit_artifact.py

Exit code 0 iff every check PASSes. Checks 2 and 3 are the load-bearing ones.
"""
import hashlib, json, os, random, subprocess, sys

results = {}
def report(n, name, status, *lines):
    results[n] = (name, status)
    print(f"\n{'='*72}\n[{n}] {name}: {status}\n{'='*72}")
    for l in lines: print(l)

# ---------- 1. release consistency ----------
if os.path.exists("check_released_outputs.py"):
    r = subprocess.run([sys.executable, "check_released_outputs.py"],
                       capture_output=True, text=True)
    report(1, "Release consistency", "PASS" if r.returncode == 0 else "FAIL",
           f"exit code: {r.returncode}", "--- stdout ---", r.stdout.rstrip(),
           "--- stderr ---", r.stderr.rstrip())
else:
    report(1, "Release consistency", "FAIL", "check_released_outputs.py not found")

# ---------- 2. manifest hash integrity ----------
MP = "docs/serialization_manifest.json"

def _man_items(man):
    """items may be a list of records or a dict keyed by id; normalise to dict."""
    it = man.get("items", {})
    if isinstance(it, list):
        return {rec.get("id", f"#{k}"): rec for k, rec in enumerate(it)}
    return it

# (text field, hash field) pairs, in both naming conventions seen in the wild
_PAIRS = (("embedding_text", "embedding_text_sha256"),
          ("canonical_text", "canonical_sha256"),
          ("judge_payload", "judge_payload_sha256"))

try:
    man = json.load(open(MP, encoding="utf-8-sig"))
    items = _man_items(man)
    ok = bad = 0; bad_ex = []
    for iid, rec in items.items():
        for tk, hk in _PAIRS:
            if tk not in rec or hk not in rec:
                continue
            got = hashlib.sha256(rec[tk].encode("utf-8")).hexdigest()
            if got == rec[hk]: ok += 1
            else:
                bad += 1
                if len(bad_ex) < 5:
                    bad_ex.append(f"  {iid}.{tk}: stored {rec[hk][:16]}... recomputed {got[:16]}...")
    fd = man.get("fd_inputs", {})
    def _g(*names):
        for n in names:
            if n in fd: return fd[n]
        return None
    checks = [("median ratio rho", _g("median_ratio_rho","median_ratio"), 2.707, 0.002),
              ("omega",            _g("range_overlap_omega","omega"),      0.00, 0.0005),
              ("gen mean",         _g("mean_chars_generated","gen_mean"), 3041.2, 0.15),
              ("pub mean",         _g("mean_chars_published","pub_mean"), 1114.3, 0.15)]
    fd_lines, fd_ok = [], True
    for label, v, target, tol in checks:
        good = v is not None and abs(float(v) - target) <= tol
        fd_ok &= good
        fd_lines.append(f"  {label}: {v!r} (expected ~{target}) {'OK' if good else 'MISMATCH'}")
    rd = fd.get("ranges_disjoint"); fd_ok &= (rd is True)
    fd_lines.append(f"  ranges_disjoint: {rd!r} (expected True) {'OK' if rd is True else 'MISMATCH'}")
    # benchmark file hash, if declared
    bl = []
    bs = man.get("benchmark_sha256"); bf = man.get("benchmark_file")
    if bs and bf and os.path.exists(bf):
        got = hashlib.sha256(open(bf, "rb").read()).hexdigest()
        bl.append(f"  benchmark_sha256: {'MATCH' if got == bs else 'MISMATCH'} ({bf})")
        fd_ok &= (got == bs)
    total = ok + bad
    status = "PASS" if (bad == 0 and total == 200 and fd_ok) else "FAIL"
    report(2, "Serialization manifest integrity", status,
           f"hashes verified: {ok}/{total} match, {bad} mismatch",
           "expected total: 200 (100 embedding + 100 judge payload)",
           *(bad_ex or ["  (no hash mismatches)"]), *bl, "fd_inputs:", *fd_lines)
except Exception as e:
    report(2, "Serialization manifest integrity", "FAIL", f"could not verify: {e!r}")

# ---------- 3. manifest vs live serializer ----------
try:
    sys.path.insert(0, ".")
    from evaluation.metrics import idea_to_text
    from evaluation.judges import _judge_user_prompt
    entries = {}
    for line in open("data/crossval/crossval100.jsonl", encoding="utf-8"):
        if line.strip():
            e = json.loads(line); entries[e["id"]] = e
    man = _man_items(json.load(open(MP, encoding="utf-8-sig")))
    ids = sorted(set(man) & set(entries))
    random.seed(0)
    sample = random.sample(ids, min(5, len(ids)))
    def _emb(rec): return rec.get("embedding_text", rec.get("canonical_text"))
    lines, all_ok = [], True
    for iid in sample:
        c_live, j_live = idea_to_text(entries[iid]), _judge_user_prompt(entries[iid])
        cm = (c_live == _emb(man[iid])); jm = (j_live == man[iid].get("judge_payload"))
        all_ok &= cm and jm
        lines.append(f"  {iid}: embedding {'IDENTICAL' if cm else 'DIFFERS'}, "
                     f"judge payload {'IDENTICAL' if jm else 'DIFFERS'}")
    mismatched = [i for i in ids
                  if idea_to_text(entries[i]) != _emb(man[i])
                  or _judge_user_prompt(entries[i]) != man[i].get("judge_payload")]
    all_ok &= not mismatched
    report(3, "Manifest vs live serializer", "PASS" if all_ok else "FAIL",
           f"sampled {len(sample)} items (seed 0):", *lines,
           f"exhaustive over all {len(ids)} items: {len(mismatched)} mismatches"
           + (f" -> {mismatched[:5]}" if mismatched else ""))
except Exception as e:
    report(3, "Manifest vs live serializer", "INCONCLUSIVE",
           f"could not import or compare: {e!r}")

# ---------- 4. text encoding ----------
try:
    flagged, noted = [], []
    for fn in sorted(os.listdir("docs")):
        p = os.path.join("docs", fn)
        if not os.path.isfile(p): continue
        b2 = open(p, "rb").read(2)
        if b2 in (b"\xff\xfe", b"\xfe\xff"): flagged.append(f"  {p}: starts {b2.hex(' ').upper()} (UTF-16)")
        elif open(p,"rb").read(3) == b"\xef\xbb\xbf": noted.append(f"  {p}: UTF-8 BOM (acceptable)")
    report(4, "Text encoding", "FAIL" if flagged else "PASS",
           *(flagged or ["  no UTF-16 files under docs/"]), *noted)
except Exception as e:
    report(4, "Text encoding", "INCONCLUSIVE", repr(e))

# ---------- 5. inventory ----------
NEED = ["check_released_outputs.py","icc_uncertainty.py","serialize_manifest.py",
        "make_lockfile.py","judge_liveness.py","lojo_sensitivity.py","reproduce_tables.py",
        "LICENSE","DATA_LICENSE.md","requirements.lock.txt","requirements.benchmark.lock.txt",
        "tests/test_serialization_contract.py",
        "docs/environment.txt","docs/model_versions.md","docs/serialization_manifest.json",
        "docs/icc_uncertainty.txt","docs/release_consistency.txt","docs/judge_liveness.txt",
        "docs/lojo_v3.txt","docs/table_reproduction.txt","docs/verify_v13.txt"]
lines, bad = [], False
for f in NEED:
    if not os.path.exists(f): lines.append(f"  MISSING   {f}"); bad = True
    else:
        sz = os.path.getsize(f)
        if sz == 0: lines.append(f"  ZERO-BYTE {f}"); bad = True
        else: lines.append(f"  ok {sz:>10,}  {f}")
report(5, "Claimed-file inventory", "FAIL" if bad else "PASS", *lines)

# ---------- 6. lockfile scope ----------
LF = "requirements.benchmark.lock.txt"
APP = ["altair","aiohttp","celery","streamlit","stripe","facenet-pytorch","torchvision"]
NEEDPKG = ["torch","transformers","numpy","scipy","scikit-learn","sentence-transformers"]
try:
    raw = open(LF, encoding="utf-8-sig").read()
    pkgs = {}
    for line in raw.splitlines():
        line = line.strip()
        if not line or line.startswith("#"): continue
        for sep in ("==",">=","<=","~=","@"," "):
            if sep in line:
                pkgs[line.split(sep)[0].strip().lower()] = line; break
        else: pkgs[line.lower()] = line
    leaked = [pkgs[p] for p in APP if p in pkgs]
    absent = [p for p in NEEDPKG if p not in pkgs]
    local_ver = [v for v in pkgs.values() if "+" in v.split("==")[-1]]
    report(6, "Lockfile scope", "FAIL" if (leaked or absent) else "PASS",
           f"  packages listed: {len(pkgs)}",
           "  application-only packages present: " + (", ".join(leaked) if leaked else "none"),
           "  required packages absent: " + (", ".join(absent) if absent else "none"),
           "  local-version wheels (will not resolve from default PyPI): " +
           (", ".join(local_ver) if local_ver else "none"))
except Exception as e:
    report(6, "Lockfile scope", "FAIL", f"could not read {LF}: {e!r}")

# ---------- 7. secret scan ----------
import re
PATTERNS = [("OpenAI-style","sk-[A-Za-z0-9]{20,}"),("Anthropic","sk-ant-[A-Za-z0-9_-]{20,}"),
            ("GitHub PAT","gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}"),
            ("AWS","AKIA[0-9A-Z]{16}"),("Google","AIza[0-9A-Za-z_-]{30,}"),
            ("Slack","xox[baprs]-[A-Za-z0-9-]{10,}"),("Bearer","Bearer\\s+[A-Za-z0-9._-]{25,}")]
try:
    tracked = subprocess.run(["git","ls-files"],capture_output=True,text=True).stdout.split()
    hits = []
    for f in tracked:
        try: data = open(f,"rb").read()
        except OSError: continue
        if b"\x00" in data[:2000]: continue
        text = data.decode("utf-8","ignore")
        for label, pat in PATTERNS:
            for m in re.findall(pat, text):
                if re.search(r"(xxx+|placeholder|example|your[-_]?key|test)", m, re.I): continue
                if f.endswith(".env.example"): continue
                hits.append(f"  {f}: {label}: {m[:12]}...{m[-4:]} (len {len(m)})")
    report(7, "Secret scan", "FAIL" if hits else "PASS",
           f"  tracked files scanned: {len(tracked)}",
           *(hits or ["  no live-looking credentials found"]))
except Exception as e:
    report(7, "Secret scan", "INCONCLUSIVE", repr(e))

print("\n" + "="*72 + "\nSUMMARY\n" + "="*72)
for n in sorted(results):
    name, st = results[n]; print(f"  {n}. {name:<38} {st}")
sys.exit(0 if all(s == "PASS" for _, s in results.values()) else 1)
