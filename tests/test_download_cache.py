"""Exports must stay byte-identical across reruns so download links don't 404."""
import itertools
import re
from pathlib import Path

import download_cache as dc


def test_builds_once_per_result():
    state, counter = {}, itertools.count()
    build = lambda: f"generated {next(counter)}"  # changes every call, like a timestamp
    fp = dc.fingerprint("result-json", False)
    first = dc.cached(state, fp, "html", build)
    assert dc.cached(state, fp, "html", build) == first
    assert dc.cached(state, fp, "md", build) != first  # each kind has its own slot


def test_new_result_rebuilds_and_drops_old():
    state = {}
    dc.cached(state, dc.fingerprint("a"), "html", lambda: "A")
    assert dc.cached(state, dc.fingerprint("b"), "html", lambda: "B") == "B"
    assert list(state["_download_cache"]["items"]) == ["html"]


def test_failed_build_is_retried():
    state, calls = {}, []

    def boom():
        calls.append(1)
        raise RuntimeError("x")

    for _ in range(2):
        try:
            dc.cached(state, "fp", "docx", boom)
        except RuntimeError:
            pass
    assert len(calls) == 2


def test_fingerprint_depends_on_inputs():
    assert dc.fingerprint("a", True) != dc.fingerprint("a", False)
    assert dc.fingerprint("a", True) == dc.fingerprint("a", True)


def test_results_page_exports_use_cache():
    src = Path(__file__).resolve().parent.parent.joinpath("app.py").read_text(encoding="utf-8")
    for kind in ("docx", "ideas_pdf", "paper_pdf", "ideas_html", "ideas_md", "full_zip", "paper_html"):
        assert re.search(r'_dl_cache\.cached\([^)]*"%s"' % kind, src), kind


def test_streamlit_theme_sets_sidebar_text_color():
    # Streamlit 1.65 logs "Invalid color passed for textColor in theme.sidebar"
    # on every render when [theme.sidebar] textColor is left unset.
    import tomllib
    cfg = tomllib.loads(Path(__file__).resolve().parent.parent.joinpath(".streamlit/config.toml").read_text())
    assert cfg["theme"]["sidebar"]["textColor"].startswith("#")
