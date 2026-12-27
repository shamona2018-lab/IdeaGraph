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
    tab click would stop that work and throw its result away. Stop, or a click
    on anything else, still ends it, and two such jobs never run together.

With an older Streamlit every tab is drawn every time, as before.

Public API:
    make_tabs(labels, key, signature=None) -> list of tab containers
    open_tab(tab) -> iterator that yields once, or not at all
"""
from __future__ import annotations

import threading
import time
from contextlib import contextmanager
from typing import Any, Dict, Iterator, List, Optional, Sequence, Set

import streamlit as st

_STATE = "_open_tabs"
_TRIGGERS = ("trigger_value", "string_trigger_value", "chat_input_value")
# Widgets whose value a script may set again. Not buttons or uploads.
_KEEPABLE = ("bool_value", "string_value", "string_array_value", "double_value",
             "double_array_value", "int_value", "int_array_value")
_JOBS = "_open_tabs_jobs"
_TAB_KEYS: Set[str] = set()
_CAUSE_WAIT_S = 0.5             # how long a stop waits to learn if a new run caused it
_END_WAIT_S = 20.0              # how long new work waits for stopped work to end
_RESULT_WAIT_S = 1800.0         # how long a second press waits for the result
_NOTE = "What you started here is still running. Open this tab again in a moment to see the result."
_NOTE_AR = "ما بدأته هنا ما زال يعمل. افتح هذا التبويب مرة أخرى بعد لحظات لترى النتيجة."
_ENDING = "The work you started before is still stopping. Press the button again in a moment."
_ENDING_AR = "العمل الذي بدأته سابقًا لم يتوقف بعد. اضغط الزر مرة أخرى بعد لحظات."


class HiddenTab:
    """Stands in for a tab that is hidden (ui_flags): open_tab never enters it."""
    hidden = True
    open = False


def make_tabs(labels: Sequence[str], key: str, data: Any = None, size: int = 0,
              shown: Optional[Sequence[str]] = None, hide: Optional[Set[str]] = None) -> List[Any]:
    """st.tabs whose tabs know if they are open. `data` is the object the tabs
    show and `size` how many items it has. A closed tab forgets its kept values
    when `data` becomes another object, and its sliders when `size` changes,
    since their limits can depend on it. `labels` name the tabs; `shown` is
    what the visitor reads, in any language. Streamlit remembers the open tab
    by the text shown, so a change of language carries it over here. Labels
    in `hide` get a HiddenTab and no tab on screen."""
    if hide:
        keep = [i for i, lab in enumerate(labels) if lab not in hide]
        if not keep:
            return [HiddenTab() for _ in labels]
        sub = make_tabs([labels[i] for i in keep], key, data, size,
                        [list(shown or labels)[i] for i in keep])
        it = iter(sub)
        return [next(it) if i in keep else HiddenTab() for i in range(len(labels))]
    shown = list(shown or labels)
    before, st.session_state[f"{key}_shown"] = st.session_state.get(f"{key}_shown"), shown
    if before and before != shown and len(before) == len(shown) and st.session_state.get(key) in before:
        st.session_state[key] = shown[before.index(st.session_state[key])]
    try:
        tabs = st.tabs(shown, on_change="rerun", key=key)
    except TypeError:                       # Streamlit before 1.55
        return list(st.tabs(shown))
    _TAB_KEYS.add(key)
    for job in _others_jobs():
        _look(job, getattr(_ctx(), "script_requests", None))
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
    if isinstance(tab, HiddenTab):
        return
    mem = _memory(tab)
    if mem is None or getattr(tab, "open", None) is None:
        with tab:
            yield tab
        return
    if mem["away"]:
        _forget_stale(mem, tab._open_tabs_data)
        _hold_values(mem)
    if not tab.open:
        _leave(mem, tab)
        tab.caption(_say("Loading…", "جارٍ التحميل…"))             # seen for a moment when it is opened
        return
    if _blocked_by_earlier_work(mem, tab):
        return
    before = _widget_ids()
    with tab:
        if mem["busy"] and any(not j["stop"] for j in _others_jobs()):
            st.info(_say(_NOTE, _NOTE_AR))
        try:
            with _finish_started_work(mem):
                yield tab
        finally:
            _note_keys(mem, _widget_ids() - before)
    mem["away"] = False                     # not reached if the run was cut short
    mem["values"].clear()                   # the widgets hold their own values again


def _say(en: str, ar: str) -> str:
    return ar if st.session_state.get("_ui_lang") == "ar" else en


def _leave(mem: Dict[str, Any], tab: Any) -> None:
    if not mem["away"]:
        mem["away"], mem["data"] = True, tab._open_tabs_data
        _hold_values(mem)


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
        # What the browser sent with this run. Streamlit's own table can still
        # hold the press of an earlier run that has not finished.
        sent = _sent(ctx.script_requests)
        if sent:
            return bool(_pressed(sent))
        ws = ctx.session_state._state._new_widget_state
        for wid in list(ws.states):
            m = ws.widget_metadata.get(wid)
            if m is not None and m.value_type in _TRIGGERS and ws.get(wid):
                return True
    except Exception:  # noqa: BLE001
        pass
    return False


def _sent(req: Any) -> Dict[str, Any]:
    """{widget id: (kind, value)} the browser sent with the run `req` belongs to."""
    try:
        # an unset trigger is no press; the browser rarely sends one
        return {w.id: (w.WhichOneof("value"), w.SerializeToString()) for w in req._rerun_data.widget_states.widgets
                if w.WhichOneof("value") != "trigger_value" or w.trigger_value}
    except Exception:  # noqa: BLE001
        return {}


def _pressed(sent: Dict[str, Any]) -> Set[str]:
    return {i for i, (kind, _) in sent.items() if kind in _TRIGGERS or kind == "json_trigger_value"}


def _cause(job: Dict[str, Any], new: Dict[str, Any]) -> str:
    """What the visitor did since `job` last looked: "tab" (only opened another
    tab, or nothing), "again" (pressed the button that is already working,
    nothing else) or "other"."""
    old, press = job["sent"], _pressed(new)
    tabs, other, first_seen = False, False, False
    for i, v in new.items():
        if i in press or old.get(i) == v:
            continue
        if i.startswith("$$ID-") and i.split("-", 2)[-1] in _TAB_KEYS:
            tabs = True
        elif i in old:
            other = True
        else:                               # new on the page: with a tab change it only reports its default
            first_seen = True
    if other or (first_seen and not tabs and not press):
        return "other"
    if not press:
        return "tab"
    same = all(new[i][0] == "trigger_value" and i in job["pressed"] for i in press)
    return "again" if same else "other"


def _look(job: Dict[str, Any], req: Any) -> None:
    """Let `job` take note of a run that came after it."""
    with job["lock"]:
        if req is None or req is job["last"] or req is job["req"]:
            return
        now = _sent(req)
        job["stop"] = job["stop"] or _cause(job, now) == "other"
        job["sent"], job["last"] = now, req


def _replaced(ctx: Any, job: Dict[str, Any]) -> bool:
    """Did a new run replace the one `job` works in? If not, Stop was pressed
    or the visitor left. Takes note of that run."""
    try:
        from streamlit.runtime import get_instance
        info = get_instance()._session_mgr.get_session_info(ctx.session_id)
        end = time.monotonic() + _CAUSE_WAIT_S
        while True:
            # The session's runner is still ours after Stop, and none when the
            # run that replaced us has ended (make_tabs noted that one).
            runner = getattr(info.session, "_scriptrunner", None)
            req = getattr(runner, "_requests", None)
            if req is not None and req is not job["req"]:
                _look(job, req)
                return True
            if runner is None and job["last"] is not None:
                return True
            if time.monotonic() >= end:
                return False
            time.sleep(0.01)
    except Exception:  # noqa: BLE001 - cannot tell: stop, as Streamlit does
        return False


def _others_jobs() -> List[Dict[str, Any]]:
    """Work that earlier runs of this visitor started and that still runs."""
    me = threading.get_ident()
    return [j for j in list(st.session_state.get(_JOBS) or []) if j["thread"] != me]


def _wait_for(jobs: List[Dict[str, Any]], ctx: Any, seconds: float) -> bool:
    """Wait until `jobs` have ended. False when the time is up or this run is
    stopped itself; the Stop button then stops the jobs too."""
    req, end = getattr(ctx, "script_requests", None), time.monotonic() + seconds
    while not all(j["done"].wait(0.05) for j in jobs):
        if getattr(getattr(req, "_state", None), "name", "") == "STOP":
            if not _replaced(ctx, {"req": req, "last": None, "sent": {}, "pressed": set(), "stop": False,
                                   "lock": threading.Lock()}):
                for j in jobs:
                    j["stop"] = True
            return False
        if time.monotonic() >= end:
            return False
    return True


def _blocked_by_earlier_work(mem: Dict[str, Any], tab: Any) -> bool:
    """Before a tab's body runs with a button pressed: never beside work an
    earlier press started. The same button again waits for that work and then
    shows its result; any other button waits until that work has stopped."""
    jobs, ctx = _others_jobs(), _ctx()
    if not jobs or not _button_pressed(ctx):
        return False
    sent = _sent(getattr(ctx, "script_requests", None))
    again = [j for j in jobs if not j["stop"] and _cause(j, sent) == "again"]
    if not again:
        for j in jobs:
            j["stop"] = True
        if _wait_for(jobs, ctx, _END_WAIT_S):
            return False
    _leave(mem, tab)                        # the body is not drawn: keep what was typed in it
    tab.info(_say(_NOTE, _NOTE_AR) if again else _say(_ENDING, _ENDING_AR))
    if again and _wait_for(again, ctx, _RESULT_WAIT_S):
        st.rerun()                          # clears the second press and draws the result
    return True


@contextmanager
def _finish_started_work(mem: Dict[str, Any]) -> Iterator[None]:
    """While a pressed button's work runs, opening another tab does not stop
    this run halfway. Before, changing tab never reached the server, so it
    could not cost anyone a result; it must not now. Stop and every other
    click end the work, as in any Streamlit app. The run ends as soon as the
    tab's body is done."""
    ctx = _ctx()
    req = getattr(ctx, "script_requests", None)
    if (not hasattr(req, "on_scriptrunner_yield") or not hasattr(req, "request_rerun")
            or not _button_pressed(ctx) or "on_scriptrunner_yield" in vars(req)):    # a tab inside a tab
        yield
        return
    from streamlit.runtime.scriptrunner_utils.script_requests import ScriptRequestType
    real_yield, real_rerun = req.on_scriptrunner_yield, req.request_rerun
    released, sent = False, _sent(req)
    job = {"thread": threading.get_ident(), "sent": sent, "pressed": _pressed(sent), "stop": False,
           "req": req, "last": None, "lock": threading.Lock(), "done": threading.Event()}

    def goes_on() -> bool:
        """Was this run stopped only because the visitor opened another tab?"""
        if not job["stop"] and not _replaced(ctx, job):
            job["stop"] = True
        return not job["stop"]

    def on_yield() -> Any:
        r = real_yield()
        if r is not None and r.type == ScriptRequestType.STOP and not released and goes_on():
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
    jobs = st.session_state.setdefault(_JOBS, [])
    jobs.append(job)
    mem["busy"] += 1
    try:
        yield
    finally:
        mem["busy"] -= 1
        jobs.remove(job)
        job["done"].set()
        for name in ("on_scriptrunner_yield", "request_rerun"):
            try:
                delattr(req, name)
            except AttributeError:
                pass
