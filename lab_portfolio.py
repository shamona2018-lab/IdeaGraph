"""
lab_portfolio.py — a research group's ideas on one 7×3 map.

A lab is a group with an owner and members who join with an invite code.
Members share ideas into the lab on purpose (one at a time from their
bookmarks, or all at once); joining shares nothing by itself. The lab
page draws every shared idea on the same methodology × novelty grid the
QD archive uses (models/idea.py), so the group can see which cells it
already covers, which are crowded, and which nobody is working on.

Licensing: creating a lab needs the "shared_archive" feature (Team and
Enterprise). Members ride on the owner's plan, so a free account can
join a lab and see its map while the owner's plan covers it. Seats come
from stripe_integration.TIER_LIMITS (Team 5, Enterprise unlimited).

No LLM is called.

Public API:
    classify(idea)                         → (method_idx, novelty_idx) | None
    build_map(shared_ideas)                → dict
    seat_limit(owner_id), lab_licensed(lab)
    create_lab(user_id, name)              → {"id", "invite_code"} | {"error"}
    join_lab(user_id, code)                → {"lab_id", "name"} | {"error"}
    share_ideas(lab_id, user_id, ideas)    → number added
    render_lab_tab(st, user_id)
    render_share_to_lab(st, user_id, title, idea, key)
"""
from __future__ import annotations

import html
from typing import Any, Dict, Iterable, List, Optional, Tuple

import db
from models.idea import (
    METHODOLOGY_TYPE_TO_IDX, METHODOLOGY_TYPES, NOVELTY_LEVEL_TO_IDX, NOVELTY_LEVELS,
)

FEATURE = "shared_archive"
# Labs a user may own, by tier (-1 = no cap).
OWNED_LAB_LIMIT = {"team": 1, "enterprise": -1}
# A cell with this many ideas or more is "crowded".
CROWDED_AT = 3


def _norm(v: Any) -> str:
    return str(v or "").strip().lower().replace(" ", "_").replace("-", "_")


def classify(idea: Dict[str, Any]) -> Optional[Tuple[int, int]]:
    """Grid cell for a saved idea, or None if it was saved without
    methodology/novelty labels (older runs, hand-written ideas)."""
    m = _norm(idea.get("methodology_type"))
    n = _norm(idea.get("novelty_level"))
    if m in METHODOLOGY_TYPE_TO_IDX and n in NOVELTY_LEVEL_TO_IDX:
        return METHODOLOGY_TYPE_TO_IDX[m], NOVELTY_LEVEL_TO_IDX[n]
    return None


def build_map(shared: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    """Lay shared ideas (rows from db.list_lab_ideas) on the 7×3 grid."""
    grid = [[{"count": 0, "ideas": [], "contributors": []}
             for _ in NOVELTY_LEVELS] for _ in METHODOLOGY_TYPES]
    unplaced: List[Dict[str, Any]] = []
    for row in shared:
        idea = row.get("idea") or {}
        entry = {"id": row.get("id"), "title": row.get("idea_title") or idea.get("title") or "Untitled",
                 "username": row.get("username") or "", "user_id": row.get("user_id")}
        cell = classify(idea)
        if cell is None:
            unplaced.append(entry)
            continue
        c = grid[cell[0]][cell[1]]
        c["count"] += 1
        c["ideas"].append(entry)
        if entry["username"] and entry["username"] not in c["contributors"]:
            c["contributors"].append(entry["username"])
    gaps, crowded = [], []
    filled = 0
    for mi, m in enumerate(METHODOLOGY_TYPES):
        for ni, n in enumerate(NOVELTY_LEVELS):
            k = grid[mi][ni]["count"]
            if k:
                filled += 1
                if k >= CROWDED_AT:
                    crowded.append((m, n))
            else:
                gaps.append((m, n))
    total = len(METHODOLOGY_TYPES) * len(NOVELTY_LEVELS)
    return {
        "grid": grid, "unplaced": unplaced, "filled": filled, "cells": total,
        "coverage": filled / total, "gaps": gaps, "crowded": crowded,
        "ideas": sum(c["count"] for r in grid for c in r) + len(unplaced),
    }


# ── Licensing ────────────────────────────────────────────────────────────

def _tier(user_id: int) -> str:
    import billing
    return (billing.get_plan(user_id) or {}).get("tier") or billing.DEFAULT_TIER


def seat_limit(owner_id: int) -> int:
    """Members allowed in a lab owned by `owner_id` (-1 = unlimited)."""
    import billing
    if billing.is_exempt(owner_id):
        return -1
    from stripe_integration import TIER_LIMITS
    seats = int((TIER_LIMITS.get(_tier(owner_id)) or {}).get("seats", 1))
    return -1 if seats >= 999 else seats


def lab_licensed(lab: Dict[str, Any]) -> bool:
    import billing
    return billing.has_feature(lab["owner_id"], FEATURE)


def create_lab(user_id: int, name: str) -> Dict[str, Any]:
    import billing
    if not billing.has_feature(user_id, FEATURE):
        return {"error": billing.locked_message(FEATURE)}
    if not billing.is_exempt(user_id):
        cap = OWNED_LAB_LIMIT.get(_tier(user_id), 1)
        owned = [l for l in db.list_user_labs(user_id) if l["role"] == "owner"]
        if cap >= 0 and len(owned) >= cap:
            return {"error": f"Your plan includes {cap} lab. Enterprise has no limit."}
    return db.create_lab(user_id, name)


def join_lab(user_id: int, code: str) -> Dict[str, Any]:
    lab = db.lab_for_invite(code)
    if not lab:
        return {"error": "That invite code doesn't match a lab."}
    if db.lab_role(lab["id"], user_id):
        return {"lab_id": lab["id"], "name": lab["name"]}
    if not lab_licensed(lab):
        return {"error": "This lab's plan has lapsed. Ask its owner to renew."}
    cap = seat_limit(lab["owner_id"])
    if cap >= 0 and len(db.list_lab_members(lab["id"])) >= cap:
        return {"error": f"This lab is full ({cap} seats). Ask its owner for more seats."}
    if not db.add_lab_member(lab["id"], user_id, max_seats=cap) and not db.lab_role(lab["id"], user_id):
        return {"error": f"This lab is full ({cap} seats). Ask its owner for more seats."}
    return {"lab_id": lab["id"], "name": lab["name"]}


def share_ideas(lab_id: int, user_id: int, ideas: Iterable[Tuple[str, Dict[str, Any]]]) -> int:
    return sum(1 for title, idea in ideas if db.add_lab_idea(lab_id, user_id, title, idea))


# ── UI ───────────────────────────────────────────────────────────────────

def _label(s: str) -> str:
    return s.replace("_", " ").capitalize()


def map_html(m: Dict[str, Any]) -> str:
    """The grid as an HTML table: rows are methodologies, columns novelty."""
    head = "".join(f"<th style='padding:6px'>{_label(n)}</th>" for n in NOVELTY_LEVELS)
    rows = []
    for mi, meth in enumerate(METHODOLOGY_TYPES):
        tds = []
        for ni in range(len(NOVELTY_LEVELS)):
            c = m["grid"][mi][ni]
            if not c["count"]:
                bg, body = "#fef3c7", "<b>gap</b>"
            else:
                bg = "#bbf7d0" if c["count"] < CROWDED_AT else "#86efac"
                who = html.escape(", ".join(c["contributors"][:3]))
                titles = html.escape("; ".join(i["title"] for i in c["ideas"][:5]))
                body = f"<span title='{titles}'><b>{c['count']}</b> · {who}</span>"
            tds.append(f"<td style='padding:6px;background:{bg};color:#0f172a;"
                       f"text-align:center;border:1px solid #e2e8f0'>{body}</td>")
        rows.append(f"<tr><th style='padding:6px;text-align:left'>{_label(meth)}</th>{''.join(tds)}</tr>")
    return ("<table style='border-collapse:collapse;width:100%;font-size:13px'>"
            f"<tr><th></th>{head}</tr>{''.join(rows)}</table>")


def render_share_to_lab(st, user_id: int, title: str, idea: Dict[str, Any], key: str) -> None:
    """A "Share to lab" control for one idea; renders nothing outside a lab."""
    labs = [l for l in db.list_user_labs(user_id) if lab_licensed(l)]
    if not labs:
        return
    names = {l["name"]: l["id"] for l in labs}
    pick = (st.selectbox("Lab", list(names), key=f"{key}_lab") if len(names) > 1
            else next(iter(names)))
    if st.button(f"🧪 Share to {pick}", key=f"{key}_share"):
        if db.add_lab_idea(names[pick], user_id, title, idea):
            st.success(f"Shared to {pick}.")
        else:
            st.info(f"Already in {pick}.")


def render_lab_tab(st, user_id: int) -> None:
    import billing
    st.caption("A lab puts your group's ideas on one methodology × novelty map, "
               "so you can see what's covered and what nobody is working on. "
               "Members share ideas on purpose; joining shares nothing.")
    labs = db.list_user_labs(user_id)

    c1, c2 = st.columns(2)
    with c1:
        code = st.text_input("Join with an invite code", key="lab_join_code")
        if st.button("Join lab", key="lab_join") and code:
            r = join_lab(user_id, code)
            (st.error if "error" in r else st.success)(r.get("error") or f"Joined {r['name']}.")
            if "error" not in r:
                st.rerun()
    with c2:
        if billing.has_feature(user_id, FEATURE):
            name = st.text_input("New lab name", key="lab_new_name", max_chars=80)
            if st.button("Create lab", key="lab_create", type="primary"):
                r = create_lab(user_id, name)
                if "error" in r:
                    st.error(r["error"])
                else:
                    st.rerun()
        else:
            billing.render_locked(st, FEATURE)

    if not labs:
        return
    names = {f"{l['name']} ({l['role']})": l for l in labs}
    lab = names[st.selectbox("Lab", list(names), key="lab_pick")] if len(names) > 1 \
        else next(iter(names.values()))
    is_owner = lab["role"] == "owner"
    st.subheader(f"🧪 {lab['name']}")
    if not lab_licensed(lab):
        st.warning("This lab's plan has lapsed, so its map is hidden until the owner renews.")
        if is_owner:
            billing.render_locked(st, FEATURE)
        return

    members = db.list_lab_members(lab["id"])
    cap = seat_limit(lab["owner_id"])
    st.caption(f"{len(members)} member(s)" + (f" of {cap} seats" if cap >= 0 else ""))
    if is_owner:
        st.code(lab["invite_code"], language=None)
        if st.button("New invite code", key=f"lab_rotate_{lab['id']}"):
            db.rotate_lab_invite(user_id, lab["id"])
            st.rerun()

    bks = db.get_bookmarks(user_id)
    if bks and st.button(f"Share all {len(bks)} of my bookmarks", key=f"lab_share_all_{lab['id']}"):
        n = share_ideas(lab["id"], user_id,
                        ((b.get("idea_title") or "Untitled", b.get("idea") or {}) for b in bks))
        st.success(f"Shared {n} new idea(s).")

    m = build_map(db.list_lab_ideas(lab["id"]))
    a, b, c = st.columns(3)
    a.metric("Ideas shared", m["ideas"])
    b.metric("Cells covered", f"{m['filled']}/{m['cells']}")
    c.metric("Gaps", len(m["gaps"]))
    st.markdown(map_html(m), unsafe_allow_html=True)
    if m["gaps"] and m["ideas"]:
        st.markdown("**Nobody is working on:** " + ", ".join(
            f"{_label(x)} × {_label(y).lower()}" for x, y in m["gaps"][:8])
            + (" …" if len(m["gaps"]) > 8 else ""))
    if m["crowded"]:
        st.markdown("**Crowded:** " + ", ".join(
            f"{_label(x)} × {_label(y).lower()}" for x, y in m["crowded"]))
    if m["unplaced"]:
        st.caption(f"{len(m['unplaced'])} shared idea(s) have no methodology/novelty "
                   "label and aren't on the map.")

    with st.expander("Shared ideas"):
        for row in db.list_lab_ideas(lab["id"]):
            x, y = st.columns([5, 1])
            x.markdown(f"**{html.escape(row['idea_title'])}** · {html.escape(row['username'])}")
            if (row["user_id"] == user_id or is_owner) and \
                    y.button("Remove", key=f"lab_rm_idea_{row['id']}"):
                db.remove_lab_idea(lab["id"], user_id, row["id"])
                st.rerun()

    with st.expander("Members"):
        for mem in members:
            x, y = st.columns([5, 1])
            x.markdown(f"{html.escape(mem['username'])} · {mem['role']}")
            if mem["role"] != "owner" and (is_owner or mem["user_id"] == user_id):
                label = "Leave" if mem["user_id"] == user_id else "Remove"
                if y.button(label, key=f"lab_rm_mem_{lab['id']}_{mem['user_id']}"):
                    db.remove_lab_member(lab["id"], mem["user_id"])
                    st.rerun()
        if is_owner and st.button("Delete lab", key=f"lab_delete_{lab['id']}"):
            db.delete_lab(user_id, lab["id"])
            st.rerun()
