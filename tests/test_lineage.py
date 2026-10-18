"""
lineage.py: operator + parents per idea, keep events, per-operator weights.
Every test uses a fresh SQLite file.
"""
from __future__ import annotations

import threading

import pytest

import lineage as lg
from novelty_swarm import SwarmCandidate


@pytest.fixture
def fresh_db(tmp_path):
    import db as _db
    orig = (_db._DB_PATH, _db._DB_DIR)
    _db._DB_PATH, _db._DB_DIR = str(tmp_path / "t.db"), str(tmp_path)
    _db._conn_local = threading.local()
    try:
        _db.init_db()
        _db.migrate_db()
        yield _db
    finally:
        _db._DB_PATH, _db._DB_DIR = orig
        _db._conn_local = threading.local()


def _c(title, skill, parents=(), **idea):
    return SwarmCandidate(idea={"title": title, **idea}, skill=skill, parents=list(parents))


def test_migration_creates_tables(fresh_db):
    conn = fresh_db._get_conn()
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"idea_lineage", "idea_lineage_events"} <= names
    fresh_db.migrate_db()        # idempotent


def test_operator_of_uses_repo_names():
    assert lg.operator_of(_c("a", "analogy")) == "analogy"
    assert lg.operator_of(_c("a", "contradiction")) == "contradiction"     # TRIZ skill
    assert lg.operator_of(_c("a", "crossover", ["x", "y"])) == "crossover"
    assert lg.operator_of(_c("a", "heretic", ["x"], mutation_operator="far_transfer")) == "mutate:far_transfer"
    stamped = {"title": "t", "execution_meta": {"swarm": {"skill": "inversion", "parents": []}}}
    assert lg.operator_of(stamped) == "inversion"
    assert lg.operator_of({"title": "t", "source_strategy": "M"}) == "analogy"   # skill code letter
    assert lg.operator_of({"title": "t"}) == lg.UNKNOWN
    ops = lg.known_operators()
    assert {"analogy", "contradiction", "crossover", "mutate:invert", "map_elites"} <= set(ops)


def test_record_run_and_lineage(fresh_db):
    cands = [
        _c("Child", "crossover", ["Mom", "Dad"]),
        _c("Mom", "analogy", methodology_type="empirical_study", novelty_level="moderate"),
        _c("Dad", "heretic"),
        _c("Grandchild", "analogy", ["Child"], mutation_operator="invert"),
    ]
    keys = lg.record_run(cands, run_id="r1", user_id=None)
    assert len(keys) == 4 and keys[0] == lg.idea_key("child", "r1")
    tree = lg.lineage(keys[3])
    assert tree["operator"] == "mutate:invert"
    child = tree["parents"][0]
    assert child["operator"] == "crossover"
    assert {p["operator"] for p in child["parents"]} == {"analogy", "heretic"}
    assert {p["cell"] for p in child["parents"]} == {"empirical_study/moderate", ""}
    rows = {r["title"]: r["generation"] for r in
            fresh_db._get_conn().execute("SELECT title, generation FROM idea_lineage")}
    assert rows == {"Child": 1, "Mom": 0, "Dad": 0, "Grandchild": 2}
    # re-recording updates, never duplicates
    lg.record_run(cands, run_id="r1")
    assert fresh_db._get_conn().execute("SELECT COUNT(*) FROM idea_lineage").fetchone()[0] == 4


def test_record_run_accepts_result_dicts(fresh_db):
    result = {"candidates": [_c("A", "analogy").to_dict(), _c("B", "crossover", ["A", "Z"]).to_dict()]}
    keys = lg.record_run(result, run_id="r2", user_id=None)
    assert len(keys) == 2
    assert lg.lineage(keys[1])["parents"][1]["operator"] == lg.UNKNOWN    # "Z" was never recorded
    assert lg.record_run([], run_id="r3") == []


def test_outcomes_dedupe_and_reject_unknown(fresh_db):
    k = lg.record_run([_c("A", "analogy")], run_id="r")[0]
    assert lg.record_outcome(k, "save", user_id=None)
    assert not lg.record_outcome(k, "save", user_id=None)        # same person, same action: once
    assert lg.record_outcome(k, "export")
    assert not lg.record_outcome(k, "explode")
    assert lg.record_outcome_by_title("a", "r", "share")
    assert fresh_db._get_conn().execute("SELECT COUNT(*) FROM idea_lineage_events").fetchone()[0] == 3


def _seed(n_runs=6):
    """analogy ideas get saved, heretic ideas get dismissed, inversion is ignored."""
    for r in range(n_runs):
        keys = lg.record_run([_c(f"an{r}", "analogy"), _c(f"he{r}", "heretic"), _c(f"in{r}", "inversion")],
                             run_id=f"run{r}")
        lg.record_outcome(keys[0], "save")
        lg.record_outcome(keys[1], "dismiss")


def test_calibration_weights(fresh_db):
    _seed()
    cal = lg.calibration()
    assert cal["analogy"]["kept"] == 6 and cal["analogy"]["ideas"] == 6
    w = lg.operator_weights(operators=["analogy", "brand_new"])
    assert w["analogy"] > 1.0 > w["inversion"] >= w["heretic"]
    assert cal["inversion"]["rate"] > cal["heretic"]["rate"]       # a dismissal counts against
    assert lg.MIN_WEIGHT <= w["heretic"] and w["analogy"] <= lg.MAX_WEIGHT
    assert w["brand_new"] == 1.0
    assert lg.selection_bonus("analogy", w) > 0 > lg.selection_bonus("heretic", w)
    assert abs(lg.selection_bonus("analogy", w)) <= 0.1 + 1e-9
    assert lg.selection_bonus("never_seen", w) == 0.0


def test_one_save_moves_little(fresh_db):
    keys = lg.record_run([_c("a", "analogy"), _c("b", "heretic")], run_id="r")
    lg.record_outcome(keys[0], "save")
    w = lg.operator_weights()
    assert w["analogy"] < 1.6          # prior keeps a single keep from maxing the weight


def test_parents_get_credit_for_kept_children(fresh_db):
    for r in range(4):
        keys = lg.record_run([_c(f"kid{r}", "crossover", [f"mom{r}", f"dad{r}"]),
                              _c(f"mom{r}", "analogy"), _c(f"dad{r}", "heretic"),
                              _c(f"x{r}", "inversion"), _c(f"y{r}", "extremum")], run_id=f"r{r}")
        lg.record_outcome(keys[0], "export")
    cal = lg.calibration()
    assert cal["analogy"]["kept"] == pytest.approx(4 * lg.PARENT_CREDIT)
    assert cal["analogy"]["weight"] > cal["inversion"]["weight"]
    assert cal["crossover"]["weight"] > cal["analogy"]["weight"]


def test_per_user_calibration_and_delete(fresh_db):
    uid = fresh_db.register_user("lin_user", "pw-123456!")
    k = lg.record_run([_c("mine", "analogy"), _c("other", "heretic")], run_id="u", user_id=uid)
    lg.record_outcome(k[0], "save", user_id=uid)
    lg.record_run([_c("anon", "heretic")], run_id="anon")
    assert set(lg.calibration(user_id=uid)) == {"analogy", "heretic"}
    assert lg.calibration(user_id=uid)["heretic"]["ideas"] == 1
    assert lg.calibration()["heretic"]["ideas"] == 2
    assert fresh_db.delete_user(uid, "pw-123456!")["ok"]
    assert lg.calibration(user_id=uid) == {}


def test_with_real_swarm_result(fresh_db, monkeypatch):
    """A demo-mode swarm run records cleanly and every operator is a known name."""
    import novelty_swarm as ns
    from novelty_swarm_ui import demo_client
    cfg = ns.SwarmConfig(skills=("analogy", "heretic", "contradiction"), n_per_skill=1, crossover_pairs=1,
                         judge=True, seed=1)
    res = ns.run_swarm("graph neural networks for chemistry", config=cfg, claude_client=demo_client())
    keys = lg.record_run(res, run_id="demo")
    assert len(keys) == len(res.candidates) > 0
    ops = {lg.operator_of(c) for c in res.candidates}
    assert ops <= set(lg.known_operators())
