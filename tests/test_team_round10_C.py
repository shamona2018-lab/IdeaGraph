"""Round 10, builder C: speed. No network, no model."""
import ast
import json
import os
import re
import sys
import threading
import time
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
APP = (ROOT / "app.py").read_text(encoding="utf-8")


# ── Only the open tab is drawn ───────────────────────────────────────────────

SCRIPT = f'''
import sys
sys.path.insert(0, {str(ROOT)!r})
import streamlit as st
from open_tabs import make_tabs, open_tab
drawn = st.session_state["drawn"] = []
data = st.session_state.get("data") or st.session_state.setdefault("data", [1])
a, b = make_tabs(["A", "B"], key="k", data=data, size=st.session_state.get("size", 1))
for _tab in open_tab(a):
    drawn.append("A")
    st.text_input("t", value="start", key="text")
    st.number_input("n", 1, 9, 3, key="num")
    st.slider("s", 1, st.session_state.get("top", 9), 1, key="sl")
    st.checkbox("c", key="chk")
    st.button("go", key="go")
for _tab in open_tab(b):
    drawn.append("B")
    st.write("bee")
'''


@pytest.fixture
def at():
    from streamlit.testing.v1 import AppTest
    return AppTest.from_string(SCRIPT, default_timeout=30).run()


def go(at, tab):
    at.session_state["k"] = tab
    at.run()
    assert not at.exception
    assert at.session_state["drawn"] == [tab]


def test_closed_tab_is_not_run(at):
    assert not at.exception
    assert at.session_state["drawn"] == ["A"]
    go(at, "B")


def test_values_survive_a_visit_to_another_tab(at):
    at.text_input(key="text").set_value("mine")
    at.number_input(key="num").set_value(7)
    at.slider(key="sl").set_value(5)
    at.checkbox(key="chk").set_value(True)
    at.run()
    go(at, "B")
    at.run()                                # more clicks while it is closed
    at.run()
    go(at, "A")
    assert at.text_input(key="text").value == "mine"
    assert at.number_input(key="num").value == 7
    assert at.slider(key="sl").value == 5
    assert at.checkbox(key="chk").value is True
    at.number_input(key="num").set_value(3).run()      # back to the default
    go(at, "B")
    go(at, "A")
    assert at.number_input(key="num").value == 3


def test_a_pressed_button_can_be_left_and_reopened(at):
    at.button(key="go").click().run()
    assert not at.exception
    go(at, "B")
    go(at, "A")


def test_other_data_starts_fresh_and_never_breaks_a_slider(at):
    at.text_input(key="text").set_value("mine")
    at.slider(key="sl").set_value(8)
    at.run()
    go(at, "B")
    at.session_state["size"], at.session_state["top"] = 2, 4     # fewer items: lower limit
    go(at, "A")
    assert at.slider(key="sl").value == 1
    assert at.text_input(key="text").value == "mine"
    go(at, "B")
    at.session_state["data"] = [2]                               # another result
    go(at, "A")
    assert at.text_input(key="text").value == "start"


def test_older_streamlit_draws_every_tab(monkeypatch):
    import streamlit as st
    import open_tabs
    calls = []

    class Tab:
        def __enter__(self): calls.append("in")
        def __exit__(self, *a): calls.append("out")

    def old_tabs(labels):
        return [Tab() for _ in labels]
    monkeypatch.setattr(st, "tabs", old_tabs)
    ran = [1 for t in open_tabs.make_tabs(["A", "B"], key="k") for _ in open_tabs.open_tab(t)]
    assert ran == [1, 1] and calls == ["in", "out"] * 2


def test_started_work_is_not_cut_by_a_click_elsewhere(monkeypatch):
    """A stop that a tab change caused waits for the body; Stop itself does not."""
    import types
    import open_tabs
    from streamlit.runtime.scriptrunner_utils.script_requests import ScriptRequests, ScriptRequestType, RerunData
    req = ScriptRequests()
    monkeypatch.setattr(open_tabs, "_ctx", lambda: types.SimpleNamespace(script_requests=req))
    monkeypatch.setattr(open_tabs, "_button_pressed", lambda ctx: True)
    monkeypatch.setattr(open_tabs, "_replaced", lambda ctx, job: True)    # a new run replaced this one
    mem = {"busy": 0}
    with open_tabs._finish_started_work(mem):
        assert mem["busy"] == 1
        req.request_stop()
        assert req.on_scriptrunner_yield() is None
        assert not req.request_rerun(RerunData())            # st.rerun() after the work
        assert req.on_scriptrunner_yield().type == ScriptRequestType.STOP
    assert mem["busy"] == 0
    assert req.on_scriptrunner_yield().type == ScriptRequestType.STOP
    monkeypatch.setattr(open_tabs, "_button_pressed", lambda ctx: False)
    with open_tabs._finish_started_work(mem):                 # nothing started: stop at once
        assert req.on_scriptrunner_yield().type == ScriptRequestType.STOP


def test_every_app_tab_uses_open_tab_and_shares_no_names():
    """A closed tab's code does not run, so no other code may need a name
    that only a tab's body creates."""
    assert not re.search(r"^\s*with (tab_\w+|hub_tabs\[\d+\])", APP, re.M)
    tree = ast.parse(APP)
    blocks = [(n.lineno, n.end_lineno) for n in ast.walk(tree) if isinstance(n, ast.For)
              and isinstance(n.iter, ast.Call) and getattr(n.iter.func, "id", "") == "open_tab"]
    assert len(blocks) == 37

    import dis
    import types
    stores, loads = {}, []

    def walk(code, top):
        for i in dis.get_instructions(code):
            line = i.positions.lineno if i.positions else None
            if line is None:
                continue
            if (top and i.opname == "STORE_NAME") or i.opname == "STORE_GLOBAL":
                stores.setdefault(i.argval, set()).add(line)
            elif i.opname in ("LOAD_NAME", "LOAD_GLOBAL"):
                loads.append((i.argval, line))
        for c in code.co_consts:
            if isinstance(c, types.CodeType):
                walk(c, False)
    walk(compile(APP, "app.py", "exec"), True)

    def block(line):
        return next((b for b in blocks if b[0] < line <= b[1]), None)
    leaks = [(name, line) for name, line in loads if name in stores
             and not any(block(s) in (None, block(line)) for s in stores[name])]
    assert leaks == []


# ── Settings ─────────────────────────────────────────────────────────────────

def test_magic_is_off_and_app_has_no_bare_expressions():
    conf = tomllib.loads((ROOT / ".streamlit" / "config.toml").read_text(encoding="utf-8"))
    assert conf["runner"]["magicEnabled"] is False
    tree = ast.parse(APP)
    funcs = {id(n.body[0]) for n in ast.walk(tree)
             if isinstance(n, (ast.FunctionDef, ast.ClassDef, ast.Module)) and n.body}
    bare = [n.lineno for n in ast.walk(tree) if isinstance(n, ast.Expr) and id(n) not in funcs
            and not isinstance(n.value, (ast.Call, ast.Await, ast.Yield, ast.YieldFrom))]
    assert bare == []


# ── Plan answers ─────────────────────────────────────────────────────────────

def test_plan_is_asked_once_per_run_and_changes_on_the_next(monkeypatch):
    import types
    from typing import Dict
    import billing
    a, b = APP.index("_PLAN_ANSWERS:"), APP.index("_PASS_OFFERS = ")
    calls, plan = [], {"free": False}

    def has_feature(uid, feature):
        calls.append((uid, feature))
        return plan["free"]
    monkeypatch.setattr(billing, "has_feature", has_feature)
    st = types.SimpleNamespace(session_state={"user_id": 1})

    def page_run():
        ns = {"st": st, "Dict": Dict}
        exec(APP[a:b], ns)
        return ns["_plan_allows"]
    f = page_run()
    assert [f("x"), f("x"), f("y")] == [False] * 3 and len(calls) == 2
    st.session_state["user_id"] = 2
    f("x")
    assert calls[-1] == (2, "x")
    plan["free"] = True                     # upgrade: the next page run sees it
    assert page_run()("x") is True


# ── Saved runs ───────────────────────────────────────────────────────────────

SAVED = f'''
import sys
sys.path.insert(0, {str(ROOT)!r})
import streamlit as st
import auth_ui
st.session_state["user_id"] = 1
auth_ui.show_saved_results_sidebar()
'''


def test_saved_runs_ten_then_more_and_search_covers_all(monkeypatch):
    import auth_ui
    import streamlit
    from streamlit.testing.v1 import AppTest
    rows = [dict(id=i, topic=f"topic {i}", coverage=.4, ideas_count=3, created_at="2026-01-01 10:00:00")
            for i in range(45)]
    monkeypatch.setattr(auth_ui, "st", streamlit)           # another test file may have left a stand-in
    monkeypatch.setattr(auth_ui.db, "get_user_results", lambda uid: rows)
    monkeypatch.setattr(auth_ui.db, "search_user_results", lambda uid, q: [r for r in rows if q in r["topic"]])
    at = AppTest.from_string(SAVED, default_timeout=30).run()

    def ids():
        return [int(b.key[5:]) for b in at.button if b.key.startswith("load_")]
    assert ids() == list(range(10))
    at.button(key="_results_show_more").click().run()
    assert ids() == list(range(30))
    at.button(key="_results_show_more").click().run()
    assert ids() == list(range(45))
    assert not [b for b in at.button if b.key == "_results_show_more"]
    at = AppTest.from_string(SAVED, default_timeout=30).run()
    at.text_input(key="_results_search_q").set_value("topic 44").run()
    assert ids() == [44]


# ── paper_index ──────────────────────────────────────────────────────────────

def test_remember_reads_the_file_only_when_it_changed(tmp_path, monkeypatch):
    import paper_index as pi
    p, reads, real = str(tmp_path / "idx.jsonl"), [], pi.load
    monkeypatch.setattr(pi, "load", lambda path=None: reads.append(1) or real(path))
    for i in range(20):
        assert pi.remember([{"title": f"zz paper {i}"}, {"title": f"ZZ paper {i}!"}], p) == 1
    assert pi.remember([{"title": "zz paper 3"}], p) == 0
    assert len(reads) == 1
    with open(p, "a", encoding="utf-8") as fh:              # another process adds one
        fh.write(json.dumps({"title": "zz from elsewhere"}) + "\n")
    assert pi.remember([{"title": "zz from elsewhere"}], p) == 0
    assert len(reads) == 2
    os.unlink(p)                                            # file removed: titles can be added again
    assert pi.remember([{"title": "zz paper 3"}], p) == 1


def test_a_failed_write_is_not_remembered_as_known(tmp_path, monkeypatch):
    import paper_index as pi
    p = str(tmp_path / "idx.jsonl")
    with monkeypatch.context() as m:
        m.setattr(pi.os, "makedirs", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
        assert pi.remember([{"title": "zz lost"}], p) == 0
    assert pi.remember([{"title": "zz lost"}], p) == 1


def test_remember_from_many_threads(tmp_path):
    import paper_index as pi
    p = str(tmp_path / "idx.jsonl")
    ts = [threading.Thread(target=lambda: [pi.remember([{"title": f"zz shared {i}"}], p) for i in range(30)])
          for _ in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    titles = [json.loads(x)["title"] for x in Path(p).read_text(encoding="utf-8").splitlines()]
    assert sorted(titles) == sorted(f"zz shared {i}" for i in range(30))


# ── literature cache ─────────────────────────────────────────────────────────

def test_expired_cache_files_go_and_nothing_else(tmp_path, monkeypatch):
    import literature as lit
    monkeypatch.setenv("IDEAGRAPH_LIT_CACHE_DIR", str(tmp_path))
    monkeypatch.setenv("IDEAGRAPH_LIT_CACHE_TTL_H", "2")
    old, new = time.time() - 3 * 3600, time.time() - 3600
    names = {"a" * 40 + ".json": old, "b" * 40 + ".json": new, "c" * 40 + ".json.77.tmp": old,
             "notes.json": old, "a" * 40 + ".txt": old, "d" * 39 + ".json": old}
    for n, t in names.items():
        (tmp_path / n).write_text("{}")
        os.utime(tmp_path / n, (t, t))
    tool = lit.LiteratureTool(live=False)
    lit._last_sweep.clear()
    tool._disk_put("e" * 40, "q", [{"title": "t"}])
    left = {f.name for f in tmp_path.iterdir()}
    assert left == {"b" * 40 + ".json", "notes.json", "a" * 40 + ".txt", "d" * 39 + ".json", "e" * 40 + ".json"}
    n = "f" * 40 + ".json"                                  # not again so soon
    (tmp_path / n).write_text("{}")
    os.utime(tmp_path / n, (old, old))
    tool._disk_put("e" * 40, "q", [{"title": "t"}])
    assert (tmp_path / n).exists()


def test_one_sweep_is_bounded(tmp_path, monkeypatch):
    import literature as lit
    monkeypatch.setenv("IDEAGRAPH_LIT_CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(lit, "SWEEP_MAX_FILES", 5)
    for i in range(12):
        p = tmp_path / f"{i:040x}.json"
        p.write_text("{}")
        os.utime(p, (1, 1))
    assert [lit.sweep_cache(), lit.sweep_cache(), lit.sweep_cache()] == [5, 5, 2]
