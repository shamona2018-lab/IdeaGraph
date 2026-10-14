"""
stripe_integration.py - Stripe subscription management for IdeaGraph.

Operates in TEST MODE by default (Stripe `sk_test_...` keys). Flip to live
when you're ready by swapping the keys in .env. Uses the **return-flow
polling** model — no webhook server required:

    User clicks "Upgrade to Pro" in IdeaGraph
       → server creates a Checkout Session
       → user redirected to checkout.stripe.com (hosted page)
       → on success/cancel, Stripe redirects back to APP_BASE_URL with
         ?checkout=success&session_id=cs_test_... (or ?checkout=cancel)
       → app.py reads the query param, calls verify_and_apply_checkout()
         which polls Stripe via stripe.checkout.Session.retrieve() and
         persists the new subscription via db.update_subscription()

This avoids the need for a publicly-reachable webhook URL — works fine
on localhost. The trade-off: if the user closes their browser before
returning, we never finalize. A nightly reconciliation job
(`reconcile_stripe_subscriptions()`) catches stragglers.

Subscription tiers and prices live in `billing.PLANS`. The price IDs
themselves (created in Stripe Dashboard → Products) live in env vars
STRIPE_PRICE_PRO / STRIPE_PRICE_TEAM / STRIPE_PRICE_ENTERPRISE.

Setup:
  1. Create Stripe account at https://stripe.com (free)
  2. Get test mode API keys from https://dashboard.stripe.com/test/apikeys
  3. Set env vars in .env:
        STRIPE_SECRET_KEY=sk_test_...
        STRIPE_PUBLIC_KEY=pk_test_...
        APP_BASE_URL=http://localhost:8510
  4. Create products in Stripe dashboard at /test/products:
        Pro ($15/mo recurring)
        Team ($49/mo recurring)
        Enterprise ($299/mo recurring)
  5. Copy the resulting price_... IDs into .env:
        STRIPE_PRICE_PRO=price_...
        STRIPE_PRICE_TEAM=price_...
        STRIPE_PRICE_ENTERPRISE=price_...
  6. Restart Streamlit.

Test cards (in TEST MODE only):
  4242 4242 4242 4242  → succeeds
  4000 0000 0000 9995  → declined (insufficient funds)
  4000 0027 6000 3184  → requires authentication (3DS)

Usage:
  from stripe_integration import create_checkout_session, get_tier_limits
  checkout_url = create_checkout_session(user_id, "pro", customer_email)
"""

from __future__ import annotations

import os
from typing import Any, Dict, Optional

try:
    import stripe
    HAS_STRIPE = True
except ImportError:
    HAS_STRIPE = False

import billing
import db


# ── Configuration ─────────────────────────────────────────────────────────────

STRIPE_SECRET_KEY = os.getenv("STRIPE_SECRET_KEY", "")
STRIPE_PUBLIC_KEY = os.getenv("STRIPE_PUBLIC_KEY", "")
STRIPE_WEBHOOK_SECRET = os.getenv("STRIPE_WEBHOOK_SECRET", "")

APP_BASE_URL = os.getenv("APP_BASE_URL", "http://localhost:8510")

PRICE_IDS = {
    "pro": os.getenv("STRIPE_PRICE_PRO", ""),
    "team": os.getenv("STRIPE_PRICE_TEAM", ""),
    "enterprise": os.getenv("STRIPE_PRICE_ENTERPRISE", ""),
}

# One-time prices for billing.CREDIT_PACKS, keyed by pack id.
CREDIT_PRICE_IDS = {
    "runs_20": os.getenv("STRIPE_PRICE_CREDITS_20", ""),
    "runs_60": os.getenv("STRIPE_PRICE_CREDITS_60", ""),
}


TIER_LIMITS = {
    "free": {
        "runs_per_month": 3,
        "max_ideas_per_run": 10,
        "watermark": True,
        "api_access": False,
        "priority_support": False,
        "seats": 1,
        "price_usd": 0,
    },
    "pro": {
        "runs_per_month": 999,
        "max_ideas_per_run": 50,
        "watermark": False,
        "api_access": False,
        "priority_support": True,
        "seats": 1,
        "price_usd": 15,
    },
    "team": {
        "runs_per_month": 999,
        "max_ideas_per_run": 100,
        "watermark": False,
        "api_access": True,
        "priority_support": True,
        "seats": 5,
        "price_usd": 49,
    },
    "enterprise": {
        "runs_per_month": 99999,
        "max_ideas_per_run": 200,
        "watermark": False,
        "api_access": True,
        "priority_support": True,
        "seats": 999,
        "price_usd": 299,
    },
}


# Run counts and prices come from billing.PLANS so the pricing page, the
# account page and the quota check can't drift apart again. -1 = unlimited.
for _tier, _limits in TIER_LIMITS.items():
    _limits["runs_per_month"] = billing.monthly_run_limit(_tier)
    _limits["price_usd"] = billing.PLANS[_tier].price_usd_monthly


def runs_label(tier: str) -> str:
    """'5 runs per month' / 'Unlimited runs' for the given tier."""
    limit = billing.monthly_run_limit(tier)
    return "Unlimited runs" if limit < 0 else f"{limit} runs per month"


def is_configured() -> bool:
    """Check if Stripe is configured with API keys."""
    return HAS_STRIPE and bool(STRIPE_SECRET_KEY)


def _init_stripe() -> None:
    if HAS_STRIPE and STRIPE_SECRET_KEY:
        stripe.api_key = STRIPE_SECRET_KEY


def get_tier_limits(tier: str) -> Dict[str, Any]:
    """Get limits for a subscription tier."""
    return TIER_LIMITS.get(tier, TIER_LIMITS["free"])


def get_user_tier(user_id: int) -> str:
    """Get current user's tier."""
    sub = db.get_user_subscription(user_id)
    return sub.get("tier", "free") if sub else "free"


def can_run_pipeline(user_id: int) -> tuple:
    """
    Check if user can run another pipeline.
    Returns (allowed: bool, reason: str).
    """
    sub = db.get_user_subscription(user_id) or {}
    tier = sub.get("tier", "free")
    runs = sub.get("runs_this_month", 0)
    limit = billing.effective_run_limit(user_id, tier)

    if limit < 0:
        return True, f"{runs} runs used this month ({tier.title()} plan, unlimited)"
    if runs >= limit:
        return False, f"You've used {runs}/{limit} runs this month on the {tier.title()} plan. Upgrade for more."
    return True, f"{runs}/{limit} runs used this month ({tier.title()} plan)"


def create_checkout_session(
    user_id: int, tier: str, customer_email: str = "",
) -> Optional[str]:
    """
    Create a Stripe Checkout session for subscription.
    Returns the checkout URL, or None if Stripe is not configured.
    """
    if not is_configured():
        return None

    if tier not in PRICE_IDS or not PRICE_IDS[tier]:
        return None

    _init_stripe()

    try:
        session = stripe.checkout.Session.create(
            payment_method_types=["card"],
            line_items=[{
                "price": PRICE_IDS[tier],
                "quantity": 1,
            }],
            mode="subscription",
            customer_email=customer_email or None,
            success_url=(
                f"{APP_BASE_URL}/?checkout=success"
                f"&tier={tier}&session_id={{CHECKOUT_SESSION_ID}}"
            ),
            cancel_url=f"{APP_BASE_URL}/?checkout=cancel",
            metadata={"user_id": str(user_id), "tier": tier},
            client_reference_id=str(user_id),
        )
        return session.url
    except Exception as e:
        print(f"Stripe checkout error: {e}")
        return None


def create_credit_checkout_session(
    user_id: int, pack_id: str, customer_email: str = "",
) -> Optional[str]:
    """One-time Checkout for a credit pack. Returns the URL, or None."""
    if not is_configured():
        return None
    pack = billing.CREDIT_PACKS.get(pack_id)
    price_id = CREDIT_PRICE_IDS.get(pack_id)
    if not pack or not price_id:
        return None
    _init_stripe()
    try:
        session = stripe.checkout.Session.create(
            payment_method_types=["card"],
            line_items=[{"price": price_id, "quantity": 1}],
            mode="payment",
            customer_email=customer_email or None,
            success_url=(
                f"{APP_BASE_URL}/?checkout=success"
                f"&session_id={{CHECKOUT_SESSION_ID}}"
            ),
            cancel_url=f"{APP_BASE_URL}/?checkout=cancel",
            metadata={
                "user_id": str(user_id), "kind": "credits",
                "pack_id": pack_id, "runs": str(pack.runs),
            },
            client_reference_id=str(user_id),
        )
        return session.url
    except Exception as e:
        print(f"Stripe checkout error: {e}")
        return None


# ── Return-flow polling ─────────────────────────────────────────────────────

def verify_and_apply_checkout(session_id: str) -> Dict[str, Any]:
    """Verify a Stripe Checkout Session and persist the resulting plan.

    Called from app.py when the user returns from Stripe with a
    `?checkout=success&session_id=cs_test_...` query param. Idempotent —
    safe to call multiple times for the same session (Stripe returns the
    same object; db.update_subscription is an UPDATE, not INSERT).

    Returns:
        {"ok": True,  "tier": "pro", "user_id": 11, ...} on success
        {"ok": False, "error": "..."}                    otherwise
    """
    if not is_configured():
        return {"ok": False, "error": "Stripe not configured."}
    if not session_id or not session_id.startswith("cs_"):
        return {"ok": False, "error": f"Invalid session id: {session_id!r}"}
    _init_stripe()
    try:
        session = stripe.checkout.Session.retrieve(
            session_id, expand=["subscription", "customer"],
        )
    except Exception as e:
        return {"ok": False, "error": f"Stripe lookup failed: {e}"}

    payment_status = getattr(session, "payment_status", "") or session.get("payment_status", "")
    status = getattr(session, "status", "") or session.get("status", "")
    if payment_status != "paid" and status != "complete":
        return {
            "ok": False,
            "error": (
                f"Session not paid yet (status={status!r}, "
                f"payment_status={payment_status!r}). Try again in a moment."
            ),
        }

    metadata = session.get("metadata") or {}
    user_id_raw = (
        metadata.get("user_id")
        or session.get("client_reference_id")
        or ""
    )
    try:
        user_id = int(user_id_raw)
    except (TypeError, ValueError):
        return {"ok": False, "error": f"Couldn't resolve user_id from session ({user_id_raw!r})."}
    if metadata.get("kind") == "credits":
        return _apply_credit_purchase(session_id, user_id, metadata)

    tier = metadata.get("tier") or "pro"
    if tier not in TIER_LIMITS:
        return {"ok": False, "error": f"Unknown tier on session: {tier!r}"}

    customer_id = session.get("customer") or ""
    if hasattr(customer_id, "id"):
        customer_id = customer_id.id
    subscription_id = session.get("subscription") or ""
    sub_status = ""
    if hasattr(subscription_id, "id"):
        sub_status = _field(subscription_id, "status")
        subscription_id = subscription_id.id
    # The success URL can be revisited long after the subscription ended;
    # Stripe still reports the old session as paid. Only a live
    # subscription grants the tier.
    if sub_status and sub_status not in LIVE_STATUSES:
        return {"ok": False, "error": (
            f"This subscription is {sub_status}, so the plan was not changed. "
            "Start a new checkout to subscribe again."
        )}

    try:
        db.update_subscription(
            user_id=user_id, tier=tier,
            stripe_customer_id=str(customer_id),
            stripe_subscription_id=str(subscription_id),
            status="active",
        )
    except Exception as e:
        return {"ok": False, "error": f"Persistence failed: {e}"}

    return {
        "ok": True,
        "user_id": user_id,
        "tier": tier,
        "stripe_customer_id": str(customer_id),
        "stripe_subscription_id": str(subscription_id),
    }


def _apply_credit_purchase(
    session_id: str, user_id: int, metadata: Dict[str, Any],
) -> Dict[str, Any]:
    """Credit a paid credit-pack session. The pack's run count comes from
    our own catalog, not the session, and each session counts once."""
    pack = billing.CREDIT_PACKS.get(metadata.get("pack_id") or "")
    if not pack:
        return {"ok": False, "error": f"Unknown credit pack on session: {metadata.get('pack_id')!r}"}
    try:
        added = db.add_run_credits(user_id, pack.runs, source=session_id)
    except Exception as e:
        return {"ok": False, "error": f"Persistence failed: {e}"}
    return {
        "ok": True,
        "user_id": user_id,
        "kind": "credits",
        "credits": pack.runs,
        "already_applied": not added,
    }


# ── Customer portal (cancel / update payment method / view invoices) ───────

def create_customer_portal_session(user_id: int) -> Optional[str]:
    """Create a Stripe Customer Portal session for self-service billing
    management (cancel subscription, update card, download invoices).

    Returns the portal URL or None if the user isn't a Stripe customer
    yet (no successful checkout completed) or Stripe is unconfigured.
    """
    if not is_configured():
        return None
    sub = db.get_user_subscription(user_id)
    customer_id = (sub or {}).get("stripe_customer_id") or ""
    if not customer_id:
        return None
    _init_stripe()
    try:
        session = stripe.billing_portal.Session.create(
            customer=customer_id,
            return_url=f"{APP_BASE_URL}/?portal=return",
        )
        return session.url
    except Exception as e:
        print(f"Stripe portal error: {e}")
        return None


# ── Diagnostics ─────────────────────────────────────────────────────────────

def test_connection() -> Dict[str, Any]:
    """Quick health check the admin panel calls before going live.

    Verifies: SDK importable, key set, key valid (round-trip to Stripe
    API), price IDs configured, mode (test vs live) inferred from the
    key prefix.
    """
    out: Dict[str, Any] = {
        "sdk_installed": HAS_STRIPE,
        "key_present": bool(STRIPE_SECRET_KEY),
        "mode": "unknown",
        "account_id": None,
        "prices_configured": {
            t: bool(pid) for t, pid in PRICE_IDS.items()
        },
        "ok": False,
        "error": None,
    }
    if not HAS_STRIPE:
        out["error"] = "stripe SDK not installed (pip install stripe)."
        return out
    if not STRIPE_SECRET_KEY:
        out["error"] = "STRIPE_SECRET_KEY not set in .env."
        return out
    if STRIPE_SECRET_KEY.startswith("sk_test_"):
        out["mode"] = "test"
    elif STRIPE_SECRET_KEY.startswith("sk_live_"):
        out["mode"] = "live"
    _init_stripe()
    try:
        account = stripe.Account.retrieve()
        out["account_id"] = account.get("id") or getattr(account, "id", None)
        out["ok"] = True
    except Exception as e:
        out["error"] = str(e)
    return out


# ── Reconciliation (catches users who closed the tab before returning) ─────

def reconcile_stripe_subscriptions(user_id: int) -> Dict[str, Any]:
    """Re-sync subscription status for one user against Stripe.

    Useful for catching stragglers: a user paid, closed the tab before
    Stripe redirected back, so we never ran verify_and_apply_checkout().
    Calling this re-fetches their subscription state from Stripe and
    updates db accordingly.
    """
    if not is_configured():
        return {"ok": False, "error": "Stripe not configured."}
    sub = db.get_user_subscription(user_id) or {}
    sub_id = sub.get("stripe_subscription_id") or ""
    if not sub_id:
        return {"ok": False, "error": "No Stripe subscription on record for this user."}
    _init_stripe()
    try:
        s = stripe.Subscription.retrieve(sub_id)
    except Exception as e:
        return {"ok": False, "error": f"Stripe lookup failed: {e}"}
    status = s.get("status") or getattr(s, "status", "")
    return _apply_subscription_status(user_id, status, sub.get("tier") or "free")


# Stripe subscription statuses that keep the paid tier. past_due keeps it
# while Stripe retries the card; it ends as unpaid or canceled.
LIVE_STATUSES = ("active", "trialing", "past_due")
ENDED_STATUSES = ("canceled", "incomplete_expired", "unpaid")


def _field(obj: Any, key: str) -> str:
    """Read a field from a StripeObject, dict or plain object."""
    try:
        v = obj.get(key) if hasattr(obj, "get") else None
    except Exception:
        v = None
    if v is None:
        v = getattr(obj, key, "")
    return v if isinstance(v, str) else ""


def _apply_subscription_status(user_id: int, status: str, tier: str) -> Dict[str, Any]:
    """Map a Stripe subscription status onto the local row: an ended
    subscription drops the user to Free, a live one keeps the tier."""
    if status in ENDED_STATUSES:
        try:
            db.update_subscription(user_id=user_id, tier="free", status=status)
        except Exception as e:
            return {"ok": False, "error": f"Persistence failed: {e}"}
        return {"ok": True, "status": status, "tier": "free"}
    if status in LIVE_STATUSES:
        try:
            db.update_subscription(user_id=user_id, status=status)
        except Exception as e:
            return {"ok": False, "error": f"Persistence failed: {e}"}
    return {"ok": True, "status": status, "tier": tier}


_RECONCILED: Dict[int, float] = {}
RECONCILE_EVERY_S = 6 * 3600


def maybe_reconcile(user_id: Optional[int], *, now: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """Re-check a paid user's subscription with Stripe at most every few
    hours (called on page load). This is what ends the paid tier after a
    cancellation even when no webhook endpoint is deployed."""
    if not user_id or not is_configured():
        return None
    import time as _t
    now = _t.time() if now is None else now
    last = _RECONCILED.get(int(user_id))
    if last is not None and now - last < RECONCILE_EVERY_S:
        return None
    _RECONCILED[int(user_id)] = now
    try:
        sub = db.get_user_subscription(int(user_id)) or {}
    except Exception:
        return None
    if (sub.get("tier") or "free") == "free" or not sub.get("stripe_subscription_id"):
        return None
    return reconcile_stripe_subscriptions(int(user_id))


def handle_webhook(payload: bytes, signature: str) -> bool:
    """
    Handle Stripe webhook events (subscription created, updated, deleted).
    Returns True if event was processed.
    """
    if not is_configured() or not STRIPE_WEBHOOK_SECRET:
        return False

    _init_stripe()

    try:
        event = stripe.Webhook.construct_event(
            payload, signature, STRIPE_WEBHOOK_SECRET,
        )
    except Exception:
        return False

    event_type = event.get("type", "")
    data_obj = event.get("data", {}).get("object", {})

    if event_type == "checkout.session.completed":
        # Same path as the browser return flow, so credit packs add credits
        # (not a Pro plan) and each session applies once.
        sid = data_obj.get("id", "")
        if sid:
            return bool(verify_and_apply_checkout(sid).get("ok"))
        return False

    if event_type in ("customer.subscription.deleted", "customer.subscription.updated"):
        user_id = db.user_id_for_stripe_customer(data_obj.get("customer", ""))
        if not user_id:
            return False
        status = data_obj.get("status", "") or (
            "canceled" if event_type == "customer.subscription.deleted" else "")
        sub = db.get_user_subscription(user_id) or {}
        # Ignore events about an older subscription than the one on record.
        if sub.get("stripe_subscription_id") and data_obj.get("id") and \
                data_obj.get("id") != sub.get("stripe_subscription_id"):
            return False
        return bool(_apply_subscription_status(
            user_id, status, sub.get("tier") or "free").get("ok"))

    return False


def format_tier_comparison() -> Dict[str, Any]:
    """Return tier data for pricing page display."""
    return {
        "free": {
            "name": "Free",
            "price": f"${billing.PLANS['free'].price_usd_monthly:g}",
            "features": [
                runs_label("free"),
                "Up to 10 ideas per run",
                "PDF export (watermarked)",
                "Bookmarks & notes",
                "Community support",
            ],
            "cta": "Start Free",
        },
        "pro": {
            "name": "Pro",
            "price": f"${billing.PLANS['pro'].price_usd_monthly:g}/mo",
            "features": [
                runs_label("pro"),
                "Up to 50 ideas per run",
                "PDF export (no watermark)",
                "Full history & export",
                "Priority support",
                "Share public links",
            ],
            "cta": "Upgrade to Pro",
            "popular": True,
        },
        "team": {
            "name": "Team",
            "price": f"${billing.PLANS['team'].price_usd_monthly:g}/mo",
            "features": [
                "Everything in Pro",
                runs_label("team"),
                "5 seats included",
                "Shared workspace",
                "API access",
                "Team analytics",
                "Dedicated support",
            ],
            "cta": "Start Team Trial",
        },
        "enterprise": {
            "name": "Enterprise",
            "price": f"${billing.PLANS['enterprise'].price_usd_monthly:g}/mo",
            "features": [
                "Everything in Team",
                runs_label("enterprise"),
                "Unlimited seats",
                "White-label option",
                "Custom models",
                "SLA guarantee",
                "24/7 phone support",
            ],
            "cta": "Contact Sales",
        },
    }
