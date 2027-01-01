"""The friendly interface: one path (Ask > Gaps > Idea), plus My ideas and Lab.

Switch (one place, see is_on):
- IDEAGRAPH_UI=classic in the environment makes the old interface the default;
  anything else (or unset) makes this one the default.
- ?ui=classic or ?ui=friendly in the address changes it for this browser tab.
The old interface stays whole behind the switch; Lab opens it.

This module changes how results look and where things sit. It computes
nothing new: gaps and ideas come from gap_flow.find_gaps_and_titles (the same
call the old gap panel makes), extra ideas from gap_flow.model_titles and
gap_flow.check_title, labels from friendly_label (which only reads checks).
"""
from __future__ import annotations

import datetime as _dt
import html
import os
import re
import threading
import time
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

import friendly_label as fl

SWITCH_ENV = "IDEAGRAPH_UI"
_MODE = "_fui_mode"
ROUTE, TOPIC, RESULT, GAP, IDEA_I, OPENED = "_fui_route", "_fui_topic", "_fui_result", "_fui_gap", "_fui_idea", "_fui_open"
EXAMPLES = ("Early wildfire detection from satellite images",
            "Detecting fake product reviews",
            "Keeping open-source maintainers going")
MAX_TOPIC = 300

# ── switch ───────────────────────────────────────────────────────────────────


def is_on(st: Any) -> bool:
    """True when this tab shows the friendly interface."""
    try:
        q = str(st.query_params.get("ui") or "").strip().lower()
    except Exception:  # noqa: BLE001
        q = ""
    if q in ("classic", "friendly"):
        st.session_state[_MODE] = q
    mode = st.session_state.get(_MODE) or (os.getenv(SWITCH_ENV) or "friendly").strip().lower()
    return mode != "classic"


def open_classic(st: Any) -> None:
    st.session_state[_MODE] = "classic"
    try:
        st.query_params["ui"] = "classic"
    except Exception:  # noqa: BLE001
        pass
    st.rerun()


# ── look (theme first: .streamlit/config.toml; only the stamp and slip here) ──

CSS = """<style>
.fui-brand{font-family:'Source Serif 4',Georgia,serif;font-size:1.45rem;font-weight:700;color:#1F2430;line-height:2.4rem}
.fui-stamp{display:inline-flex;white-space:nowrap;align-items:center;gap:.5rem;padding:.3rem .8rem .3rem .6rem;font-weight:700;
  font-size:.9rem;letter-spacing:.04em;border:2px solid currentColor;background:#fff}
.fui-new{color:#1D4ED8;border-radius:999px}
.fui-taken{color:#9A3412;border-radius:4px}
.fui-cannot{color:#4B5563;border-radius:4px;border-style:dashed}
.fui-quote{font-family:'Source Serif 4',Georgia,serif;font-size:1.25rem;line-height:1.5;color:#1F2430;margin:0}
.fui-foot{font-family:'Source Serif 4',Georgia,serif;font-style:italic;color:#3A4050;border-top:1px solid #EEEAE0;
  padding-top:.7rem;margin-top:.2rem}
.fui-muted{color:#4A5060;font-size:.88rem}
.fui-nums{display:grid;grid-template-columns:repeat(auto-fit,minmax(11rem,1fr));gap:.8rem;background:#EAF0FF;
  border-radius:8px;padding:.9rem 1rem;margin:.3rem 0}
.fui-nums dt{font-size:.78rem;font-weight:600;color:#1E3A8A}.fui-nums dd{margin:0;font-weight:700;color:#1F2430}
.fui-reason{background:#F1F2F4;border-radius:6px;padding:.6rem .8rem;color:#1F2430}
.fui-reason.taken{background:#FDF0E8;color:#3A2418}
.fui-slip{font-family:'IBM Plex Mono',ui-monospace,Menlo,Consolas,monospace;font-size:.86rem;line-height:1.55;
  background:#FFFEFA;border-top:2px dashed #8A8F9C;border-bottom:2px dashed #8A8F9C;margin:.4rem 0;padding:0;list-style:none}
.fui-slip li{padding:.55rem 0;border-bottom:1px dashed #CFC9BA;overflow-wrap:anywhere}
.fui-slip li:last-child{border-bottom:none}
.fui-crumb{font-size:.9rem;color:#4A5060}
.fui-crumb b{color:#0F5E59}
.skip-to-content{position:absolute;top:-100px;left:0;background:#1F2430;color:#fff;padding:12px 20px;z-index:10000}
.skip-to-content:focus{top:0}
h1,h2,h3{font-family:'Source Serif 4',Georgia,serif !important}
</style>"""

_FONTS = ('<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;600'
          '&family=Source+Serif+4:ital,wght@0,600;0,700;1,400&display=swap">')

_ICON = {
    fl.NEW: '<svg width="13" height="13" viewBox="0 0 14 14" aria-hidden="true"><circle cx="7" cy="7" r="6.5" fill="currentColor"/></svg>',
    fl.TAKEN: '<svg width="13" height="13" viewBox="0 0 14 14" aria-hidden="true"><rect x="1" y="1" width="12" height="12" fill="currentColor"/></svg>',
    fl.CANNOT: '<svg width="13" height="13" viewBox="0 0 14 14" aria-hidden="true"><path d="M7 1 L13 7 L7 13 L1 7 Z" fill="none" stroke="currentColor" stroke-width="2"/></svg>',
}
_CLS = {fl.NEW: "fui-new", fl.TAKEN: "fui-taken", fl.CANNOT: "fui-cannot"}


def esc(s: Any) -> str:
    return html.escape(str(s or ""), quote=True)


def stamp_html(label: str) -> str:
    if label not in _CLS:
        return ""
    return f'<span class="fui-stamp {_CLS[label]}">{_ICON[label]}{esc(label.upper())}</span>'


def _style(st: Any) -> None:
    st.markdown(_FONTS + CSS, unsafe_allow_html=True)


# ── background work: a slow run goes on when the user leaves the page ────────

_JOBS: Dict[str, "Job"] = {}
_LOCK = threading.Lock()


class Job:
    def __init__(self, key: str, kind: str):
        self.key, self.kind = key, kind
        self.started = time.time()
        self.papers: List[Dict[str, Any]] = []
        self.gaps: List[Dict[str, Any]] = []
        self.titles: List[Dict[str, Any]] = []
        self.result: Optional[Dict[str, Any]] = None
        self.error = ""
        self.done = threading.Event()


def _norm(topic: str) -> str:
    return re.sub(r"\s+", " ", str(topic or "")).strip().lower()


def _uid(st: Any) -> Optional[int]:
    try:
        u = st.session_state.get("user_id")
        return int(u) if u else None
    except (TypeError, ValueError):
        return None


def _client() -> Any:
    import gap_flow_ui
    return gap_flow_ui._client()


def _tool() -> Any:
    import literature
    return literature.LiteratureTool(None, web_budget=0, per_source=8)


def gap_job(st: Any, topic: str, start: bool = True) -> Optional[Job]:
    """The running or finished gap search for this user and topic."""
    key = f"gaps|{_uid(st)}|{_norm(topic)}"
    with _LOCK:
        job = _JOBS.get(key)
        if job is not None and not (job.done.is_set() and job.error):
            return job
        if not start:
            return job
        job = _JOBS[key] = Job(key, "gaps")
    client = _client()
    uid = _uid(st)

    def on_event(kind: str, payload: Any) -> None:
        if kind == "papers":
            job.papers = list(payload or [])
        elif kind == "gaps":
            job.gaps = list(payload or [])
        elif kind == "titles":
            job.titles = list(payload or [])

    def run() -> None:
        try:
            import gap_flow
            import gap_flow_ui
            res = gap_flow.find_gaps_and_titles(topic, tool=_tool(), client=client, on_event=on_event,
                                                use_cache=True)
            job.result = res
            if uid:   # saved by itself, even when nobody is looking
                gap_flow_ui.save_run(SimpleNamespace(session_state={"user_id": uid}), res)
        except Exception as e:  # noqa: BLE001
            job.error = type(e).__name__
        finally:
            job.done.set()

    threading.Thread(target=run, name="friendly-gaps", daemon=True).start()
    return job


def more_job(st: Any, topic: str, gi: int, gap: Dict[str, Any], papers: List[Dict[str, Any]],
             start: bool = False, taken: Optional[List[str]] = None) -> Optional[Job]:
    """Another idea for one gap: the same two calls the gap search makes
    (gap_flow.model_titles, then gap_flow.check_title for each title)."""
    key = f"more|{_uid(st)}|{_norm(topic)}|{gi}"
    with _LOCK:
        job = _JOBS.get(key)
        if not start:
            return job
        if job is not None and not job.done.is_set():
            return job
        old = list(job.titles) if job is not None else []
        job = _JOBS[key] = Job(key, "more")
        job.titles = old
    client = _client()
    seen = {_norm(t) for t in (taken or [])} | {_norm(t.get("title")) for t in old}

    def run() -> None:
        try:
            import gap_flow
            tool = _tool()
            for title in gap_flow.model_titles(gap, topic, client, 2):
                if _norm(title) in seen:
                    continue
                seen.add(_norm(title))
                t = {"title": title, "gap_index": gi, "gap": gap.get("statement"), "label": "checking"}
                t.update(gap_flow.check_title(tool, title, topic, pool=papers))
                job.titles.append(t)
        except Exception as e:  # noqa: BLE001
            job.error = type(e).__name__
        finally:
            job.done.set()

    threading.Thread(target=run, name="friendly-more", daemon=True).start()
    return job


# ── navigation ───────────────────────────────────────────────────────────────


def go(st: Any, route: str, **state: Any) -> None:
    st.session_state[ROUTE] = route
    for k, v in state.items():
        st.session_state[k] = v
    st.rerun()


def start_topic(st: Any, topic: str) -> None:
    topic = re.sub(r"\s+", " ", str(topic or "")).strip()[:MAX_TOPIC]
    if not topic:
        st.session_state["_fui_err"] = "Type a topic first. Three or more words work best."
        return
    import gap_flow
    import gap_flow_ui
    st.session_state.pop("_fui_err", None)
    if gap_job(st, topic, start=False) is None and not gap_flow.has_cached(topic, _client()) \
            and not gap_flow_ui._allow(st):
        st.session_state["_fui_err"] = (f"You started {gap_flow_ui.runs_per_hour()} searches this hour. "
                                        "Wait a few minutes, then try again.")
        return
    gap_job(st, topic)
    go(st, "gaps", **{TOPIC: topic, RESULT: None, GAP: None, IDEA_I: 0})


def _result(st: Any) -> Optional[Dict[str, Any]]:
    """The finished result for the current topic, or None while it runs."""
    res = st.session_state.get(RESULT)
    if isinstance(res, dict):
        return res
    topic = st.session_state.get(TOPIC) or ""
    job = gap_job(st, topic, start=False)
    if job is not None and job.done.is_set() and job.result is not None:
        st.session_state[RESULT] = job.result
        return job.result
    return None


# ── top line ─────────────────────────────────────────────────────────────────


def _logout(st: Any) -> None:
    import auth_ui
    auth_ui._clear_remember_token()
    auth_ui._clear_session_recovery_token()
    ss = st.session_state
    ss.logged_in, ss.user_id, ss.username = False, None, None
    ss["_show_account_page"] = False
    for k in (ROUTE, TOPIC, RESULT, GAP, IDEA_I, OPENED, "_swarm_result"):
        ss.pop(k, None)
    st.rerun()


def top_line(st: Any, signed_in: bool = True) -> None:
    ss = st.session_state
    route = ss.get(ROUTE, "ask")
    with st.container(horizontal=True, vertical_alignment="center", gap="small"):
        st.markdown('<div class="fui-brand">IdeaGraph</div>', unsafe_allow_html=True)
        if signed_in:
            st.space("stretch")
            if st.button("My ideas", type="tertiary", key="fui_nav_mine"):
                go(st, "mine", **{OPENED: None})
            if st.button("Lab", type="tertiary", key="fui_nav_lab"):
                go(st, "lab")
            with st.popover(str(ss.get("username") or "Account")[:1].upper() or "A", help="Account menu"):
                if st.button("Manage account", key="fui_acct", width="stretch"):
                    ss["_show_account_page"] = True
                    st.rerun()
                if st.button("Log out", key="fui_logout", width="stretch"):
                    _logout(st)
    if signed_in and route in ("ask", "gaps", "idea"):
        _crumbs(st, route)


def _crumbs(st: Any, route: str) -> None:
    """Topic > Gap > Idea: where the user is. Earlier steps go back."""
    ss = st.session_state
    topic = ss.get(TOPIC) or ""
    res = ss.get(RESULT) or {}
    gi = ss.get(GAP)
    gap = (res.get("gaps") or [])[gi] if isinstance(gi, int) and gi < len(res.get("gaps") or []) else None
    with st.container(horizontal=True, vertical_alignment="center", gap="small"):
        if route == "ask" or not topic:
            st.markdown('<span class="fui-crumb"><b>Topic</b> › Gap › Idea</span>', unsafe_allow_html=True)
            return
        if st.button(f"Topic: {topic[:40]}", type="tertiary", key="fui_crumb_topic", help="Back to a new topic"):
            go(st, "ask")
        st.markdown('<span class="fui-crumb" aria-hidden="true">›</span>', unsafe_allow_html=True)
        if route == "gaps":
            st.markdown('<span class="fui-crumb"><b>Gap</b> › Idea</span>', unsafe_allow_html=True)
            return
        if st.button("Gap: " + (str((gap or {}).get("statement") or "")[:36] + "…"), type="tertiary",
                     key="fui_crumb_gap", help="Back to the gaps"):
            go(st, "gaps")
        st.markdown('<span class="fui-crumb">› <b>Idea</b></span>', unsafe_allow_html=True)


# ── 1. Ask ───────────────────────────────────────────────────────────────────


def ask_screen(st: Any, signed_in: bool = True) -> None:
    _, mid, _ = st.columns([1, 6, 1])
    with mid:
        st.title("What do you want to research?", anchor=False)
        st.markdown("Type a topic. We read real papers and find the gaps their authors name.")
        with st.form("fui_ask", border=False, enter_to_submit=True):
            topic = st.text_input("Your topic", max_chars=MAX_TOPIC,
                                  placeholder="For example: early wildfire detection from satellite images")
            go_now = st.form_submit_button("Find gaps", type="primary", width="stretch")
        if st.session_state.get("_fui_err"):
            st.warning(st.session_state["_fui_err"])
        st.markdown("Or try one:")
        picked = None
        with st.container(horizontal=True, gap="small"):
            for i, ex in enumerate(EXAMPLES):
                if st.button(ex, key=f"fui_ex_{i}"):
                    picked = ex
        st.caption("Your topic is sent to public paper lists as a search. Nothing else about you is sent.")
    chosen = picked or (topic if go_now else None)
    if chosen is None:
        return
    if not signed_in:
        clean = re.sub(r"\s+", " ", str(chosen)).strip()[:MAX_TOPIC]
        if not clean:
            st.session_state["_fui_err"] = "Type a topic first. Three or more words work best."
            st.rerun()
        st.session_state["_pending_topic"] = clean
        st.session_state["_show_auth"] = True
        st.rerun()
    start_topic(st, chosen)
    st.rerun()


# ── 2. Gaps ──────────────────────────────────────────────────────────────────


def _age_line(g: Dict[str, Any]) -> str:
    import gap_flow_ui
    parts = [gap_flow_ui.gap_age(g, "en"), re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", gap_flow_ui.gap_status(g, "en"))]
    return " · ".join(p for p in parts if p)


def _paper_link(p: Dict[str, Any]) -> str:
    import gap_flow_ui
    return gap_flow_ui.safe_link(p, 110)


def gap_card(st: Any, g: Dict[str, Any], i: int, primary: bool) -> None:
    with st.container(border=True):
        st.markdown(f'<p class="fui-quote">“{esc(g.get("statement"))}”</p>', unsafe_allow_html=True)
        src = (g.get("sources") or [{}])[0]
        if src.get("title"):
            st.markdown(_paper_link(src))
        age = _age_line(g)
        if age:
            st.caption(age)
        if st.button("Use this gap", key=f"fui_gap_{i}", type="primary" if primary else "secondary"):
            go(st, "idea", **{GAP: i, IDEA_I: 0})


def _waiting_box(st: Any, job: Optional[Job], res: Optional[Dict[str, Any]]) -> None:
    secs = int(time.time() - job.started) if job else 0
    if res is None:
        n = len(job.papers) if job else 0
        with st.container(border=True):
            if not (job and job.gaps):
                st.markdown(f"**Reading papers about your topic.** {'Found ' + str(n) + ' papers so far. ' if n else ''}"
                            "This usually takes under a minute.")
            else:
                st.markdown("**Gaps found. Now writing ideas for them.** This usually takes 1 to 3 minutes.")
            st.caption(f"Running for {secs} seconds. You can leave this page. We save the result in My ideas.")
            st.markdown("1. Searching paper lists for your topic\n2. Reading the titles and summaries\n"
                        "3. Keeping sentences where authors say what is still open")
        return
    papers = [p for p in res.get("papers") or [] if isinstance(p, dict) and p.get("title")]
    took = (res.get("timings") or {}).get("full")
    line = f"**Done. We read {len(papers)} papers.**"
    if isinstance(took, (int, float)):
        line += f" Took {took} seconds."
    st.markdown(line)
    if res.get("degraded"):
        st.warning("The paper lists could not search just now, so these gaps rest on stored papers only. "
                   "Search again in a few minutes.")


def gaps_screen(st: Any) -> None:
    ss = st.session_state
    topic = ss.get(TOPIC) or ""
    if not topic:
        go(st, "ask")
    res = _result(st)
    job = gap_job(st, topic, start=False)
    if res is None and job is None:
        job = gap_job(st, topic)
    if res is None and job is not None and job.done.is_set() and job.error:
        st.error("Something went wrong on our side while reading papers. Press Search again.")
        if st.button("Search again", type="primary"):
            gap_job(st, topic)
            st.rerun()
        return
    _gaps_body(st, topic, res, job)


def _gaps_body(st: Any, topic: str, res: Optional[Dict[str, Any]], job: Optional[Job]) -> None:
    if res is None:
        _live_gaps(st, topic)
        return
    _waiting_box(st, job, res)
    _gap_list(st, res.get("gaps") or [], res, final=True)


def _live_gaps_impl(st: Any, topic: str) -> None:
    job = gap_job(st, topic, start=False)
    if job is not None and job.done.is_set():
        st.rerun()
    _waiting_box(st, job, None)
    if job is not None and job.gaps:
        _gap_list(st, job.gaps, None, final=False)


def _live_gaps(st: Any, topic: str) -> None:
    _frag("live_gaps")(st, topic)


def _gap_list(st: Any, gaps: List[Dict[str, Any]], res: Optional[Dict[str, Any]], final: bool) -> None:
    shown = [(i, g) for i, g in enumerate(gaps) if not g.get("fold")]
    folded = [(i, g) for i, g in enumerate(gaps) if g.get("fold")]
    if final and res is not None and not gaps:
        reason = str(res.get("reason") or "")
        if reason == "other_script":
            st.info("Please type the topic in English. This version reads English papers only.")
        elif not res.get("papers"):
            st.info("We found no papers for this topic. Try other words, or a wider topic.")
        else:
            st.info("We found no sentence where authors say what is open. Try a narrower topic. "
                    "For example, add a place, a method or a group of people.")
        if st.button("New topic", type="primary"):
            go(st, "ask")
        return
    if not gaps:
        return
    st.header("Pick a gap", anchor=False)
    st.markdown("Each gap is the authors' own sentence. Pick one, and we will write an idea for it.")
    for n, (i, g) in enumerate(shown):
        gap_card(st, g, i, primary=(n == 0))
    if folded:
        with st.expander(f"{len(folded)} broader gap{'s' if len(folded) > 1 else ''}, less sure"):
            st.caption("These are wider or less clearly stated. They are still real quotes.")
            for i, g in folded:
                gap_card(st, g, i, primary=False)
    if final and res is not None:
        papers = [p for p in res.get("papers") or [] if isinstance(p, dict) and p.get("title")]
        with st.expander(f"The {len(papers)} papers we read"):
            st.caption("\"No gap found\" means none in these lists today. It does not prove nobody did it.")
            st.markdown("\n".join(f"- {_paper_link(p)}" for p in papers))


# ── 3. Idea ──────────────────────────────────────────────────────────────────


def _titles_for(st: Any, res: Dict[str, Any], gi: int) -> List[Dict[str, Any]]:
    topic = st.session_state.get(TOPIC) or ""
    out = [t for t in res.get("titles") or [] if t.get("gap_index") == gi]
    more = more_job(st, topic, gi, {}, [])
    if more is not None:
        out += [t for t in list(more.titles) if _norm(t.get("title")) not in {_norm(x.get("title")) for x in out}]
    return out


def idea_card(st: Any, t: Dict[str, Any], s: Dict[str, Any], gap: Dict[str, Any], key: str,
              buttons: bool = True) -> Optional[str]:
    """One idea: stamp, title, one reason, label lines, scope, gap quote, three buttons."""
    with st.container(border=True):
        st.markdown(stamp_html(s["label"]) or "**Checking papers…**", unsafe_allow_html=True)
        st.subheader(str(t.get("title") or ""), anchor=False)
        if s["label"] == fl.NEW:
            reason = s["slip"][1] if len(s["slip"]) > 1 else ""
            if reason:
                st.markdown(esc(reason))
            nums = "".join(f"<div><dt>{esc(k)}</dt><dd>{esc(v)}</dd></div>" for k, v in s["card"])
            st.markdown(f'<dl class="fui-nums">{nums}</dl>', unsafe_allow_html=True)
        elif s["label"]:
            cls = "fui-reason taken" if s["label"] == fl.TAKEN else "fui-reason"
            if s["label"] == fl.CANNOT:
                st.markdown("This is a normal result. The check could not say New or Taken.")
            st.markdown(f'<div class="{cls}">{esc(s["reason"])}</div>', unsafe_allow_html=True)
            if s["label"] == fl.TAKEN and (s.get("taken_by") or {}).get("title"):
                st.markdown("Taken by: " + _paper_link(s["taken_by"]))
            if s.get("next"):
                st.markdown(f"**Next:** {esc(s['next'])}")
        st.markdown(f'<div class="fui-muted">{esc(s["scope"])}</div>', unsafe_allow_html=True)
        src = (gap.get("sources") or [{}])[0]
        yr = f", {src['year']}" if src.get("year") else ""
        st.markdown(f'<div class="fui-foot">“{esc(gap.get("statement"))}”<br>'
                    f'<span class="fui-muted">The gap, from {esc(src.get("title") or "a paper")}{esc(yr)}</span></div>',
                    unsafe_allow_html=True)
        if not buttons:
            return None
        pressed = None
        with st.container(horizontal=True, gap="small"):
            if st.button("Save", type="primary", key=f"{key}_save"):
                pressed = "save"
            if st.button("Why this label", key=f"{key}_why", disabled=not s["label"]):
                pressed = "why"
            if st.button("Another idea", key=f"{key}_more"):
                pressed = "more"
        return pressed


def show_slip(st: Any, title: str, s: Dict[str, Any]) -> None:
    @st.dialog("Why this label", width="large")
    def _slip() -> None:
        st.markdown(f"**{esc(title)}**")
        st.markdown(stamp_html(s["label"]), unsafe_allow_html=True)
        st.caption("Each line below is printed by the check, in its own words. One line, one fact.")
        rows = "".join(f"<li>{esc(line)}</li>" for line in s["slip"])
        st.markdown(f'<ol class="fui-slip">{rows}</ol>', unsafe_allow_html=True)
        st.caption('A line the check has no number for yet reads "not measured yet". '
                   'A search that failed reads "could not search", never "nothing found".')
        with st.expander("Copy the slip"):
            st.code("\n".join(s["slip"]), language=None, wrap_lines=True)
        if st.button("Back to the idea", type="primary"):
            st.rerun()
    _slip()


def _save(st: Any, t: Dict[str, Any], s: Dict[str, Any], gap: Dict[str, Any], topic: str) -> None:
    uid = _uid(st)
    if not uid:
        st.warning("Sign in to save ideas.")
        return
    import db
    src = (gap.get("sources") or [{}])[0]
    idea = {"title": t.get("title"), "topic": topic, "friendly": True,
            "stamp": {k: v for k, v in s.items() if k in ("label", "reason", "card", "scope", "slip", "next")},
            "gap": {"statement": gap.get("statement"), "paper": src.get("title"), "year": src.get("year"),
                    "url": src.get("url")},
            "check": {k: t.get(k) for k in ("label", "why", "closest", "closest_similarity", "live_search")},
            "saved_on": _dt.date.today().isoformat()}
    try:
        for b in db.get_bookmarks(uid)[:200]:
            if _norm(b.get("idea_title")) == _norm(t.get("title")):
                st.toast("Already in My ideas.")
                return
        db.bookmark_idea(uid, str(t.get("title") or "")[:500], idea)
        st.toast("Saved in My ideas.")
    except Exception:  # noqa: BLE001
        st.error("We could not save it just now. Try Save again.")


def idea_screen(st: Any) -> None:
    ss = st.session_state
    topic = ss.get(TOPIC) or ""
    res = _result(st)
    gi = ss.get(GAP)
    job = gap_job(st, topic, start=False)
    gaps = (res or {}).get("gaps") or (job.gaps if job else [])
    if not isinstance(gi, int) or gi >= len(gaps):
        go(st, "gaps")
    gap = gaps[gi]
    if res is None:
        _frag("idea_wait")(st, topic)
        return
    titles = _titles_for(st, res, gi)
    more = more_job(st, topic, gi, gap, res.get("papers") or [])
    writing = more is not None and not more.done.is_set()
    idx = min(int(ss.get(IDEA_I) or 0), max(0, len(titles) - 1))
    if not titles:
        if writing:
            _frag("more_wait")(st, topic, gi)
            return
        _no_idea(st, res, more)
        if st.button("Try again", type="primary"):
            more_job(st, topic, gi, gap, res.get("papers") or [], start=True)
            st.rerun()
        return
    t = titles[idx]
    s = fl.stamp(t, gap, res.get("papers") or [])
    if len(titles) > 1:
        st.caption(f"Idea {idx + 1} of {len(titles)} for this gap.")
    pressed = idea_card(st, t, s, gap, key=f"fui_idea_{gi}_{idx}")
    if writing:
        st.info("Writing another idea and checking it. This usually takes 30 to 90 seconds.")
        _frag("more_poll")(st, topic, gi, len(titles))
    if pressed == "save":
        _save(st, t, s, gap, topic)
    elif pressed == "why":
        show_slip(st, str(t.get("title") or ""), s)
    elif pressed == "more":
        if idx + 1 < len(titles):
            go(st, "idea", **{IDEA_I: idx + 1})
        more_job(st, topic, gi, gap, res.get("papers") or [], start=True,
                 taken=[x.get("title") for x in titles])
        ss[IDEA_I] = len(titles)
        st.rerun()


def _idea_wait(st: Any, topic: str) -> None:
    job = gap_job(st, topic, start=False)
    if job is None or job.done.is_set():
        st.rerun()
    st.info("Writing an idea for your gap, then checking it against papers. This usually takes 1 to 3 minutes. "
            "You can leave this page. We save the result in My ideas.")
    st.caption(f"Running for {int(time.time() - job.started)} seconds.")


def _more_wait(st: Any, topic: str, gi: int) -> None:
    job = more_job(st, topic, gi, {}, [])
    if job is None or job.done.is_set():
        st.rerun()
    st.info("Writing another idea and checking it. This usually takes 30 to 90 seconds.")


def _more_poll(st: Any, topic: str, gi: int, n: int) -> None:
    job = more_job(st, topic, gi, {}, [])
    if job is None or job.done.is_set():
        st.rerun()


def _no_idea(st: Any, res: Dict[str, Any], more: Optional[Job]) -> None:
    try:
        import novelty_swarm_ui as ui
        model = ui.provider_ready() and not ui.demo_port()
    except Exception:  # noqa: BLE001
        model = False
    if not model:
        st.warning("Ideas need an AI model, and none is set up. Open Lab to choose one, then try again.")
    elif more is not None and more.error:
        st.warning("The AI model did not answer. Check the key in Lab, then try again.")
    else:
        st.warning("We could not write an idea for this gap. Press Try again.")


_FRAGS: Dict[str, Any] = {}


def _frag(name: str) -> Any:
    """A part of the page that redraws itself every 2 seconds while work runs
    (made once per process, so Streamlit sees the same fragment each run)."""
    if name not in _FRAGS:
        import streamlit
        fn = {"live_gaps": _live_gaps_impl, "idea_wait": _idea_wait, "more_wait": _more_wait,
              "more_poll": _more_poll}[name]
        _FRAGS[name] = streamlit.fragment(run_every=2.0)(fn)
    return _FRAGS[name]


# ── My ideas ─────────────────────────────────────────────────────────────────


def mine_screen(st: Any) -> None:
    ss = st.session_state
    uid = _uid(st)
    import db
    head, btn = st.columns([4, 1], vertical_alignment="bottom")
    with head:
        st.title("My ideas", anchor=False)
        st.markdown("Everything you saved, newest first. Searches save by themselves too.")
    with btn:
        if st.button("New topic", type="primary", width="stretch"):
            go(st, "ask")
    opened = ss.get(OPENED)
    if opened:
        _open_saved_idea(st, uid, opened)
        return
    q = st.text_input("Find a saved idea", placeholder="Type a word from the title or topic", key="fui_find")
    try:
        marks = db.get_bookmarks(uid) if uid else []
    except Exception:  # noqa: BLE001
        marks = []
        st.error("We could not open your saved ideas just now. Reload the page.")
    words = [w for w in _norm(q).split() if w]
    if words:
        marks = [b for b in marks if all(w in _norm(b.get("idea_title")) + " " + _norm((b.get("idea") or {}).get("topic"))
                                         for w in words)]
    if not marks:
        st.info("Nothing saved yet. Your first idea will show here." if not words else "No saved idea has these words.")
    for b in marks[:100]:
        idea = b.get("idea") or {}
        label = ((idea.get("stamp") or {}).get("label")) or ""
        with st.container(border=True):
            row = st.columns([1.8, 6, 1.2], vertical_alignment="center")
            row[0].markdown(stamp_html(label) or '<span class="fui-muted">No label</span>', unsafe_allow_html=True)
            with row[1]:
                if st.button(str(b.get("idea_title") or "Untitled")[:140], key=f"fui_b_{b['id']}", type="tertiary"):
                    go(st, "mine", **{OPENED: b["id"]})
                if idea.get("topic"):
                    st.caption(str(idea["topic"])[:120])
            row[2].caption(str(b.get("created_at") or "")[:10])
    _searches(st, uid)


def _searches(st: Any, uid: Optional[int]) -> None:
    import db
    import gap_flow
    try:
        runs = [r for r in (db.get_user_results(uid) if uid else []) if str(r.get("topic") or "").startswith(gap_flow.SAVED_PREFIX)]
    except Exception:  # noqa: BLE001
        runs = []
    if not runs:
        return
    st.subheader("Your searches", anchor=False)
    for r in runs[:20]:
        row = st.columns([6, 1.4, 1.2], vertical_alignment="center")
        row[0].markdown(esc(str(r["topic"])[len(gap_flow.SAVED_PREFIX):][:140]))
        row[1].caption(str(r.get("created_at") or "")[:10])
        if row[2].button("Open", key=f"fui_r_{r['id']}"):
            saved = db.load_result(r["id"], uid) or {}
            topic = str(saved.get("topic") or "")
            go(st, "gaps", **{TOPIC: topic, RESULT: dict(saved, loaded=True), GAP: None, IDEA_I: 0})


def _open_saved_idea(st: Any, uid: Optional[int], bid: int) -> None:
    import db
    b = next((x for x in (db.get_bookmarks(uid) if uid else []) if x.get("id") == bid), None)
    if st.button("‹ All my ideas", type="tertiary"):
        go(st, "mine", **{OPENED: None})
    if b is None:
        st.info("This idea is no longer saved.")
        return
    idea = b.get("idea") or {}
    s = dict({"label": "", "reason": "", "card": [], "scope": "", "slip": [], "next": ""}, **(idea.get("stamp") or {}))
    g = idea.get("gap") or {}
    gap = {"statement": g.get("statement") or idea.get("gap") or "",
           "sources": [{"title": g.get("paper"), "year": g.get("year"), "url": g.get("url")}]}
    idea_card(st, {"title": b.get("idea_title")}, s, gap, key=f"fui_saved_{bid}", buttons=False)
    st.caption(f"Saved {str(b.get('created_at') or '')[:10]}. The label is from that day.")
    with st.container(horizontal=True, gap="small"):
        if s["slip"] and st.button("Why this label", key="fui_saved_why"):
            show_slip(st, str(b.get("idea_title") or ""), s)
        text = "\n".join([str(b.get("idea_title") or ""), s["label"], s["scope"], "", *s["slip"], "",
                          f"Gap: \"{gap['statement']}\""])
        st.download_button("Download", data=text, file_name="idea.txt", mime="text/plain", key="fui_saved_dl")


# ── Lab ──────────────────────────────────────────────────────────────────────


def lab_screen(st: Any) -> None:
    st.title("Lab", anchor=False)
    st.markdown("Tools for experts. You never need the Lab to get an idea.")
    try:
        import novelty_swarm_ui as ui
        ready = ui.provider_ready() and not ui.demo_port()
    except Exception:  # noqa: BLE001
        ready = False
    with st.container(border=True):
        st.markdown("**AI model**")
        st.markdown("An AI model is set up." if ready else
                    "No AI model is set up, so the app cannot write ideas. Add a key in the full workspace, "
                    "or in the .env file if you run IdeaGraph yourself.")
    with st.container(border=True):
        st.markdown("**Everything else lives in the full workspace:**")
        st.markdown("- Choose the AI model and how hard it works\n- Full research run, with its settings\n"
                    "- Many ideas at once, idea map, debates between ideas\n"
                    "- Past runs, scores and how each run was made\n- Mock review, study plan, drafts, pictures")
        if st.button("Open the full workspace", type="primary"):
            open_classic(st)
    st.caption("You can come back to this simple view at any time: add ?ui=friendly to the address.")


# ── entry points ─────────────────────────────────────────────────────────────


def render_signed_out(st: Any) -> None:
    """Before sign-in: the Ask screen. Find gaps leads to sign-in and keeps the topic."""
    _style(st)
    top_line(st, signed_in=False)
    st.markdown('<div id="main-content" tabindex="-1"></div>', unsafe_allow_html=True)
    ask_screen(st, signed_in=False)
    with st.container(horizontal=True, horizontal_alignment="center"):
        if st.button("Sign in or create an account", type="tertiary"):
            st.session_state["_show_auth"] = True
            st.rerun()


def render(st: Any) -> None:
    """Signed in: the whole friendly interface. Called from app.py, which stops after it."""
    ss = st.session_state
    _style(st)
    pending = ss.pop("_pending_topic", None)
    if pending:
        start_topic(st, pending)
    if ss.get("_show_account_page"):
        import account_ui
        top_line(st)
        account_ui.render_account_page(st, _uid(st))
        return
    route = ss.get(ROUTE, "ask")
    top_line(st)
    st.markdown('<div id="main-content" tabindex="-1"></div>', unsafe_allow_html=True)
    try:
        {"ask": ask_screen, "gaps": gaps_screen, "idea": idea_screen, "mine": mine_screen,
         "lab": lab_screen}.get(route, ask_screen)(st)
    except Exception as e:  # noqa: BLE001 - st.rerun / st.stop are not Exceptions and pass through
        from run_guard import show_error
        show_error(st, "Something went wrong on our side. Try again. If it repeats, tell us.", e)
