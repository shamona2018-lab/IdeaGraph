"""
preflight.py — publish-readiness check for IdeaGraph.

Run it before you put the app online:

    python preflight.py                 # local / development checks
    python preflight.py --production    # stricter: public URL, secrets, admin
    python preflight.py --network       # also probe the literature APIs
    python preflight.py --json          # machine-readable output

Every check is PASS, WARN or FAIL with a one-line fix. Exit code is 1 when
any check FAILs (2 when --strict and anything WARNs), so it slots into CI
and container entrypoints.

The checks never print secret values, only whether they are set.

Public API:
    run_checks(production=False, network=False, env=None, root=None) → List[Check]
    Check (dataclass)  ·  summarize(checks) → dict  ·  main(argv) → int
"""
from __future__ import annotations

import argparse
import importlib
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional

PASS, WARN, FAIL = "PASS", "WARN", "FAIL"

REQUIRED_MODULES = (
    "streamlit", "plotly", "requests", "numpy", "networkx", "dotenv", "fastapi",
)
OPTIONAL_MODULES = {
    "sentence_transformers": "dense semantic novelty + prior-art similarity (falls back to lexical)",
    "stripe": "paid plans via Stripe Checkout",
    "pyvis": "interactive graph explorer",
    "docx": "Word export",
}
DEFAULT_PROVIDER = "deepseek"   # mirrors config.PROVIDER's fallback
# Env var names each provider accepts, first = preferred. Mirrors
# claude_provider._provider_credentials; that resolver is also consulted
# directly below so a drift here can only affect the printed fix text.
PROVIDER_KEYS: Dict[str, tuple] = {
    "deepseek": ("DEEPSEEK_API_KEY",), "openai": ("OPENAI_API_KEY",), "groq": ("GROQ_API_KEY",),
    "gemini": ("GEMINI_API_KEY",), "azure": ("AZURE_API_KEY",),
    "anthropic": ("ANTHROPIC_API_KEY",), "claude": ("ANTHROPIC_API_KEY",),
    "kimi": ("KIMI_API_KEY", "MOONSHOT_API_KEY"), "xai": ("GROK_API_KEY", "XAI_API_KEY"),
}
LITERATURE_HOSTS = ("export.arxiv.org", "api.semanticscholar.org", "api.openalex.org")
SECRET_FILES = ("data/.session_recovery.json", "data/.remember_token.json", ".env")


@dataclass
class Check:
    id: str
    status: str
    title: str
    detail: str = ""
    fix: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _looks_placeholder(value: str) -> bool:
    v = (value or "").strip().lower()
    return (not v) or "xxxx" in v or "placeholder" in v or v in {"changeme", "your-key", "sk-..."}


def _git_tracked(root: Path, rel: str) -> Optional[bool]:
    """True/False if git answers; None when git is unavailable or not a repo."""
    try:
        r = subprocess.run(
            ["git", "-C", str(root), "ls-files", "--error-unmatch", rel],
            capture_output=True, text=True, timeout=10,
        )
    except Exception:
        return None
    if r.returncode == 0:
        return True
    if "did not match" in (r.stderr or "") or r.returncode == 1:
        return False
    return None


# ── Individual checks ────────────────────────────────────────────────────────

def check_python() -> Check:
    v = sys.version_info
    ok = (v.major, v.minor) >= (3, 10)
    return Check("python", PASS if ok else FAIL, f"Python {v.major}.{v.minor}.{v.micro}",
                 "" if ok else "IdeaGraph needs Python 3.10 or newer.",
                 "" if ok else "Install Python 3.12 (the Dockerfile uses python:3.12-slim).")


def check_required_modules() -> Check:
    missing = [m for m in REQUIRED_MODULES if importlib.util.find_spec(m) is None]
    if not missing:
        return Check("deps", PASS, "Required packages installed")
    return Check("deps", FAIL, "Required packages missing", ", ".join(missing),
                 "pip install -r requirements.txt")


def check_optional_modules() -> List[Check]:
    out: List[Check] = []
    for m, why in OPTIONAL_MODULES.items():
        present = importlib.util.find_spec(m) is not None
        out.append(Check(f"opt:{m}", PASS if present else WARN,
                         f"Optional: {m}", why if not present else "",
                         "" if present else f"pip install {m if m != 'docx' else 'python-docx'}"))
    return out


def _app_resolved_key(provider: str) -> str:
    """Ask claude_provider for the key it would actually use (reads the
    process environment + config). Empty string when unavailable."""
    if provider in ("anthropic", "claude"):
        return os.getenv("ANTHROPIC_API_KEY", "")
    try:
        from claude_provider import _provider_credentials
        return _provider_credentials(provider)[0] or ""
    except Exception:
        return ""


def check_provider(env: Mapping[str, str]) -> List[Check]:
    out: List[Check] = []
    provider = (env.get("IDEAGRAPH_PROVIDER") or "").strip().lower()
    defaulted = not provider
    if defaulted:
        provider = DEFAULT_PROVIDER
    names = PROVIDER_KEYS.get(provider)
    if names is None:
        out.append(Check("provider", FAIL, f"Unknown provider '{provider}'",
                         f"Known: {', '.join(sorted(set(PROVIDER_KEYS)))}", "Fix IDEAGRAPH_PROVIDER in .env"))
        return out
    key = next((env.get(n) or "" for n in names if not _looks_placeholder(env.get(n) or "")), "")
    if not key:
        key = _app_resolved_key(provider)
    if _looks_placeholder(key):
        out.append(Check("provider", FAIL, f"Provider '{provider}' has no usable API key",
                         f"{' / '.join(names)} is empty or still the placeholder.",
                         f"Paste a real key into {names[0]} in .env"))
    else:
        label = f"Provider '{provider}' configured"
        if defaulted:
            out.append(Check("provider", WARN, label + " by default",
                             "IDEAGRAPH_PROVIDER is unset; the app falls back to deepseek.",
                             "Set IDEAGRAPH_PROVIDER explicitly so the choice is visible"))
        else:
            out.append(Check("provider", PASS, label))
    if not (env.get("IDEAGRAPH_MODEL") or "").strip():
        out.append(Check("model", WARN, "IDEAGRAPH_MODEL not set", "The provider default model will be used.",
                         "Set IDEAGRAPH_MODEL explicitly so runs are reproducible"))
    return out


def check_database(root: Path) -> Check:
    try:
        sys.path.insert(0, str(root))
        import db  # noqa: WPS433
        db.init_db()
        return Check("db", PASS, "Database schema initialised")
    except Exception as e:  # noqa: BLE001
        return Check("db", FAIL, "Database initialisation failed", f"{type(e).__name__}: {str(e)[:160]}",
                     "Check DATABASE_URL / that the data/ directory is writable")


def check_writable(root: Path) -> List[Check]:
    out: List[Check] = []
    for rel in ("data", "output"):
        p = root / rel
        try:
            p.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=p, delete=True):
                pass
            out.append(Check(f"write:{rel}", PASS, f"{rel}/ is writable"))
        except Exception as e:  # noqa: BLE001
            out.append(Check(f"write:{rel}", FAIL, f"{rel}/ is not writable", str(e)[:120],
                             f"chown or chmod {rel}/ for the app user"))
    return out


def check_public_url(env: Mapping[str, str], production: bool) -> Check:
    url = (env.get("APP_BASE_URL") or "").strip()
    local = (not url) or "localhost" in url or "127.0.0.1" in url
    if production and local:
        return Check("url", FAIL, "APP_BASE_URL still points at localhost",
                     "Share links, Stripe return URLs and OpenGraph tags will be wrong online.",
                     "Set APP_BASE_URL=https://your-domain in .env")
    if production and not url.startswith("https://"):
        return Check("url", WARN, "APP_BASE_URL is not https", url, "Serve behind TLS and use https://")
    return Check("url", PASS, f"APP_BASE_URL = {url or '(unset, local default)'}")


def check_admin(env: Mapping[str, str], production: bool) -> Check:
    ids = (env.get("ADMIN_USER_IDS") or "").strip()
    if ids:
        return Check("admin", PASS, "Admin user ids configured")
    return Check("admin", WARN if production else PASS,
                 "No ADMIN_USER_IDS set" if production else "Admin ids not set (fine locally)",
                 "Nobody can open the admin dashboard, change providers or comp plans." if production else "",
                 "Set ADMIN_USER_IDS=1 (comma-separated user ids) after registering your account")


def check_billing(env: Mapping[str, str]) -> Check:
    sk = env.get("STRIPE_SECRET_KEY") or ""
    if not sk:
        return Check("billing", PASS, "Stripe not configured (free tier only)")
    prices = [k for k in ("STRIPE_PRICE_PRO", "STRIPE_PRICE_TEAM", "STRIPE_PRICE_ENTERPRISE") if env.get(k)]
    if len(prices) < 3:
        return Check("billing", WARN, "Stripe key set but price ids incomplete",
                     f"{len(prices)}/3 price ids present.", "Add STRIPE_PRICE_PRO / _TEAM / _ENTERPRISE from the Stripe dashboard")
    live = sk.startswith("sk_live_")
    return Check("billing", PASS, f"Stripe configured ({'live' if live else 'test'} mode, 3 prices)")


def check_secret_hygiene(root: Path) -> List[Check]:
    out: List[Check] = []
    for rel in SECRET_FILES:
        tracked = _git_tracked(root, rel)
        if tracked is True:
            out.append(Check(f"secret:{rel}", FAIL, f"{rel} is committed to git",
                             "This file holds credentials or session tokens.",
                             f"git rm --cached {rel} && echo '{rel}' >> .gitignore && rotate the token"))
        elif tracked is False:
            out.append(Check(f"secret:{rel}", PASS, f"{rel} not tracked by git"))
    return out


def check_network(hosts: Iterable[str] = LITERATURE_HOSTS, timeout: float = 8.0) -> List[Check]:
    out: List[Check] = []
    try:
        import requests
    except Exception:
        return [Check("net", WARN, "requests not installed; skipped network probe")]
    for h in hosts:
        try:
            r = requests.get(f"https://{h}/", timeout=timeout)
            ok = r.status_code < 500
            out.append(Check(f"net:{h}", PASS if ok else WARN, f"{h} reachable (HTTP {r.status_code})"))
        except Exception as e:  # noqa: BLE001
            out.append(Check(f"net:{h}", WARN, f"{h} unreachable", type(e).__name__,
                             "Prior-art reports need this host; allow it in your firewall / proxy"))
    return out


# ── Orchestration ────────────────────────────────────────────────────────────

def run_checks(production: bool = False, network: bool = False,
               env: Optional[Mapping[str, str]] = None, root: Optional[Path] = None) -> List[Check]:
    root = Path(root or Path(__file__).resolve().parent)
    if env is None:
        try:
            from dotenv import dotenv_values
            merged = dict(dotenv_values(root / ".env"))
            merged.update(os.environ)
            env = merged
        except Exception:
            env = dict(os.environ)
    checks: List[Check] = [check_python(), check_required_modules()]
    checks += check_optional_modules()
    checks += check_provider(env)
    checks.append(check_database(root))
    checks += check_writable(root)
    checks.append(check_public_url(env, production))
    checks.append(check_admin(env, production))
    checks.append(check_billing(env))
    checks += check_secret_hygiene(root)
    if network:
        checks += check_network()
    return checks


def summarize(checks: List[Check]) -> Dict[str, Any]:
    return {
        "pass": sum(1 for c in checks if c.status == PASS),
        "warn": sum(1 for c in checks if c.status == WARN),
        "fail": sum(1 for c in checks if c.status == FAIL),
        "ready": not any(c.status == FAIL for c in checks),
    }


def _print_table(checks: List[Check]) -> None:
    icon = {PASS: "✅", WARN: "⚠️ ", FAIL: "❌"}
    for c in checks:
        line = f"{icon[c.status]} {c.title}"
        if c.detail:
            line += f"  — {c.detail}"
        print(line)
        if c.fix and c.status != PASS:
            print(f"      fix: {c.fix}")


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="IdeaGraph publish-readiness check")
    ap.add_argument("--production", action="store_true", help="stricter checks for a public deployment")
    ap.add_argument("--network", action="store_true", help="probe the literature APIs")
    ap.add_argument("--strict", action="store_true", help="exit 2 on warnings too")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    args = ap.parse_args(argv)
    checks = run_checks(production=args.production, network=args.network)
    s = summarize(checks)
    if args.json:
        print(json.dumps({"summary": s, "checks": [c.to_dict() for c in checks]}, indent=2))
    else:
        _print_table(checks)
        verdict = "READY" if s["ready"] else "NOT READY"
        print(f"\n{verdict}: {s['pass']} pass · {s['warn']} warn · {s['fail']} fail")
    if s["fail"]:
        return 1
    if args.strict and s["warn"]:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
