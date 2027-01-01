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

Production-hardening checks: visitors never see tracebacks
(.streamlit/config.toml client.showErrorDetails), XSRF protection stays on,
per-user run limits (IDEAGRAPH_RUNS_PER_HOUR, enforced by run_guard.py) are
not disabled, and .dockerignore keeps .env, the local database and session
tokens out of the image.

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
import re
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
# Paths that must never be copied into the Docker image (secrets, per-user
# state, the local database). Checked against .dockerignore.
DOCKER_MUST_EXCLUDE = (".env", "data/ideagraph.db", "data/.session_recovery.json",
                       "data/.remember_token.json")
HIDDEN_ERROR_DETAILS = {"none", "type"}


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


DEFAULT_LOCAL_MODEL = "qwen3.5:9b"   # mirrors config._DEFAULT_MODELS["local"]


def _installed_models(resp: Any) -> Optional[List[str]]:
    """Model names in a /models answer; None when it cannot be read."""
    try:
        return [str(m["id"]) for m in resp.json()["data"]]
    except Exception:  # noqa: BLE001
        return None


def check_local_server(env: Mapping[str, str], get: Any = None) -> Check:
    """IDEAGRAPH_PROVIDER=local: is an OpenAI-compatible server answering,
    and does it have the chosen model?"""
    model = (env.get("IDEAGRAPH_MODEL") or "").strip() or DEFAULT_LOCAL_MODEL
    base = (env.get("LOCAL_LLM_BASE_URL") or "http://localhost:11434/v1").rstrip("/")
    try:
        if get is None:
            import requests
            get = requests.get
        r = get(f"{base}/models", timeout=3)
        if getattr(r, "status_code", None) == 200:
            names = _installed_models(r)
            # Ollama lists `name` as `name:latest`.
            if names is not None and not {model.lower(), f"{model}:latest".lower()} & {n.lower() for n in names}:
                return Check("provider", WARN, f"Model '{model}' is not installed on the local server",
                             f"Installed: {', '.join(names[:8]) or 'none'}",
                             f"With Ollama: `ollama pull {model}`, or set IDEAGRAPH_MODEL to an installed name")
            return Check("provider", PASS, f"Local model server reachable at {base}")
        detail = f"HTTP {getattr(r, 'status_code', '?')} from {base}/models"
    except Exception as e:
        detail = f"{type(e).__name__} reaching {base}/models"
    return Check("provider", WARN, "Local model server not reachable", detail,
                 f"Start it (for Ollama: `ollama serve`, then `ollama pull {model}`) "
                 "or set LOCAL_LLM_BASE_URL")


ANTHROPIC_DIRECT = "https://api.anthropic.com"


def check_anthropic_base_url(env: Mapping[str, str], production: bool = False) -> Check:
    """Where a Claude key is sent. Unset, the app sends it to the third-party
    proxy in claude_provider.DEFAULT_BASE_URL, not to Anthropic."""
    try:
        from claude_provider import DEFAULT_BASE_URL as default
    except Exception:  # noqa: BLE001
        default = ANTHROPIC_DIRECT
    url = ((env.get("ANTHROPIC_BASE_URL") or "").strip() or default).rstrip("/")
    if url == ANTHROPIC_DIRECT:
        return Check("anthropic_url", PASS, "Claude key goes straight to api.anthropic.com")
    return Check("anthropic_url", FAIL if production else WARN,
                 f"Claude key is sent to {url}, not to Anthropic",
                 "A key from console.anthropic.com is rejected there, and the key leaves your control.",
                 f"Set ANTHROPIC_BASE_URL={ANTHROPIC_DIRECT} in .env (or the host's settings)")


def check_provider(env: Mapping[str, str], production: bool = False) -> List[Check]:
    out: List[Check] = []
    provider = (env.get("IDEAGRAPH_PROVIDER") or "").strip().lower()
    defaulted = not provider
    if defaulted:
        provider = DEFAULT_PROVIDER
    if provider == "local":
        # Local OpenAI-compatible server: no key, just needs to be running.
        out.append(check_local_server(env))
    else:
        names = PROVIDER_KEYS.get(provider)
        if names is None:
            out.append(Check("provider", FAIL, f"Unknown provider '{provider}'",
                             f"Known: {', '.join(sorted(set(PROVIDER_KEYS) | {'local'}))}",
                             "Fix IDEAGRAPH_PROVIDER in .env"))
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
    if provider in ("anthropic", "claude"):
        out.append(check_anthropic_base_url(env, production))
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
                 "No ADMIN_USER_IDS set" if production else "Admin ids not set (user 1 is admin on a single-user local install)",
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


def _load_toml(path: Path) -> Dict[str, Any]:
    try:
        import tomllib  # Python 3.11+
    except ModuleNotFoundError:  # pragma: no cover
        import tomli as tomllib  # type: ignore
    with open(path, "rb") as fh:
        return tomllib.load(fh)


def check_streamlit_config(root: Path, env: Mapping[str, str], production: bool) -> List[Check]:
    """Visitors must not see tracebacks; XSRF protection must stay on."""
    out: List[Check] = []
    path = root / ".streamlit" / "config.toml"
    cfg: Dict[str, Any] = {}
    if path.exists():
        try:
            cfg = _load_toml(path)
        except Exception as e:  # noqa: BLE001
            return [Check("st:config", FAIL, ".streamlit/config.toml does not parse",
                          f"{type(e).__name__}: {str(e)[:120]}", "Fix the TOML syntax")]
    bad = FAIL if production else WARN
    # Env vars override config.toml (Streamlit reads STREAMLIT_<SECTION>_<OPTION>).
    details = env.get("STREAMLIT_CLIENT_SHOW_ERROR_DETAILS")
    source = "STREAMLIT_CLIENT_SHOW_ERROR_DETAILS"
    if details is None:
        details, source = cfg.get("client", {}).get("showErrorDetails", "full"), "config.toml"
    details_s = str(details).strip().strip('"').lower()
    if details_s in HIDDEN_ERROR_DETAILS:
        out.append(Check("st:errors", PASS, f"Error details hidden from visitors ({details_s})"))
    else:
        out.append(Check("st:errors", bad, "Visitors would see tracebacks",
                         f"client.showErrorDetails = {details_s} (from {source}).",
                         'Set showErrorDetails = "none" under [client] in .streamlit/config.toml '
                         "and unset STREAMLIT_CLIENT_SHOW_ERROR_DETAILS in production"))
    xsrf = env.get("STREAMLIT_SERVER_ENABLE_XSRF_PROTECTION")
    xsrf_on = (str(xsrf).strip().lower() not in {"false", "0", "no"} if xsrf is not None
               else cfg.get("server", {}).get("enableXsrfProtection", True) is not False)
    out.append(Check("st:xsrf", PASS, "XSRF protection on") if xsrf_on else
               Check("st:xsrf", bad, "XSRF protection is off", "",
                     "Remove enableXsrfProtection = false / STREAMLIT_SERVER_ENABLE_XSRF_PROTECTION"))
    return out


def _env_limit(env: Mapping[str, str], name: str) -> Optional[int]:
    raw = (env.get(name) or "").strip()
    if not raw:
        return None
    try:
        return int(float(raw))
    except ValueError:
        return None


def check_rate_limit(env: Mapping[str, str], production: bool) -> Check:
    """run_guard's per-user run limit should be on for a public deployment."""
    import run_guard
    effective = {k: run_guard.runs_per_hour(k, env) for k in ("swarm", "pipeline")}
    disabled = [k for k, v in effective.items() if v <= 0]
    if not disabled:
        shown = ", ".join(f"{k} {v}/h" for k, v in effective.items())
        return Check("ratelimit", PASS, f"Per-user run limits on ({shown})")
    return Check("ratelimit", WARN if production else PASS,
                 f"Run limit disabled for: {', '.join(disabled)}",
                 "One visitor could spend your whole LLM budget." if production else "Fine for local use.",
                 "Set IDEAGRAPH_RUNS_PER_HOUR (default 30) to a positive number in production")


def _dockerignore_regex(pattern: str) -> "re.Pattern[str]":
    out, i = "", 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out += "(?:.*/)?"
            i += 3
        elif pattern.startswith("**", i):
            out += ".*"
            i += 2
        elif pattern[i] == "*":
            out += "[^/]*"
            i += 1
        elif pattern[i] == "?":
            out += "[^/]"
            i += 1
        else:
            out += re.escape(pattern[i])
            i += 1
    return re.compile(out + r"\Z")


def dockerignore_excludes(rules: Iterable[str], rel: str) -> bool:
    """Approximate Docker's .dockerignore matching (root-anchored, last rule
    wins, a matching directory excludes its contents)."""
    parts = rel.strip("/").split("/")
    candidates = ["/".join(parts[:n]) for n in range(1, len(parts) + 1)]
    excluded = False
    for line in rules:
        pat = line.strip()
        if not pat or pat.startswith("#"):
            continue
        negate = pat.startswith("!")
        pat = pat[1:] if negate else pat
        pat = pat.strip().strip("/")
        if pat.startswith("./"):
            pat = pat[2:]
        rx = _dockerignore_regex(pat)
        if any(rx.match(c) for c in candidates):
            excluded = not negate
    return excluded


def check_dockerignore(root: Path, production: bool) -> Check:
    if not (root / "Dockerfile").exists():
        return Check("dockerignore", PASS, "No Dockerfile; .dockerignore not needed")
    path = root / ".dockerignore"
    bad = FAIL if production else WARN
    if not path.exists():
        return Check("dockerignore", bad, "No .dockerignore next to the Dockerfile",
                     "`COPY . /app` would bake .env and the local database into the image.",
                     "Restore .dockerignore (it must list .env and **/*.db)")
    rules = path.read_text(encoding="utf-8", errors="replace").splitlines()
    leaks = [rel for rel in DOCKER_MUST_EXCLUDE if not dockerignore_excludes(rules, rel)]
    if not leaks:
        return Check("dockerignore", PASS, ".dockerignore keeps secrets and local data out of the image")
    return Check("dockerignore", bad, ".dockerignore lets private files into the image", ", ".join(leaks),
                 "Add .env, **/*.db, data/.session_recovery.json and data/.remember_token.json to .dockerignore")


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
    checks += check_provider(env, production)
    checks.append(check_database(root))
    checks += check_writable(root)
    checks.append(check_public_url(env, production))
    checks.append(check_admin(env, production))
    checks.append(check_billing(env))
    checks += check_secret_hygiene(root)
    checks += check_streamlit_config(root, env, production)
    checks.append(check_rate_limit(env, production))
    checks.append(check_dockerignore(root, production))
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
