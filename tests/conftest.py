"""
Pytest fixtures + path wiring. Makes imports like `import production_optimization`
work regardless of where pytest is invoked from.
"""
import os
import sys
from pathlib import Path

# Ensure project root is importable.
_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

# Tests written for the old interface run it: the friendly interface
# (friendly_ui.py) is the default in the app, and its own tests switch it on.
os.environ.setdefault("IDEAGRAPH_UI", "classic")
# ...and with the options lab_hide.py hides, so their own tests still run them.
os.environ.setdefault("IDEAGRAPH_SHOW_HIDDEN", "1")

# Reset module-level singletons between tests so state doesn't leak.
import pytest


@pytest.fixture(autouse=True)
def _reset_singletons():
    """Clear global singletons between tests so bucket/cost/cb state is fresh."""
    try:
        import production_optimization as po
        po._SINGLETONS.clear()
    except Exception:
        pass
    yield
    try:
        import production_optimization as po
        po._SINGLETONS.clear()
    except Exception:
        pass


@pytest.fixture(autouse=True)
def _no_relevance_model(monkeypatch):
    """No test loads the embedding model by itself (it would reach for the
    network); a test that wants relevance by meaning installs a fake with
    relevance._set_backend."""
    monkeypatch.setenv("IDEAGRAPH_RELEVANCE_WARM", "0")
    import relevance
    relevance._set_backend(None)
    yield
    relevance._set_backend(None)


@pytest.fixture(autouse=True)
def _fresh_source_lanes():
    """Each test starts with empty per-source search lanes (tools/lanes.py):
    a slow fake source left running by one test must not make the next
    test's search refuse that source."""
    try:
        from tools import lanes
        lanes.reset()
    except Exception:
        pass
    yield


@pytest.fixture(autouse=True)
def _isolated_swarm_ledger(tmp_path, monkeypatch):
    """Swarm runs in tests must not write the real agent track record."""
    monkeypatch.setenv("IDEAGRAPH_SWARM_LEDGER", str(tmp_path / "swarm_ledger.json"))
    monkeypatch.setenv("IDEAGRAPH_SWARM_LEDGER_DEMO", str(tmp_path / "swarm_ledger_demo.json"))
    monkeypatch.setenv("IDEAGRAPH_PAPER_INDEX", str(tmp_path / "paper_index.jsonl"))
    # The literature tool never touches the network in tests unless a test
    # turns it on (with recorded fixtures), and never writes the real cache.
    monkeypatch.setenv("IDEAGRAPH_LIT_LIVE", "0")
    monkeypatch.setenv("IDEAGRAPH_LIT_CACHE_DIR", str(tmp_path / "lit_cache"))


@pytest.fixture(autouse=True)
def _pubmed_offline(monkeypatch):
    """PubMed joined the paper sources after many tests were written; those
    tests patch the other four adapters only. Keep PubMed off the network
    (answers 'network error') unless a test patches it itself."""
    try:
        from tools import pubmed as _pm
    except Exception:
        yield
        return

    def _no_network(*a, **k):
        raise ConnectionError("network disabled in tests")
    _pm.clear_cache()
    monkeypatch.setattr(_pm._SESSION, "get", _no_network)
    yield
    _pm.clear_cache()


@pytest.fixture(autouse=True, scope="session")
def _per_worker_db(tmp_path_factory):
    """Each test process gets its own database file. Tests used to write the
    real data/ideagraph.db (the file a local app uses), and parallel workers
    wiped each other's rows (tests/test_worker_db.py failed 2-7 of 27 under
    -n 4 on main and on this branch)."""
    import db
    wid = os.environ.get("PYTEST_XDIST_WORKER", "gw")
    db._DB_PATH = str(tmp_path_factory.mktemp("db_" + wid) / "ideagraph.db")
    if hasattr(db._conn_local, "wrapped"):
        del db._conn_local.wrapped
    db.init_db()
    yield
