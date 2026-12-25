"""
page_jump.py — bring one spot of the page into view, once per event.

Streamlit keeps the old scroll position when the page changes, so after a
sign-up, a second topic or a "Load" the visitor was left at the bottom.

    ask(ss, close_sidebar=False)  → remember that the next land() should move the page
    land(st, topic="")            → mark this spot; moves the page here if asked since the last call

The page does not move while the visitor is typing something else, and stops
trying as soon as they scroll, press or type.
"""
from __future__ import annotations

import json
import re
from typing import Any

KEY = "_page_jump"
COUNT = "_page_jump_n"

_JS = """<div id="%(id)s" style="scroll-margin-top:72px;height:1px"></div><script>(function(){
var want=%(topic)s, close=%(close)s, stop=false;
function norm(s){return String(s||'').replace(/\\s+/g,' ').trim().toLowerCase()}
['wheel','touchmove','pointerdown','keydown'].forEach(function(e){
  window.addEventListener(e,function(){stop=true},{once:true,passive:true,capture:true})});
function typing(){var a=document.activeElement;
  if(!a||!/^(INPUT|TEXTAREA)$/.test(a.tagName)||/^(password|radio|checkbox|range|button|submit|file)$/.test(a.type))return false;
  var v=norm(a.value);return !!v&&v!==want}
function go(){if(stop)return;
  if(close&&window.innerWidth<=768){close=false;
    var s=document.querySelector('[data-testid="stSidebar"]'), b=s&&s.querySelector('[data-testid="stSidebarCollapseButton"] button');
    if(b&&s.getAttribute('aria-expanded')!=='false'&&s.getBoundingClientRect().right>40)b.click()}
  var el=document.getElementById('%(id)s');
  if(el&&!typing())el.scrollIntoView({block:'start'})}
go();[150,500,1200].forEach(function(ms){setTimeout(go,ms)})})()</script>"""


def ask(ss: Any, close_sidebar: bool = False) -> None:
    ss[KEY] = {"close": bool(close_sidebar)}


def script(n: int, topic: str = "", close_sidebar: bool = False) -> str:
    want = re.sub(r"\s+", " ", str(topic or "")).strip().lower()
    return _JS % {"id": f"ig-jump-{int(n)}", "topic": json.dumps(want).replace("<", "\\u003c"),
                  "close": "true" if close_sidebar else "false"}


def land(st: Any, topic: str = "") -> bool:
    """The slot is always there, so the elements after it keep their place."""
    try:
        slot = st.empty()
        ss = st.session_state
        want = ss.get(KEY)
        if not want:
            return False
        ss[KEY] = None
        ss[COUNT] = n = int(ss.get(COUNT) or 0) + 1
        slot.html(script(n, topic, bool(want.get("close"))), unsafe_allow_javascript=True)
        return True
    except Exception as e:  # noqa: BLE001 - the page still works without the move
        if type(e).__name__ in ("RerunException", "StopException"):
            raise
        return False
