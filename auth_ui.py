"""
auth_ui.py - Streamlit UI components for user authentication.

Provides login/register page, sidebar user menu, and "Remember Me"
persistent login via a local token file.
"""

from __future__ import annotations

import hashlib
import html
import json
from typing import Any, Optional
import os
from pathlib import Path

import streamlit as st

import db
import gap_flow
from i18n import lang as _lang, language_choice, t as _t, tr
from production_optimization import (
    generate_session_token,
    get_signup_address_limiter,
    get_signup_limiter,
    hash_token,
    validate_password,
    validate_username,
)

# Remember-me tokens expire after 7 days.
_REMEMBER_TTL_SECONDS = 7 * 24 * 3600

# Session-recovery token: always-on, short TTL. Solves the "logged out
# in the middle of a long LLM generation" problem caused by Streamlit's
# per-WebSocket session_state. When the WebSocket disconnects (Kaspersky
# injection failures, Chrome memory saver, OS network suspension on long
# LLM calls, Streamlit idle timeout), Streamlit creates a fresh session
# with default `logged_in=False`. Without this token the user would have
# to log in again every time. With it, they auto-resume as long as the
# recovery file is < SESSION_RECOVERY_TTL old.
#
# Critically: this is refreshed on EVERY page render while logged in,
# so an active user's session keeps extending indefinitely. Idle users
# are logged out after the TTL.
_SESSION_RECOVERY_TTL_SECONDS = 4 * 3600   # 4 hours

# ── Remember Me + Session Recovery token files ──────────────────────────────
_REMEMBER_FILE = Path(__file__).parent / "data" / ".remember_token.json"
_SESSION_RECOVERY_FILE = (
    Path(__file__).parent / "data" / ".session_recovery.json"
)


def _save_remember_token(user_id: int, username: str) -> None:
    """Save login token to disk for persistent 'Remember Me'.

    Security model:
      - Token is cryptographically random (secrets.token_urlsafe, 256-bit).
      - Only the SHA-256 hash is compared server-side; the plaintext lives
        solely on the user's machine, so DB leaks can't forge sessions.
      - Token carries an expiry (_REMEMBER_TTL_SECONDS).
    """
    import time
    try:
        os.makedirs(_REMEMBER_FILE.parent, exist_ok=True)
        token = generate_session_token()
        token_hash = hash_token(token)
        expires_at = time.time() + _REMEMBER_TTL_SECONDS
        payload = {
            "user_id": user_id,
            "username": username,
            "token": token,
            "token_hash": token_hash,  # server-side comparison key
            "expires_at": expires_at,
        }
        with open(_REMEMBER_FILE, "w") as f:
            json.dump(payload, f)
        try:
            os.chmod(_REMEMBER_FILE, 0o600)  # owner-only on POSIX; best-effort on Windows
        except Exception:
            pass
    except Exception:
        pass


def _load_remember_token() -> dict:
    """Load saved login token from disk. Returns {} if not found or expired."""
    import time
    try:
        if _REMEMBER_FILE.exists():
            with open(_REMEMBER_FILE) as f:
                data = json.load(f)
            # Expiry check — treat missing expires_at (legacy token) as expired.
            expires_at = data.get("expires_at")
            if not expires_at or time.time() > float(expires_at):
                _clear_remember_token()
                return {}
            # Integrity check — verify stored hash matches plaintext token.
            tok = data.get("token", "")
            expected = data.get("token_hash", "")
            if not tok or not expected or hash_token(tok) != expected:
                _clear_remember_token()
                return {}
            if data.get("user_id") and data.get("username"):
                return data
    except Exception:
        pass
    return {}


def _clear_remember_token() -> None:
    """Remove the remember-me token file on logout."""
    try:
        if _REMEMBER_FILE.exists():
            _REMEMBER_FILE.unlink()
    except Exception:
        pass


# ── Session recovery token (always-on, short TTL) ──────────────────────────

def _save_session_recovery_token(user_id: int, username: str) -> None:
    """Write a short-TTL session-recovery token.

    Different from Remember Me: this is written on EVERY successful
    login (not opt-in), with a much shorter TTL. Its purpose is to
    survive Streamlit's WebSocket disconnects + idle timeouts during
    long LLM operations, NOT to persist across browser restarts.
    """
    import time
    try:
        os.makedirs(_SESSION_RECOVERY_FILE.parent, exist_ok=True)
        token = generate_session_token()
        payload = {
            "user_id":    user_id,
            "username":   username,
            "token":      token,
            "token_hash": hash_token(token),
            "expires_at": time.time() + _SESSION_RECOVERY_TTL_SECONDS,
        }
        with open(_SESSION_RECOVERY_FILE, "w") as f:
            json.dump(payload, f)
        try:
            os.chmod(_SESSION_RECOVERY_FILE, 0o600)
        except Exception:
            pass
    except Exception:
        pass


def is_loaded_result(results: Any) -> bool:
    """True when `results` came back from db.load_result (it carries the
    row id), so the results view must not persist it a second time."""
    return isinstance(results, dict) and bool(results.get("_result_id"))


def _load_session_recovery_token() -> dict:
    """Load + validate the session-recovery token. Returns {} if missing,
    expired, or tampered with."""
    import time
    try:
        if not _SESSION_RECOVERY_FILE.exists():
            return {}
        with open(_SESSION_RECOVERY_FILE) as f:
            data = json.load(f)
        expires_at = data.get("expires_at")
        if not expires_at or time.time() > float(expires_at):
            _clear_session_recovery_token()
            return {}
        tok = data.get("token", "")
        expected = data.get("token_hash", "")
        if not tok or not expected or hash_token(tok) != expected:
            _clear_session_recovery_token()
            return {}
        if data.get("user_id") and data.get("username"):
            return data
    except Exception:
        pass
    return {}


def _refresh_session_recovery_token() -> None:
    """Extend the session-recovery token's expiry to now + TTL.

    Called on every render while logged in (heartbeat). An idle session
    only expires after the FULL TTL of no activity; an active session
    never expires.
    """
    import time
    try:
        if not _SESSION_RECOVERY_FILE.exists():
            return
        with open(_SESSION_RECOVERY_FILE) as f:
            data = json.load(f)
        # Only refresh if the token is still valid (not tampered + not
        # expired). Avoid writing on every render if the existing
        # expires_at is already > halfway through the TTL — saves disk I/O.
        expires_at = float(data.get("expires_at") or 0.0)
        now = time.time()
        if expires_at <= now:
            return  # expired — let the next login re-create it
        # Only refresh once we're past 50% of the TTL window.
        if expires_at - now > _SESSION_RECOVERY_TTL_SECONDS * 0.5:
            return
        data["expires_at"] = now + _SESSION_RECOVERY_TTL_SECONDS
        with open(_SESSION_RECOVERY_FILE, "w") as f:
            json.dump(data, f)
    except Exception:
        pass


def _clear_session_recovery_token() -> None:
    try:
        if _SESSION_RECOVERY_FILE.exists():
            _SESSION_RECOVERY_FILE.unlink()
    except Exception:
        pass


def _single_user_mode() -> bool:
    """True when this server is one person's own machine (local launcher)."""
    return os.environ.get("IDEAGRAPH_SINGLE_USER", "0") == "1"


def _init_auth_state() -> None:
    """Initialise auth-related session state keys."""
    defaults = {
        "logged_in": False,
        "user_id": None,
        "username": None,
    }
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v

    # ── Auto-login: try Remember Me first, then session-recovery ──────────
    # Remember Me has a longer TTL (7d) and survives browser restarts.
    # Session-recovery (4h) is the safety net for WebSocket loss mid-LLM-
    # generation when Remember Me wasn't opted into.
    #
    # Both token files live on the server and are shared by every browser
    # that connects, so they are only honoured in single-user mode (the
    # local launcher sets IDEAGRAPH_SINGLE_USER=1). On a shared server they
    # would log any visitor in as the last user who signed in.
    if not st.session_state.get("logged_in") and _single_user_mode():
        saved = _load_remember_token() or _load_session_recovery_token()
        if saved:
            st.session_state.logged_in = True
            st.session_state.user_id = saved["user_id"]
            st.session_state.username = saved["username"]


def start_session() -> None:
    """Called at the top of every page run. This module is imported once per
    server, so a reload (a new session) has to read the saved sign-in here.
    Signing out leaves logged_in=False behind and deletes the saved sign-in."""
    if "logged_in" not in st.session_state:
        _init_auth_state()
    if not st.session_state.get("_sign_in_checked"):
        st.session_state["_sign_in_checked"] = True
        ss = st.session_state
        if ss.get("logged_in") and _single_user_mode() and not db.get_user_profile(ss.get("user_id")):
            _clear_remember_token()          # the account was deleted
            _clear_session_recovery_token()
            ss["logged_in"], ss["user_id"], ss["username"] = False, None, None


_init_auth_state()


def is_logged_in() -> bool:
    """Check whether a user is currently logged in."""
    return bool(st.session_state.get("logged_in"))


def _visitor_address() -> str:
    """The address to count sign-in attempts by, or "" when it isn't known:
    on this computer, or behind a proxy the operator has not named trusted
    (API_TRUST_PROXY=1), whose own address every visitor would share."""
    from production_optimization import address_key, trust_proxy
    try:
        fwd = str(st.context.headers.get("X-Forwarded-For") or "")
        if fwd:
            return address_key(fwd.split(",")[-1]) if trust_proxy() else ""
        return address_key(st.context.ip_address)
    except Exception:  # noqa: BLE001 - older Streamlit, or no browser
        return ""


def show_auth_page() -> None:
    """Render the login / register page (main area)."""
    L = language_choice(st)
    # Centered branded header
    st.markdown(
        '<div style="text-align:center;padding:40px 0 20px 0">'
        '<div style="font-size:48px;margin-bottom:8px">🧠</div>'
        '<div style="font-size:32px;font-weight:700;color:#0c4a6e;letter-spacing:-0.5px">'
        'IdeaGraph</div>'
        '<div style="font-size:15px;color:#0369a1;margin-top:4px">'
        f'{_t("a_tag", L)}</div>'
        '<div style="width:60px;height:3px;background:linear-gradient(90deg,#38bdf8,#0ea5e9);'
        'border-radius:2px;margin:16px auto 0 auto"></div>'
        '</div>',
        unsafe_allow_html=True,
    )

    # A visitor who typed a topic on the landing page is new: open on Register.
    if st.session_state.get("_pending_topic"):
        tab_register, tab_login = st.tabs([_t("a_register", L), _t("a_login", L)])
    else:
        tab_login, tab_register = st.tabs([_t("a_login", L), _t("a_register", L)])

    with tab_login:
        st.subheader(_t("a_login", L))
        with st.form("login_form", clear_on_submit=False):
            login_user = st.text_input(
                _t("a_user", L), key="login_username",
                autocomplete="username",
            )
            login_pass = st.text_input(
                _t("a_pass", L), type="password", key="login_password",
                autocomplete="current-password",
            )
            # The saved sign-in is read back in single-user mode only
            # (_init_auth_state), so the box shows only where it works.
            remember_me = _single_user_mode() and st.checkbox(_t("a_remember", L), value=True, key="remember_me")
            submitted = st.form_submit_button(_t("a_login", L), type="primary", use_container_width=True)

        if submitted:
            # Failed sign-ins are capped per username and address, so a password
            # can't be guessed and a stranger can't lock the user out; the cap
            # per username alone is much higher. A correct sign-in never counts.
            from production_optimization import get_login_limiter, get_login_total_limiter
            limiter, total = get_login_limiter(), get_login_total_limiter()
            name_key, _addr = login_user.strip().lower(), _visitor_address()
            rl_key = f"{name_key}\n{_addr}" if _addr else name_key
            wait_s = max(limiter.retry_after(rl_key), total.retry_after(name_key))
            if wait_s:
                _wait_min = -(-wait_s // 60)
                st.error(f"محاولات دخول فاشلة كثيرة لهذا الاسم. الانتظار بالدقائق: {_wait_min}." if L == "ar" else
                         f"Too many failed sign-ins for this username. Try again in {_wait_min} minutes.")
            elif not login_user.strip() or not login_pass:
                st.warning(_t("a_need_both", L))
            else:
                user_id = db.login_user(login_user, login_pass)
                if user_id is not None:
                    limiter.clear(rl_key)
                    st.session_state.logged_in = True
                    st.session_state.user_id = user_id
                    st.session_state.username = login_user.strip()
                    if remember_me:
                        _save_remember_token(user_id, login_user.strip())
                    # ALWAYS write a session-recovery token, regardless
                    # of Remember Me. Short TTL — survives long LLM
                    # generations + WebSocket disconnects, expires
                    # naturally on idle.
                    _save_session_recovery_token(
                        user_id, login_user.strip(),
                    )
                    st.rerun()
                else:
                    limiter.record(rl_key)
                    total.record(name_key)
                    st.error(_t("a_wrong", L))

    with tab_register:
        st.subheader(_t("a_create", L))
        _pending = st.session_state.get("_pending_topic")
        if _pending:
            st.info(_t("a_pending", L, topic=_pending))
        with st.form("register_form", clear_on_submit=False):
            reg_user = st.text_input(
                _t("a_user", L), key="reg_username",
                autocomplete="username",
            )
            st.caption(_t("a_user_hint", L))
            reg_pass = st.text_input(
                _t("a_pass", L), type="password", key="reg_password",
                autocomplete="new-password",
            )
            st.caption(_t("a_pass_hint", L))
            reg_pass2 = st.text_input(
                _t("a_pass2", L), type="password", key="reg_password2",
                autocomplete="new-password",
            )
            submitted = st.form_submit_button(_t("a_register", L), type="primary", use_container_width=True)

        if submitted:
            ok_user, user_msg = validate_username(reg_user)
            ok_pass, pass_msg = validate_password(reg_pass)
            if not ok_user:
                st.warning(tr(user_msg, L))
            elif not ok_pass:
                st.warning(tr(pass_msg, L))
            elif reg_pass != reg_pass2:
                st.error(_t("a_mismatch", L))
            elif get_signup_limiter().retry_after("all") or (
                    _visitor_address() and get_signup_address_limiter().retry_after(_visitor_address())):
                st.error("أُنشئت حسابات كثيرة الآن. حاول لاحقاً من فضلك." if L == "ar" else
                         "Too many new accounts right now. Please try again later.")
            else:
                user_id = db.register_user(reg_user, reg_pass)
                if user_id is not None:
                    get_signup_limiter().record("all")
                    if _visitor_address():
                        get_signup_address_limiter().record(_visitor_address())
                    st.session_state.logged_in = True
                    st.session_state.user_id = user_id
                    st.session_state.username = reg_user.strip()
                    _save_session_recovery_token(
                        user_id, reg_user.strip(),
                    )
                    st.success(_t("a_created", L))
                    st.rerun()
                else:
                    st.error(_t("a_taken", L))


def show_user_menu() -> None:
    """Render sidebar user info + logout button.

    Also refreshes the session-recovery token on every render. This is the
    'heartbeat' that keeps an active user's session alive indefinitely; an
    idle user's session expires only after the full TTL of no activity.
    """
    # Heartbeat — extend the recovery token's expiry while the user is
    # actively rendering pages. Cheap: only writes to disk once per ~2h.
    _refresh_session_recovery_token()

    username = st.session_state.get("username", "User")
    st.markdown(f"**{username}**")

    # ── Manage account ───────────────────────────────────────────────────
    # Toggles a session flag that app.py reads to switch the main area
    # into account_ui.render_account_page() (profile / password / billing
    # / usage / data export / delete-account).
    if st.button(
        _t("manage", _lang(st)),
        key="sidebar_manage_account",
        use_container_width=True,
        type="secondary",
    ):
        st.session_state["_show_account_page"] = True
        st.rerun()

    if st.button(_t("logout", _lang(st)), use_container_width=True, type="secondary"):
        _clear_remember_token()
        _clear_session_recovery_token()
        st.session_state.logged_in = False
        st.session_state.user_id = None
        st.session_state.username = None
        # Clear pipeline state too
        st.session_state.running = False
        st.session_state.done = False
        st.session_state.results = None
        st.session_state.error = None
        st.session_state.progress_log = []
        st.session_state["_show_account_page"] = False
        st.session_state.pop("_swarm_result", None)      # not for the next person who signs in here
        st.rerun()


RESULTS_PAGE = 10      # saved runs listed at first
SHOW_MORE_STEP = 20    # added by each "Show more"


def _results_head(slot, count: int, L: str) -> None:
    """Section header with count badge."""
    slot.markdown(
        f'<div style="display:flex;justify-content:space-between;align-items:center;'
        f'margin-bottom:8px">'
        f'<span style="font-size:12px;font-weight:700;color:#0369a1;'
        f'text-transform:uppercase;letter-spacing:0.08em">📚 {_t("my_results", L)}</span>'
        f'<span style="background:#0ea5e9;color:white;font-size:10px;font-weight:700;'
        f'padding:2px 8px;border-radius:10px">{count}</span>'
        f'</div>',
        unsafe_allow_html=True,
    )


def show_saved_results_sidebar() -> Optional[dict]:
    """Render 'My results' section in sidebar with modern cards + search.
    Returns the places refresh_saved_results() fills when a run is saved
    later in the same page run."""
    user_id = st.session_state.get("user_id")
    if not user_id:
        return None
    L = _lang(st)

    st.divider()

    all_rows = db.get_user_results(user_id)
    total_count = len(all_rows)
    places = {"head": st.empty(), "seen": {r["id"] for r in all_rows}, "filtered": False}
    _results_head(places["head"], total_count, L)

    if total_count == 0:
        places["none"], places["new"] = st.empty(), st.container()
        places["none"].markdown(
            '<div style="background:rgba(255,255,255,0.6);border:1px dashed #bae6fd;'
            'border-radius:8px;padding:14px 12px;text-align:center;color:#64748b;'
            f'font-size:12px">{_t("no_results", L)}</div>',
            unsafe_allow_html=True,
        )
        return places

    # ── Search box ───────────────────────────────────────────────────────
    # Searches topic + idea content (titles/motivations/methods). Multiple
    # whitespace-separated terms are AND-ed. Empty input = show everything.
    search_q = st.text_input(
        _t("res_search", L),
        value=st.session_state.get("_results_search_q", ""),
        key="_results_search_q",
        placeholder=_t("res_search_ph", L),
        label_visibility="collapsed",
        help=_t("res_search_help", L),
    )
    places["new"] = st.container()

    if search_q.strip():
        places["filtered"] = True
        results_list = db.search_user_results(user_id, search_q.strip())
        if results_list:
            st.caption(_t("res_match", L, k=len(results_list), total=total_count, q=search_q.strip()))
        else:
            st.markdown(
                '<div style="background:#fef2f2;border:1px dashed #fecaca;'
                'border-radius:8px;padding:10px 12px;text-align:center;color:#7f1d1d;'
                f'font-size:12px">{_t("res_none", L, q=html.escape(search_q.strip()))}</div>',
                unsafe_allow_html=True,
            )
            return places
    else:
        results_list = all_rows

    # Newest first, a few at a time: every card costs time on every click.
    show_n = int(st.session_state.get("_results_show_n", RESULTS_PAGE))
    for r in results_list[:show_n]:
        _result_card(r, user_id, L)

    if len(results_list) > show_n:
        if st.button(_t("show_more", L, k=len(results_list) - show_n),
                     key="_results_show_more", use_container_width=True):
            st.session_state["_results_show_n"] = show_n + SHOW_MORE_STEP
            st.rerun()
    return places


def refresh_saved_results(places: Optional[dict]) -> None:
    """Show runs saved after the sidebar was drawn: the new count, and their
    cards on top. The next page run draws them in the list as usual."""
    user_id = st.session_state.get("user_id")
    if not places or not user_id:
        return
    rows = db.get_user_results(user_id)
    fresh = [r for r in rows if r["id"] not in places["seen"]]
    if not fresh:
        return
    L = _lang(st)
    _results_head(places["head"], len(rows), L)
    if "none" in places:
        places["none"].empty()
    places["seen"].update(r["id"] for r in fresh)
    if not places["filtered"]:
        with places["new"]:
            for r in fresh:
                _result_card(r, user_id, L)


def _result_card(r: dict, user_id: int, L: str) -> None:
    """One saved run: what it is, Load and Delete."""
    rid = r["id"]
    topic = html.escape(r["topic"][:55])
    coverage = r["coverage"]
    ideas_count = r["ideas_count"]
    created = r["created_at"][:10]  # date only
    # A saved gap search has no ideas or coverage: "0 ideas" would read as a failed run.
    is_gaps = gap_flow.is_gap_run(r)
    chips = (
        f'<span style="background:#fef9c3;color:#854d0e;padding:1px 6px;'
        f'border-radius:4px;font-weight:600">🔎 {_t("gap_chip", L)}</span>'
    ) if is_gaps else (
        f'<span style="background:#f0f9ff;color:#0369a1;padding:1px 6px;'
        f'border-radius:4px;font-weight:600">{_t("cov_chip", L, pct=f"{coverage:.0%}")}</span>'
        f'<span style="background:#f0fdf4;color:#166534;padding:1px 6px;'
        f'border-radius:4px;font-weight:600">{_t("ideas_chip", L, n=ideas_count, k=ideas_count)}</span>'
    )
    import novelty_swarm_ui
    run = dict(r)
    if not is_gaps and novelty_swarm_ui.plain_run(run):
        # A run of the idea agents has no coverage either.
        topic = html.escape(run["topic"][:55])
        chips = chips[chips.index("</span>") + 7:] + (
            f'<span style="background:#fef9c3;color:#854d0e;padding:1px 6px;'
            f'border-radius:4px;font-weight:600">{_t("demo_chip", L)}</span>' if run.get("demo") else "")
    if is_gaps:
        topic = html.escape(r["topic"][len(gap_flow.SAVED_PREFIX):][:55])

    # Quality color based on coverage
    _q_color = "#10b981" if coverage >= 0.5 else "#f59e0b" if coverage >= 0.25 else "#94a3b8"

    # Modern card
    st.markdown(
        f'<div style="background:white;border:1px solid #e0f2fe;border-left:3px solid {_q_color};'
        f'border-radius:8px;padding:10px 12px;margin-bottom:6px;'
        f'box-shadow:0 1px 2px rgba(14,165,233,0.05)">'
        f'<div style="font-size:12px;font-weight:600;color:#0c4a6e;'
        f'overflow:hidden;text-overflow:ellipsis;white-space:nowrap;margin-bottom:4px">'
        f'{topic}</div>'
        f'<div style="display:flex;gap:6px;align-items:center;font-size:10px">'
        f'{chips}'
        f'<span style="color:#94a3b8;margin-inline-start:auto">{created}</span>'
        f'</div>'
        f'</div>',
        unsafe_allow_html=True,
    )

    # Action buttons in a clean row
    col_load, col_del = st.columns([4, 1])
    with col_load:
        if st.button(_t("load", L), key=f"load_{rid}", use_container_width=True):
            loaded = db.load_result(rid, user_id)
            if loaded and gap_flow.is_gap_run(loaded):
                # A gap search reopens in the gap panel on the home screen.
                import gap_flow_ui
                _gap_topic = gap_flow_ui.open_saved(st.session_state, loaded)
                st.session_state["_preset_topic"] = _gap_topic
                st.session_state["_onboard_example"] = _gap_topic
                st.session_state["_home_swarm_open"] = True
                st.session_state.results = None
                st.session_state.done = False
                st.session_state.running = False
                st.session_state.error = None
                st.session_state.progress_log = []
                st.rerun()
            elif loaded:
                # Stamp the result id so the Chat tab can key per-result
                # transcript history off it.
                try:
                    loaded["_result_id"] = rid
                except Exception:
                    pass
                # The topic boxes follow the result on screen.
                _run_topic = novelty_swarm_ui.run_topic(loaded)
                st.session_state["_preset_topic"] = _run_topic
                st.session_state["_onboard_example"] = _run_topic
                st.session_state.results = loaded
                st.session_state.done = True
                st.session_state.running = False
                st.session_state.error = None
                # Already in the DB: the results view must not auto-save
                # it again (that duplicated the run on every Load).
                st.session_state.result_saved = True
                st.session_state.progress_log = ["Loaded from saved results."]
                import page_jump
                page_jump.ask(st.session_state, close_sidebar=True)
                st.rerun()
            else:
                st.error(_t("load_failed", L))
    with col_del:
        if st.button("🗑️", key=f"del_{rid}", help=_t("delete_help", L), use_container_width=True):
            db.delete_result(rid, user_id)
            st.rerun()
