"""
Plan and top-up catalogue — the single server-side source of truth for
what can be bought and for how much. Checkout never trusts a price (or a
credit amount) sent by the browser; it only accepts a plan/pack id from
here. Prices are in cents, USD.

Stripe prices are created inline at checkout time (price_data), so there
is nothing to pre-create in the Stripe dashboard: changing a number here is
the whole price change.
"""

CURRENCY = "usd"

# Subscription statuses that still count as a paid plan. past_due keeps
# access while Stripe retries the card, instead of locking someone out over
# a failed payment the same day it happens.
ENTITLED_STATUSES = ("active", "past_due")

# Annual price is 10x monthly ("2 months free").
PLANS = {
    "starter": {
        "name": "Starter",
        "monthly_cents": 1000,
        "annual_cents": 10000,
        "credits_per_month": 50,
        "rollover_cap": 100,   # 2x the monthly allotment
        "seats": 1,
        "available": True,
    },
    "pro": {
        "name": "Pro",
        "monthly_cents": 2900,
        "annual_cents": 29000,
        "credits_per_month": 200,
        "rollover_cap": 400,
        "seats": 1,
        "available": True,
    },
    # Shared workspace: one credit pool, `seats` people (owner included).
    # See teams.py.
    "team": {
        "name": "Team",
        "monthly_cents": 9900,
        "annual_cents": 99000,
        "credits_per_month": 1000,
        "rollover_cap": 2000,
        "seats": 5,
        "available": True,
    },
}

INTERVALS = ("month", "year")

# One-time credit packs. Every pack costs at least as much per credit as the
# cheapest plan ($0.20), so subscribing is always the better deal.
TOPUP_PACKS = {
    "pack_20": {"credits": 20, "price_cents": 500},
    "pack_60": {"credits": 60, "price_cents": 1300},
    "pack_150": {"credits": 150, "price_cents": 3000},
}


def plan_price_cents(plan_id, interval):
    plan = PLANS[plan_id]
    return plan["annual_cents"] if interval == "year" else plan["monthly_cents"]


# ---------- feature entitlements ----------
# What each plan unlocks, beyond credits. Everything NOT listed here (the
# verdict, confidence and short explanation of every check) is available to
# everyone, including free accounts: plans meter how much you can check and
# unlock the supporting detail, they never gate the answer itself.
FEATURE_LABELS = {
    "details": "Heatmaps, frame timeline, EXIF, C2PA & file fingerprint",
    "report": "PDF report with QR verification",
    "certificate": "Shareable verification certificate",
    "geolocation": "Photo geolocation",
    "fact_check": "Fact-check assistant",
    "street_view": "Street View verification",
}

_STARTER_FEATURES = ("details", "report", "certificate", "geolocation", "fact_check")

PLAN_FEATURES = {
    "free": (),
    "starter": _STARTER_FEATURES,
    "pro": _STARTER_FEATURES + ("street_view",),
    "team": _STARTER_FEATURES + ("street_view",),
}

# Cheapest plan that includes a feature -- used for "upgrade to X" wording.
MIN_PLAN_FOR = {
    "details": "starter", "report": "starter", "certificate": "starter",
    "geolocation": "starter", "fact_check": "starter", "street_view": "pro",
}


def features_for(plan_id):
    return PLAN_FEATURES.get(plan_id, ())
