"""Train and test gap_reader's weights.

    python benchmarks/train_gap_reader.py --data labelled.jsonl [--test other.jsonl] [--write]

Each line of the data: {"topic", "sent", "title", "kind", "pos", "next",
"review", "year", "label"}; label is a kind letter (S specific gap, V vague
gap, O own next step or limit, A advice, N none of these) and flags (d
cannot stand alone, x off the topic, f the paper fills it itself). The
sentences are quotes from papers, so the data is not kept in this repository.

Without --test, prints cross-validated AUC with whole topics held out. With
--test, trains on --data and scores --test. --write trains on everything and
writes gap_reader_weights.json. Needs scikit-learn (already required)."""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from collections import defaultdict
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import gap_reader as gr  # noqa: E402

DENSE_WEIGHT = 0.3
C = 2.0
MIN_TOPICS = 3               # a word sequence counts only when it is seen under this many topics


def target(label: str, head: str) -> bool:
    return {"real": label[0] in "SV", "specific": label[0] == "S",
            "alone": "d" not in label[1:], "on": "x" not in label[1:],
            "open": "f" not in label[1:]}[head]


def similarities(rows: Sequence[Dict[str, Any]]) -> Optional[List[Dict[str, float]]]:
    import relevance
    if not relevance.warm(wait_s=60):
        return None
    out: List[Dict[str, float]] = [{} for _ in rows]
    by_topic: Dict[str, List[int]] = defaultdict(list)
    for i, r in enumerate(rows):
        by_topic[r["topic"]].append(i)
    for topic, idx in by_topic.items():
        for at in range(0, len(idx), 30):
            part = idx[at:at + 30]
            texts = [t for i in part for t in gr_texts(rows[i])]
            s = relevance.similarities(topic, texts) or [0.0] * len(texts)
            for n, i in enumerate(part):
                out[i] = {"sent": s[3 * n], "title": s[3 * n + 1], "both": s[3 * n + 2]}
    return out


def gr_texts(r: Dict[str, Any]) -> List[str]:
    return [r["sent"], r["title"] or "", f"{r['title'] or ''}. {r['sent']}"]


def fit(rows: Sequence[Dict[str, Any]], feats: Dict[str, List[Dict[str, float]]]) -> Dict[str, Any]:
    """Weights in the shape gap_reader.read uses. feats: mode -> feature dicts."""
    from scipy.sparse import csr_matrix, hstack
    from sklearn.linear_model import LogisticRegression
    grams = [gr.ngrams(r["sent"]) for r in rows]
    topics: Dict[str, set] = defaultdict(set)
    docs: Dict[str, int] = defaultdict(int)
    for r, g in zip(rows, grams):
        for x in set(g):
            topics[x].add(r["topic"])
            docs[x] += 1
    vocab = sorted(x for x, t in topics.items() if len(t) >= MIN_TOPICS)
    col = {x: j for j, x in enumerate(vocab)}
    idf = {x: math.log((1 + len(rows)) / (1 + docs[x])) + 1 for x in vocab}
    ri, ci, vals = [], [], []
    for i, g in enumerate(grams):
        cnt: Dict[str, int] = defaultdict(int)
        for x in g:
            if x in col:
                cnt[x] += 1
        tf = {x: (1 + math.log(c)) * idf[x] for x, c in cnt.items()}
        norm = math.sqrt(sum(v * v for v in tf.values())) or 1.0
        for x, v in tf.items():
            ri.append(i); ci.append(col[x]); vals.append(v / norm)
    text = csr_matrix((vals, (ri, ci)), shape=(len(rows), len(vocab)))
    w: Dict[str, Any] = {"dense_weight": DENSE_WEIGHT, "n_train": len(rows),
                         "n_topics": len({r["topic"] for r in rows}), "idf": {k: round(v, 4) for k, v in idf.items()}}
    for mode, fs in feats.items():
        names = sorted(fs[0])
        X = np.array([[f[n] for n in names] for f in fs])
        mean, scale = X.mean(0), X.std(0)
        scale[scale < 1e-6] = 1.0
        full = hstack([csr_matrix((X - mean) / scale * DENSE_WEIGHT), text]).tocsr()
        heads = {}
        for h in gr.HEADS:
            y = np.array([target(r["label"], h) for r in rows])
            m = LogisticRegression(C=C, max_iter=3000).fit(full, y)
            co = m.coef_[0]
            heads[h] = {"bias": round(float(m.intercept_[0]), 4), "dense": [round(float(v), 4) for v in co[:len(names)]],
                        "grams": {x: round(float(v), 3) for x, v in zip(vocab, co[len(names):]) if abs(v) >= 0.02}}
        w[mode] = {"names": names, "mean": [round(float(v), 5) for v in mean], "scale": [round(float(v), 5) for v in scale],
                   "heads": heads}
    return w


def predict(w: Dict[str, Any], rows: Sequence[Dict[str, Any]], sims: Any) -> List[Dict[str, float]]:
    keep, gr._weights = gr._weights, w
    try:
        return [(gr.read([r], r["topic"], None if sims is None else [sims[i]]) or [{}])[0] for i, r in enumerate(rows)]
    finally:
        gr._weights = keep


def report(rows: Sequence[Dict[str, Any]], pred: Sequence[Dict[str, float]], name: str) -> None:
    from sklearn.metrics import roc_auc_score
    res = {h: round(roc_auc_score([target(r["label"], h) for r in rows], [p[h] for p in pred]), 3) for h in gr.HEADS}
    good = [r["label"][0] == "S" and all(target(r["label"], h) for h in ("alone", "on", "open")) for r in rows]
    res["good (specific, alone, on, open)"] = round(roc_auc_score(good, [p["value"] for p in pred]), 3)
    print(name, json.dumps(res))


def load(path: str) -> List[Dict[str, Any]]:
    with open(path, "r", encoding="utf-8") as fh:
        rows = [json.loads(ln) for ln in fh if ln.strip()]
    for r in rows:
        r["next_is_aim"] = gr.is_aim(r.get("next") or "")
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True, nargs="+")
    ap.add_argument("--test", default="")
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()
    rows = [r for p in a.data for r in load(p)]

    def feats_of(rs: Sequence[Dict[str, Any]]) -> tuple:
        s = similarities(rs)
        f = {"words": [gr.features(r, r["topic"]) for r in rs]}
        if s is not None:
            f["meaning"] = [gr.features(r, r["topic"], s[i]) for i, r in enumerate(rs)]
        return f, s
    feats, sims = feats_of(rows)
    if a.test:
        test = load(a.test)
        w, ts = fit(rows, feats), similarities(test)
        report(test, predict(w, test, None), "test, words  ")
        if ts is not None:
            report(test, predict(w, test, ts), "test, meaning")
    elif not a.write:
        from sklearn.model_selection import GroupKFold
        pred: Dict[str, List[Any]] = {m: [None] * len(rows) for m in feats}
        for tr, te in GroupKFold(10).split(rows, groups=[r["topic"] for r in rows]):
            w = fit([rows[i] for i in tr], {m: [f[i] for i in tr] for m, f in feats.items()})
            for m in feats:
                got = predict(w, [rows[i] for i in te], None if m == "words" else [sims[i] for i in te])
                for i, p in zip(te, got):
                    pred[m][i] = p
        for m in feats:
            report(rows, pred[m], f"held-out topics, {m}")
    if a.write:
        w = fit(rows, feats)
        if "meaning" not in w:
            print("no embedding model here: only the word weights were trained; nothing written")
            return 1
        with open(gr.WEIGHTS_FILE, "w", encoding="utf-8") as fh:
            json.dump(w, fh, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
        print("wrote", gr.WEIGHTS_FILE, os.path.getsize(gr.WEIGHTS_FILE), "bytes from", len(rows), "sentences")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
