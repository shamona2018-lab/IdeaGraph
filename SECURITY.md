# SECURITY

## URGENT: Rotate exposed API keys

The values in `.env` have been visible in your local working copy and any
backups/prior-tool contexts. Before putting this repo on GitHub or any
shared surface, rotate:

### 1. DeepSeek
1. Go to https://platform.deepseek.com/api_keys
2. Revoke the key starting with `sk-fb2bd69b...`
3. Generate a new key
4. Update `DEEPSEEK_API_KEY` in your local `.env`

### 2. Azure AI
1. Open the Azure portal → your AI service resource `ai-nlp26-2003-resource`
2. "Keys and Endpoint" → click **"Regenerate Key 1"**
3. Update `AZURE_API_KEY` in your local `.env`

### 3. Before any `git init` / push
- `.gitignore` already excludes `.env` (do **not** remove that rule)
- Verify: `git check-ignore -v .env` should print the ignore rule
- If you've already pushed `.env` anywhere, use
  [git-filter-repo](https://github.com/newren/git-filter-repo)
  to purge it from history — a force-push alone is not enough

## Production secret management

Once you're past local development:

- **Never** ship `.env` in a Docker image — `.dockerignore` already excludes it
- Inject secrets at runtime via:
  - Docker Swarm: `docker secret create ...`
  - Kubernetes: `Secret` resources + `envFrom: secretRef`
  - AWS/GCP/Azure: Secrets Manager / Secret Manager / Key Vault
- Rotate all secrets every 90 days minimum
- Scope keys per environment (dev keys ≠ staging keys ≠ prod keys)

## Security posture implemented in this codebase

| Control | Where | Status |
|---|---|---|
| Password strength (≥12 chars, letter+digit, blacklist) | `production_optimization.validate_password` + `auth_ui.py` | ✓ |
| Cryptographic session tokens (256-bit, 7-day TTL, SHA-256 hash check) | `auth_ui._save_remember_token` | ✓ |
| Failed sign-ins capped (10 per 15 min per username and address, 100 per username) | `auth_ui.show_auth_page` | ✓ |
| New accounts capped (`IDEAGRAPH_SIGNUPS_PER_ADDRESS`, default 50; `IDEAGRAPH_SIGNUPS_PER_HOUR`, default 1000) | `auth_ui.show_auth_page` | ✓ |
| AI-written experiment code not run on shared servers (`IDEAGRAPH_RUN_CODE`) | `sandbox.run_code_allowed` | ✓ |
| Budget, user, model and counters kept per run | `run_context.py` | ✓ |
| `X-Forwarded-For` ignored unless `API_TRUST_PROXY=1` | `api.py::_client_ip`, `auth_ui._visitor_address` | ✓ |
| Prompt-injection detection on topic input | `production_optimization._INJECTION_PATTERNS` | ✓ |
| Per-tier budget + iteration hard caps | `production_optimization.validate_run_input` | ✓ |
| API rate limiting (sliding window + token bucket) | `production_optimization.RateLimiter` | ✓ |
| CORS allowlist (env-configurable, no `*`) | `api.py::_ALLOWED_ORIGINS` | ✓ |
| Optional API bearer token (constant-time compare) | `api.py::_require_auth` | ✓ |
| Atomic subscription-quota enforcement | `production_optimization.QuotaEnforcer` | ✓ |
| Circuit breaker per LLM provider | `production_optimization.CircuitBreaker` | ✓ |
| Global + per-user concurrency caps | `production_optimization.ConcurrencyGuard` | ✓ |
| Per-user / per-run cost attribution + hard cap | `production_optimization.CostTracker` | ✓ |
| Structured JSON logs with secret redaction | `observability.StructuredLogger` | ✓ |
| Prometheus metrics endpoint (`/metrics`) | `api.py` | ✓ |
| Docker non-root runtime user | `Dockerfile` (uid 1000) | ✓ |
| `.env` excluded from git + Docker builds | `.gitignore` + `.dockerignore` | ✓ |
| Pytest suite (74 tests, passes in <5s) | `tests/` | ✓ |

## Still open (requires infrastructure work)

- `sandbox.py` is not an isolation boundary. With `IDEAGRAPH_RUN_CODE=1` the AI-written code runs as
  the server's own user and can read its keys, files and database. Turn it on only on a machine
  whose users you trust, until experiments run in a separate container
- The database is SQLite only; nothing reads a `DATABASE_URL`
- Runs live in the memory of the process that started them (background threads, no queue service),
  so the app and the API each run as one process
- Replace Streamlit frontend with React/Next.js for multi-server horizontal scale
- 2FA / TOTP for paid accounts
- SSO (Google / GitHub / SAML) — required for enterprise sales
- SOC 2 + GDPR audit
- External penetration test before public launch

## Reporting vulnerabilities

If you discover a vulnerability, email security@ideagraph.example.com (replace
with real address before launch). Do not file public GitHub issues for security
problems.
