"""label_bench.py: does the novelty check catch ideas that are already published?

Round ten (docs/idea-engine/round10.md). Each probe below restates a
well-known published paper the way an agent tends to: a catchy title in
everyday words, with the real mechanism and hypothesis underneath. A correct
novelty check labels every probe Known or Adjacent. The bench runs each probe
through the free paper search twice, once with the single title query the
cards used up to round nine, and once with the three searches (title,
mechanism, hypothesis) round ten uses, and reports how many probes each
catches and how often the original paper itself comes back.

No AI calls and no API cost: labels are the lexical ones (idea_cards.lexical_label).
It needs the paper sites (arXiv, Semantic Scholar, OpenAlex, Crossref,
PubMed) to be reachable; with no network every label is Unchecked.

    python -m benchmarks.label_bench            # live sources, prints a table
    python -m benchmarks.label_bench --json out.json
"""
from __future__ import annotations

import argparse
import json
import re
import time
from typing import Any, Dict, List

PROBES: List[Dict[str, str]] = [
    {"target": "Attention is all you need",
     "title": "Dropping recurrence from machine translation",
     "mechanism": "Stacked multi-head self-attention layers with positional encodings replace recurrent and convolutional encoders",
     "hypothesis": "A transformer built only from attention beats LSTM encoder-decoders on WMT English-German translation BLEU"},
    {"target": "Highly accurate protein structure prediction with AlphaFold",
     "title": "Reading a protein's shape straight from its letters",
     "mechanism": "Attention over multiple sequence alignments and residue pair representations predicts atomic coordinates end to end",
     "hypothesis": "Deep learning predicts protein 3D structure from amino acid sequence at near-experimental accuracy in CASP14"},
    {"target": "BERT: Pre-training of deep bidirectional transformers for language understanding",
     "title": "Reading sentences both ways before learning a task",
     "mechanism": "Masked language model pre-training of a bidirectional transformer encoder, then fine-tuning on each task",
     "hypothesis": "Bidirectional pre-training improves GLUE and SQuAD question answering over left-to-right language models"},
    {"target": "Generative adversarial nets",
     "title": "Two networks that compete to make realistic pictures",
     "mechanism": "A generator and a discriminator trained together in a minimax game, adversarial training",
     "hypothesis": "Adversarial training of a generative model produces realistic samples without Markov chains"},
    {"target": "Dropout: a simple way to prevent neural networks from overfitting",
     "title": "Switching off random neurons so networks stop memorising",
     "mechanism": "Randomly dropping units and their connections during training prevents co-adaptation",
     "hypothesis": "Dropout reduces overfitting of deep neural networks on vision, speech and text benchmarks"},
    {"target": "Deep residual learning for image recognition",
     "title": "Shortcuts that let very deep image networks learn",
     "mechanism": "Residual learning with identity shortcut connections between stacked convolutional layers",
     "hypothesis": "Residual networks over 100 layers deep train well and win ImageNet image recognition"},
    {"target": "A programmable dual-RNA-guided DNA endonuclease in adaptive bacterial immunity",
     "title": "Cutting DNA wherever a short guide points",
     "mechanism": "The Cas9 endonuclease guided by dual crRNA tracrRNA cleaves complementary target DNA",
     "hypothesis": "CRISPR Cas9 can be programmed with a single guide RNA to cut any chosen DNA sequence"},
    {"target": "Communication-efficient learning of deep networks from decentralized data",
     "title": "Training phone keyboards without collecting anyone's typing",
     "mechanism": "Federated averaging of local model updates from many decentralized mobile devices",
     "hypothesis": "Federated learning trains deep networks on decentralized data with far fewer communication rounds"},
    {"target": "Efficient estimation of word representations in vector space",
     "title": "Learning what words mean from their neighbours",
     "mechanism": "Skip-gram and continuous bag-of-words models learn word vector representations from context",
     "hypothesis": "Word vectors from large text capture syntactic and semantic word similarity analogies"},
    {"target": "Dapagliflozin in patients with heart failure and reduced ejection fraction",
     "title": "A diabetes pill for weak hearts",
     "mechanism": "SGLT2 inhibitor dapagliflozin lowers worsening heart failure events",
     "hypothesis": "Dapagliflozin reduces cardiovascular death or worsening heart failure in patients with reduced ejection fraction, with or without diabetes"},
    {"target": "Metformin and reduced risk of cancer in diabetic patients",
     "title": "A cheap diabetes drug that may also prevent tumours",
     "mechanism": "Metformin use in type 2 diabetes associated with lower cancer incidence",
     "hypothesis": "Diabetic patients taking metformin have reduced risk of cancer compared with other treatments"},
    {"target": "Prototypical networks for few-shot learning",
     "title": "Recognising a new class from five examples",
     "mechanism": "Prototypical networks classify by distance to the mean embedding prototype of each class in a metric space",
     "hypothesis": "Class prototypes in a learned embedding give strong few-shot classification on Omniglot and miniImageNet"},
    {"target": "Denoising diffusion probabilistic models",
     "title": "Making pictures by slowly removing noise",
     "mechanism": "Denoising diffusion probabilistic model learns to reverse a Markov chain that adds Gaussian noise",
     "hypothesis": "Diffusion models trained with a denoising objective generate high quality image samples on CIFAR-10"},
    {"target": "Direct regeneration of degraded lithium-ion battery cathodes",
     "title": "Healing worn battery cathodes instead of melting them",
     "mechanism": "Hydrothermal relithiation directly regenerates spent NMC cathode material lithium deficiency",
     "hypothesis": "Direct regeneration restores capacity of degraded lithium-ion battery cathodes at lower energy than hydrometallurgy recycling"},
    {"target": "Semi-supervised classification with graph convolutional networks",
     "title": "Labelling a whole network from a few labelled nodes",
     "mechanism": "Graph convolutional network layer-wise propagation on a normalised adjacency matrix",
     "hypothesis": "Graph convolutional networks improve semi-supervised node classification on citation networks Cora and Citeseer"},
    {"target": "Language models are few-shot learners",
     "title": "One giant text model that learns tasks from a few examples in the prompt",
     "mechanism": "Scaling an autoregressive language model to 175 billion parameters enables in-context learning",
     "hypothesis": "GPT-3 performs few-shot learning from demonstrations in the prompt without gradient updates"},
]


def _found(target: str, papers: List[Dict[str, Any]]) -> bool:
    tw = set(re.findall(r"[a-z0-9]{3,}", target.lower()))
    for p in papers:
        pw = set(re.findall(r"[a-z0-9]{3,}", str(p.get("title") or "").lower()))
        if tw and len(tw & pw) >= max(2, int(0.7 * len(tw))):
            return True
    return False


def run(probes: List[Dict[str, str]] = PROBES, tool: Any = None) -> Dict[str, Any]:
    import idea_cards
    import literature
    tool = tool or literature.LiteratureTool(use_disk_cache=False)
    rows: List[Dict[str, Any]] = []
    t0 = time.time()
    for pr in probes:
        idea = {k: pr[k] for k in ("title", "mechanism", "hypothesis")}
        p1, s1 = tool.search_with_status(literature.idea_query(idea), limit=5, agent="bench")
        l1 = idea_cards.lexical_label(p1, s1)
        p3, s3 = idea_cards.search_idea(tool, idea, 3, limit=5, agent="bench")
        l3 = idea_cards.lexical_label(p3, s3)
        rows.append({"target": pr["target"], "title": pr["title"],
                     "one_search": l1["label"], "three_searches": l3["label"],
                     "target_found_1": _found(pr["target"], p1), "target_found_3": _found(pr["target"], p3),
                     "top_1": (p1[0]["title"] if p1 else ""), "top_3": (p3[0]["title"] if p3 else ""),
                     "sources": list(s3.get("answered") or [])})
    caught = lambda k: sum(1 for r in rows if r[k] in ("known", "adjacent"))  # noqa: E731
    checked = lambda k: sum(1 for r in rows if r[k] != "unchecked")           # noqa: E731
    return {"probes": len(rows), "seconds": round(time.time() - t0, 1),
            "checked_1": checked("one_search"), "checked_3": checked("three_searches"),
            "caught_1": caught("one_search"), "caught_3": caught("three_searches"),
            "called_new_1": sum(1 for r in rows if r["one_search"] == "new"),
            "called_new_3": sum(1 for r in rows if r["three_searches"] == "new"),
            "target_found_1": sum(1 for r in rows if r["target_found_1"]),
            "target_found_3": sum(1 for r in rows if r["target_found_3"]),
            "rows": rows}


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--json", help="also write the full result here")
    args = ap.parse_args(argv)
    out = run()
    n = out["probes"]
    print(f"{n} ideas that restate a published paper ({out['seconds']} s)")
    print(f"{'':28}{'1 search':>10}{'3 searches':>12}")
    for lbl, a, b in (("checked (a source answered)", "checked_1", "checked_3"),
                      ("caught (Known or Adjacent)", "caught_1", "caught_3"),
                      ("wrongly called New", "called_new_1", "called_new_3"),
                      ("original paper found", "target_found_1", "target_found_3")):
        print(f"{lbl:28}{out[a]:>10}{out[b]:>12}")
    for r in out["rows"]:
        print(f"  {r['one_search']:>9} -> {r['three_searches']:<9} {'✓' if r['target_found_3'] else '·'} {r['title'][:60]}")
    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump(out, fh, indent=2, ensure_ascii=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
