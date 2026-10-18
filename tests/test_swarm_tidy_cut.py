"""Idea fields cut at a module's hard cap end cleanly instead of mid-word."""
from novelty_swarm import _as_dict, _tidy_cut


def test_cut_at_cap_ends_at_sentence():
    t = ("A full sentence here. " * 40)[:500]
    out = _tidy_cut(t)
    assert out.endswith("here. …") and len(out) <= 502


def test_cut_without_sentence_ends_at_word():
    out = _tidy_cut(("word " * 200)[:500].rstrip() + "x")  # 500 chars, mid-word
    assert out.endswith("…") and not out.endswith("x …")


def test_untouched_when_not_at_cap_or_complete():
    assert _tidy_cut("short text") == "short text"
    done = ("Ends cleanly. " * 50)[:499] + "."
    assert _tidy_cut(done) == done


def test_as_dict_tidies_text_fields_only():
    d = _as_dict({"title": ("t " * 300)[:500], "method": ("m " * 1200)[:2000]})
    assert d["method"].endswith("…")
    assert d["title"] == ("t " * 300)[:500]
