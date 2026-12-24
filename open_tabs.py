"""
open_tabs.py — draw only the tab the visitor is looking at.

st.tabs normally runs the code of every tab on every click. With
on_change="rerun" (Streamlit 1.55 and later) each tab knows whether it is
open, so the others can be skipped:

    tabs = make_tabs(["Ideas", "Papers"], key="_result_tabs")
    for _tab in open_tab(tabs[0]):      # was: with tabs[0]:
        ...                             # same body, same indentation

`for _tab in open_tab(t):` runs its body once, inside `t`, when the tab is
open, and not at all when it is closed. A `with` block cannot skip its body,
and `if t.open:` would re-indent thousands of lines, hence the loop.

Two things Streamlit would otherwise lose are kept:
  - what the visitor typed or chose in a tab that is now closed;
  - work a button started in a tab the visitor then left. Without this, the
    tab click would stop that work and throw its result away.

With an older Streamlit every tab is drawn every time, as before.

Public API:
    make_tabs(labels, key, signature=None) -> list of tab containers
    open_tab(tab) -> iterator that yields once, or not at all
"""
from __future__ import annotations

from contextlib import contextmanager
from typing import Any, Dict, Iterator, List, Optional, Sequence, Set

import streamlit as st

_STATE = "_open_tabs"
_TRIGGERS = ("trigger_value", "string_trigger_value", "chat_input_value")
# Widgets whose value a script may set again. Not buttons or uploads.
_KEEPABLE = ("bool_value", "string_value", "string_array_value", "double_value",
             "double_array_value", "int_value", "int_array_value")
_NOTE = "What you started here is still running. Open this tab again in a moment to see the result."


def make_tabs(labels: Sequence[str], key: str, data: Any = None, size: int = 0) -> List[Any]:
    """st.tabs whose tabs know if they are open. `data` is the object the tabs
    show and `size` how many items it has. A closed tab forgets its kept values
    when `data` becomes another object, and its sliders when `size` changes,
    since their limits can depend on it."""
    try:
        tabs = st.tabs(list(labels), on_change="rerun", key=key)
    except TypeError:                       # Streamlit before 1.55
        return list(st.tabs(list(labels)))
    for label, tab in zip(labels, tabs):
        tab._open_tabs_id = f"{key}/{label}"
        tab._open_tabs_data = (id(data) if data is not None else 0, size)
    return list(tabs)


def _memory(tab: Any) -> Optional[Dict[str, Any]]:
    """What is remembered about one tab for this visitor."""
    tab_id = getattr(tab, "_open_tabs_id", None)
    if tab_id is None:
        return None
    return st.session_state.setdefault(_STATE, {}).setdefault(
        tab_id, {"keys": set(), "sliders": set(), "values": {}, "away": False, "data": None, "busy": 0})


def open_tab(tab: Any) -> Iterator[Any]:
    """Yield once inside `tab` if it is open; yield nothing if it is closed."""
    mem = _memory(tab)
    if mem is None or getattr(tab, "open", None) is None:
        with tab:
            yield tab
        return
    if mem["away"]:
        _forget_stale(mem, tab._open_tabs_data)
        _hold_values(mem)
    if not tab.open:
        if not mem["away"]:
            mem["away"], mem["data"] = True, tab._open_tabs_data
            _hold_values(mem)
        tab.caption("Loading…")             # seen for a moment when it is opened
        return
    before = _widget_ids()
    with tab:
        if mem["busy"]:
            st.info(_NOTE)
        try:
            with _finish_started_work(mem):
                yield tab
        finally:
            _note_keys(mem, _widget_ids() - before)
    mem["away"] = False                     # not reached if the run was cut short
    mem["values"].clear()                   # the widgets hold their own values again


def _forget_stale(mem: Dict[str, Any], data: Any) -> None:
    if mem["data"] == data:
        return
    names = mem["sliders"] if mem["data"] and mem["data"][0] == data[0] else mem["keys"]
    for k in list(names):
        mem["values"].pop(k, None)
        mem["keys"].discard(k)
        mem["sliders"].discard(k)
        st.session_state.pop(k, None)
    mem["data"] = data


def _hold_values(mem: Dict[str, Any]) -> None:
    """Set the values of widgets that are not on the page again. Streamlit
    drops them otherwise, and this also makes the browser show them when the
    widget comes back. Our own copy covers a run that ended before the tabs."""
    for k in mem["keys"]:
        try:
            if k in st.session_state:
                mem["values"][k] = st.session_state[k]
            if k in mem["values"]:
                st.session_state[k] = mem["values"][k]
        except Exception:  # noqa: BLE001 - one lost value must not break the page
            pass


# ── Below: the few places that need Streamlit's own bookkeeping. Each one
#    falls back to "nothing kept" if a future version moves it. ───────────────

def _ctx() -> Any:
    try:
        from streamlit.runtime.scriptrunner import get_script_run_ctx
        return get_script_run_ctx(suppress_warning=True)
    except Exception:  # noqa: BLE001
        return None


def _widget_ids() -> Set[str]:
    ctx = _ctx()
    ids = getattr(getattr(ctx, "shared", ctx), "widget_ids_this_run", None) or ()   # .shared: from 1.6x on
    try:
        return set(ids.snapshot() if hasattr(ids, "snapshot") else ids)
    except Exception:  # noqa: BLE001
        return set()


def _note_keys(mem: Dict[str, Any], widget_ids: Set[str]) -> None:
    """Remember which of these widgets hold something the visitor changed."""
    try:
        state = _ctx().session_state._state
        meta = state._new_widget_state.widget_metadata
        key_of = state._key_id_mapper.id_key_mapping
        for wid in widget_ids:
            m, k = meta.get(wid), key_of.get(wid)
            if m is None or k is None or m.value_type not in _KEEPABLE:
                continue
            try:
                changed = state[k] != m.deserializer(None)
            except Exception:  # noqa: BLE001
                changed = True
            if changed:                     # an untouched widget keeps following its default
                mem["keys"].add(k)
                if m.value_type == "double_array_value":
                    mem["sliders"].add(k)
    except Exception:  # noqa: BLE001
        pass


def _button_pressed(ctx: Any) -> bool:
    try:
        ws = ctx.session_state._state._new_widget_state
        for wid in list(ws.states):
            m = ws.widget_metadata.get(wid)
            if m is not None and m.value_type in _TRIGGERS and ws.get(wid):
                return True
    except Exception:  # noqa: BLE001
        pass
    return False


@contextmanager
def _finish_started_work(mem: Dict[str, Any]) -> Iterator[None]:
    """While a pressed button's work runs, do not let a click elsewhere stop
    this run halfway. Before, changing tab never reached the server, so it
    could not cost anyone a result; it must not now. The run ends as soon as
    the tab's body is done."""
    ctx = _ctx()
    req = getattr(ctx, "script_requests", None)
    if (not hasattr(req, "on_scriptrunner_yield") or not hasattr(req, "request_rerun")
            or not _button_pressed(ctx)):
        yield
        return
    from streamlit.runtime.scriptrunner_utils.script_requests import ScriptRequestType
    real_yield, real_rerun = req.on_scriptrunner_yield, req.request_rerun
    released = False

    def on_yield() -> Any:
        r = real_yield()
        if r is not None and r.type == ScriptRequestType.STOP and not released:
            return None
        return r

    def request_rerun(*a: Any, **k: Any) -> Any:
        nonlocal released
        ok = real_rerun(*a, **k)
        if not ok:                          # st.rerun() after a stop: the work is done, end here
            released = True
        return ok

    try:
        req.on_scriptrunner_yield, req.request_rerun = on_yield, request_rerun
    except Exception:  # noqa: BLE001
        yield
        return
    mem["busy"] += 1
    try:
        yield
    finally:
        mem["busy"] -= 1
        for name in ("on_scriptrunner_yield", "request_rerun"):
            try:
                delattr(req, name)
            except AttributeError:
                pass
