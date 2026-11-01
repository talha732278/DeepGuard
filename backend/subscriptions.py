"""
Checkout creation and Stripe webhook handling.

Stripe is the source of truth for money and subscription state; this module
mirrors it locally (models.Subscription / Payment) and turns it into
credits (billing.py). Nothing here trusts the browser: prices come from
plans.py, and every credit grant is driven by a signature-verified webhook.
"""
import os
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError

import billing
import models
import payments
import plans

FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:3000")

# Stripe subscription status -> the small set we care about locally.
_STATUS_MAP = {
    "active": "active", "trialing": "active",
    "past_due": "past_due", "unpaid": "past_due",
    "canceled": "canceled",
    "incomplete": "incomplete", "incomplete_expired": "incomplete",
}


# ---------- checkout ----------

def _frontend(path):
    return f"{os.getenv('FRONTEND_URL', FRONTEND_URL).rstrip('/')}{path}"


def _ensure_customer(db, user):
    if not user.stripe_customer_id:
        user.stripe_customer_id = payments.create_customer(user.email, user.id)
        db.commit()
    return user.stripe_customer_id


def create_checkout(db, user, kind, plan=None, interval=None, pack=None):
    """Validate the request against the server-side catalogue and create a
    Stripe Checkout session. Returns {"url": ...}."""
    if not payments.is_configured():
        raise HTTPException(status_code=503, detail="Payments are not available on this server yet.")

    if kind == "subscription":
        if plan not in plans.PLANS or interval not in plans.INTERVALS:
            raise HTTPException(status_code=400, detail="Unknown plan or billing interval.")
        if not plans.PLANS[plan]["available"]:
            raise HTTPException(status_code=400, detail=f"The {plans.PLANS[plan]['name']} plan isn't available yet.")
        existing = db.query(models.Subscription).filter(models.Subscription.user_id == user.id).first()
        if existing and existing.status in ("active", "past_due"):
            raise HTTPException(
                status_code=409,
                detail="You already have a subscription. Manage it from your billing page instead.",
            )
        plan_def = plans.PLANS[plan]
        label = "monthly" if interval == "month" else "annual"
        line_items = [{
            "quantity": 1,
            "price_data": {
                "currency": plans.CURRENCY,
                "unit_amount": plans.plan_price_cents(plan, "year" if interval == "year" else "month"),
                "recurring": {"interval": interval},
                "product_data": {"name": f"DeepGuard {plan_def['name']} ({label})"},
            },
        }]
        metadata = {"user_id": str(user.id), "kind": "subscription", "plan": plan, "interval": interval}
        mode, subscription_metadata = "subscription", dict(metadata)
    elif kind == "topup":
        if pack not in plans.TOPUP_PACKS:
            raise HTTPException(status_code=400, detail="Unknown credit pack.")
        pack_def = plans.TOPUP_PACKS[pack]
        line_items = [{
            "quantity": 1,
            "price_data": {
                "currency": plans.CURRENCY,
                "unit_amount": pack_def["price_cents"],
                "product_data": {"name": f"DeepGuard {pack_def['credits']} credits"},
            },
        }]
        metadata = {"user_id": str(user.id), "kind": "topup", "pack": pack}
        mode, subscription_metadata = "payment", None
    else:
        raise HTTPException(status_code=400, detail="Unknown purchase type.")

    session = payments.create_checkout_session(
        customer_id=_ensure_customer(db, user), mode=mode, line_items=line_items, metadata=metadata,
        success_url=_frontend("/dashboard/plans?checkout=success"),
        cancel_url=_frontend("/dashboard/plans?checkout=cancelled"),
        subscription_metadata=subscription_metadata,
    )
    return {"url": session["url"]}


# ---------- webhook handling ----------

def _dt(ts):
    if ts is None:
        return None
    return datetime.fromtimestamp(ts, timezone.utc).replace(tzinfo=None)


def _period(stripe_sub):
    """Billing period of a Stripe subscription. Newer API versions moved
    the period fields from the subscription to its items; accept both."""
    start, end = stripe_sub.get("current_period_start"), stripe_sub.get("current_period_end")
    if end is None:
        items = ((stripe_sub.get("items") or {}).get("data")) or []
        if items:
            start, end = items[0].get("current_period_start"), items[0].get("current_period_end")
    return _dt(start), _dt(end)


def _invoice_subscription_id(invoice):
    """Older API versions put the subscription id at invoice.subscription;
    newer ones nest it under invoice.parent.subscription_details."""
    sub = invoice.get("subscription")
    if not sub:
        sub = ((invoice.get("parent") or {}).get("subscription_details") or {}).get("subscription")
    if isinstance(sub, dict):
        sub = sub.get("id")
    return sub


def _find_subscription(db, stripe_subscription_id):
    if not stripe_subscription_id:
        return None
    return db.query(models.Subscription).filter(
        models.Subscription.stripe_subscription_id == stripe_subscription_id
    ).first()


def _apply_stripe_state(sub, stripe_sub):
    status = _STATUS_MAP.get(stripe_sub.get("status"))
    if status:
        sub.status = status
    if "cancel_at_period_end" in stripe_sub:
        sub.cancel_at_period_end = bool(stripe_sub["cancel_at_period_end"])
    start, end = _period(stripe_sub)
    if end is not None:
        sub.current_period_start, sub.current_period_end = start, end


def _user_from_metadata(db, metadata):
    raw = (metadata or {}).get("user_id")
    if not raw or not str(raw).isdigit():
        return None
    return db.query(models.User).filter(models.User.id == int(raw)).first()


def _on_checkout_completed(db, session):
    metadata = session.get("metadata") or {}
    user = _user_from_metadata(db, metadata)
    if not user:
        print(f"WARNING: Stripe checkout {session.get('id')} has no matching user; ignored.")
        return
    if session.get("customer") and not user.stripe_customer_id:
        user.stripe_customer_id = session["customer"]

    if session.get("mode") == "payment":
        pack = plans.TOPUP_PACKS.get(metadata.get("pack"))
        if session.get("payment_status") != "paid" or not pack:
            return
        if session.get("amount_total") != pack["price_cents"]:
            print(f"WARNING: top-up {session.get('id')} paid {session.get('amount_total')} "
                  f"but the pack costs {pack['price_cents']}; no credits granted.")
            return
        ref = session["id"]
        if db.query(models.Payment).filter(models.Payment.stripe_ref == ref).first():
            return  # already credited (e.g. completed + async_payment_succeeded)
        db.add(models.Payment(
            user_id=user.id, kind="topup", description=f"{pack['credits']} credits",
            amount_cents=pack["price_cents"], currency=session.get("currency") or plans.CURRENCY,
            stripe_ref=ref,
        ))
        db.flush()
        billing.grant(db, user, "topup", pack["credits"], f"topup:{metadata.get('pack')}")
    elif session.get("mode") == "subscription":
        plan, interval = metadata.get("plan"), metadata.get("interval")
        if plan not in plans.PLANS or interval not in plans.INTERVALS:
            return
        sub = db.query(models.Subscription).filter(models.Subscription.user_id == user.id).first()
        if sub and sub.stripe_subscription_id == session.get("subscription") and sub.status in ("active", "past_due"):
            return  # the paid invoice was handled first; don't knock an active plan back to incomplete
        if not sub:
            sub = models.Subscription(user_id=user.id)
            db.add(sub)
        sub.plan, sub.interval = plan, interval
        sub.status = "incomplete"  # becomes active when the first invoice is paid
        sub.stripe_subscription_id = session.get("subscription")
        sub.cancel_at_period_end = False
        sub.next_credit_grant_at = None
        db.flush()


def _subscription_from_stripe(db, stripe_subscription_id):
    """Create the local subscription row from Stripe's own record. Stripe
    does not guarantee event order: invoice.paid can arrive before
    checkout.session.completed, so whichever comes first must be able to
    create the row. Our user/plan/interval are stamped in the subscription's
    metadata at checkout, so nothing is taken on trust from the browser."""
    if not stripe_subscription_id:
        return None
    meta = payments.retrieve_subscription(stripe_subscription_id).get("metadata") or {}
    user = _user_from_metadata(db, meta)
    plan, interval = meta.get("plan"), meta.get("interval")
    if not user or plan not in plans.PLANS or interval not in plans.INTERVALS:
        return None
    sub = db.query(models.Subscription).filter(models.Subscription.user_id == user.id).first()
    if not sub:
        sub = models.Subscription(user_id=user.id)
        db.add(sub)
    sub.plan, sub.interval = plan, interval
    sub.status = "incomplete"
    sub.stripe_subscription_id = stripe_subscription_id
    sub.cancel_at_period_end = False
    sub.next_credit_grant_at = None
    db.flush()
    return sub


def _on_invoice_paid(db, invoice):
    stripe_sub_id = _invoice_subscription_id(invoice)
    sub = _find_subscription(db, stripe_sub_id) or _subscription_from_stripe(db, stripe_sub_id)
    if not sub:
        return
    ref = invoice.get("id")
    if ref and db.query(models.Payment).filter(models.Payment.stripe_ref == ref).first():
        return
    # A scheduled downgrade takes effect with the renewal invoice. Applied
    # here as well as from subscription.updated because Stripe doesn't
    # guarantee which of the two arrives first, and the renewal must grant
    # the NEW plan's credits.
    if sub.pending_plan in plans.PLANS and invoice.get("billing_reason") == "subscription_cycle":
        sub.plan = sub.pending_plan
        sub.interval = sub.pending_interval if sub.pending_interval in plans.INTERVALS else sub.interval
        sub.pending_plan = sub.pending_interval = sub.schedule_id = None
        db.flush()
    user = db.query(models.User).filter(models.User.id == sub.user_id).first()
    plan_def = plans.PLANS.get(sub.plan)
    if not user or not plan_def:
        return

    stripe_sub = payments.retrieve_subscription(sub.stripe_subscription_id)
    _apply_stripe_state(sub, stripe_sub)
    sub.status = "active"
    db.add(models.Payment(
        user_id=user.id, kind="subscription",
        description=f"{plan_def['name']} plan ({'annual' if sub.interval == 'year' else 'monthly'})",
        amount_cents=invoice.get("amount_paid") or 0,
        currency=invoice.get("currency") or plans.CURRENCY,
        stripe_ref=ref, receipt_url=invoice.get("hosted_invoice_url"),
    ))
    # Only a new subscription or a real renewal grants credits; mid-cycle
    # proration invoices (plan changes) must not hand out a free month.
    if invoice.get("billing_reason") in ("subscription_create", "subscription_cycle"):
        if sub.interval == "year" and sub.current_period_start:
            sub.next_credit_grant_at = billing._add_month(sub.current_period_start)
        else:
            sub.next_credit_grant_at = None
        db.flush()
        billing.grant_plan_allotment(db, user, sub.plan, f"plan:{sub.plan}")
    db.flush()


def _on_invoice_payment_failed(db, invoice):
    sub = _find_subscription(db, _invoice_subscription_id(invoice))
    if sub:
        sub.status = "past_due"


def _on_subscription_updated(db, stripe_sub):
    sub = _find_subscription(db, stripe_sub.get("id"))
    if sub:
        _apply_stripe_state(sub, stripe_sub)
        # A plan change made from our billing page is stamped in the
        # subscription metadata; mirror it so access follows what is paid.
        meta = stripe_sub.get("metadata") or {}
        if meta.get("plan") in plans.PLANS and meta.get("interval") in plans.INTERVALS:
            sub.plan, sub.interval = meta["plan"], meta["interval"]
            if sub.pending_plan == sub.plan and sub.pending_interval == sub.interval:
                sub.pending_plan = sub.pending_interval = sub.schedule_id = None


def _on_subscription_deleted(db, stripe_sub):
    sub = _find_subscription(db, stripe_sub.get("id"))
    if not sub:
        return
    sub.status = "canceled"
    sub.next_credit_grant_at = None
    sub.pending_plan = sub.pending_interval = sub.schedule_id = None
    db.flush()
    user = db.query(models.User).filter(models.User.id == sub.user_id).first()
    if user:
        billing.expire_plan_credits(db, user)


_HANDLERS = {
    "checkout.session.completed": _on_checkout_completed,
    "checkout.session.async_payment_succeeded": _on_checkout_completed,
    "invoice.paid": _on_invoice_paid,
    "invoice.payment_failed": _on_invoice_payment_failed,
    "customer.subscription.updated": _on_subscription_updated,
    "customer.subscription.deleted": _on_subscription_deleted,
}


def handle_event(db, event):
    """Apply one verified Stripe event exactly once. Returns "duplicate" if
    this event id was already handled. If a handler raises, the whole event
    (including its dedup record) is rolled back so Stripe's retry reapplies
    it from scratch."""
    db.add(models.StripeEvent(id=event["id"], event_type=event.get("type")))
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        return "duplicate"
    try:
        handler = _HANDLERS.get(event.get("type"))
        if handler:
            handler(db, event["data"]["object"])
        db.commit()
    except Exception:
        db.rollback()
        raise
    return "processed"


# ---------- read model ----------

def billing_summary(db, user):
    sub = db.query(models.Subscription).filter(models.Subscription.user_id == user.id).first()
    summary = None
    if sub and sub.plan in plans.PLANS and sub.status != "incomplete":
        plan_def = plans.PLANS[sub.plan]
        summary = {
            "plan": sub.plan, "plan_name": plan_def["name"], "interval": sub.interval,
            "status": sub.status, "current_period_end": sub.current_period_end,
            "cancel_at_period_end": bool(sub.cancel_at_period_end),
            "credits_per_month": plan_def["credits_per_month"],
            "rollover_cap": plan_def["rollover_cap"],
            "pending_change": (
                {"plan": sub.pending_plan, "plan_name": plans.PLANS[sub.pending_plan]["name"],
                 "interval": sub.pending_interval, "effective": sub.current_period_end}
                if sub.pending_plan in plans.PLANS else None
            ),
        }
    payments_rows = (
        db.query(models.Payment).filter(
            models.Payment.user_id == user.id, models.Payment.amount_cents > 0,
        )  # $0 invoices (e.g. a scheduled downgrade with nothing owed that
           # cycle) are real but confusing to show as a "payment" -- the
           # row is still kept in the DB, just not surfaced here.
        .order_by(models.Payment.created_at.desc()).limit(20).all()
    )
    return {
        "subscription": summary,
        "payments": [
            {"id": p.id, "kind": p.kind, "description": p.description, "amount_cents": p.amount_cents,
             "currency": p.currency, "receipt_url": p.receipt_url, "created_at": p.created_at}
            for p in payments_rows
        ],
    }


# ---------- managing an existing subscription ----------

def _live_subscription(db, user):
    """The user's subscription if it is one they can still manage."""
    if not payments.is_configured():
        raise HTTPException(status_code=503, detail="Payments are not available on this server yet.")
    sub = db.query(models.Subscription).filter(models.Subscription.user_id == user.id).first()
    if not sub or sub.status not in ("active", "past_due") or not sub.stripe_subscription_id:
        raise HTTPException(status_code=409, detail="You don't have an active subscription.")
    return sub


def _release_pending(db, sub):
    """Drop a scheduled plan change (and its Stripe schedule). Needed before
    anything else that modifies the subscription: Stripe refuses direct edits
    to a subscription that a schedule is managing."""
    if sub.schedule_id:
        try:
            payments.release_schedule(sub.schedule_id)
        except payments.PaymentError as e:
            raise HTTPException(status_code=502, detail=e.message)
    sub.pending_plan = sub.pending_interval = sub.schedule_id = None
    db.flush()


def set_cancel_at_period_end(db, user, cancel):
    """Cancelling keeps the plan until the period ends (it was paid for);
    the final removal arrives as customer.subscription.deleted. A scheduled
    plan change is dropped when cancelling: ending beats switching."""
    sub = _live_subscription(db, user)
    if cancel:
        _release_pending(db, sub)
    try:
        stripe_sub = payments.modify_subscription(sub.stripe_subscription_id, cancel_at_period_end=bool(cancel))
    except payments.PaymentError as e:
        raise HTTPException(status_code=502, detail=e.message)
    _apply_stripe_state(sub, stripe_sub)
    sub.cancel_at_period_end = bool(cancel)
    db.commit()
    return billing_summary(db, user)


def cancel_pending_change(db, user):
    """Stay on the current plan instead of the scheduled one."""
    sub = _live_subscription(db, user)
    if not sub.pending_plan:
        raise HTTPException(status_code=409, detail="There is no scheduled plan change.")
    _release_pending(db, sub)
    db.commit()
    return billing_summary(db, user)


def is_downgrade(current_plan, current_interval, plan, interval):
    """Fewer monthly credits, or the same plan moving from annual to
    monthly. Everything else (more credits, or monthly -> annual) is an
    upgrade and applies at once."""
    old, new = plans.PLANS[current_plan]["credits_per_month"], plans.PLANS[plan]["credits_per_month"]
    if new != old:
        return new < old
    return current_interval == "year" and interval == "month"


def _price_data(plan, interval, product_id):
    return {
        "currency": plans.CURRENCY,
        "unit_amount": plans.plan_price_cents(plan, "year" if interval == "year" else "month"),
        "recurring": {"interval": interval},
        "product": product_id,
    }


def _new_product(plan, interval):
    label = "monthly" if interval == "month" else "annual"
    return payments.create_product(f"DeepGuard {plans.PLANS[plan]['name']} ({label})", {"deepguard_plan": plan})


def _schedule_downgrade(db, user, sub, plan, interval):
    """Queue the new plan for the end of the paid period: the current price
    runs to the period end, then a second phase starts at the new price. No
    proration and no refund -- the customer keeps what they paid for."""
    _release_pending(db, sub)
    schedule_id = None
    try:
        product_id = _new_product(plan, interval)
        schedule = payments.create_schedule(sub.stripe_subscription_id)
        schedule_id = schedule["id"]
        phase = schedule["phases"][0]
        current_price = phase["items"][0]["price"]
        current_price = current_price["id"] if isinstance(current_price, dict) else current_price
        payments.update_schedule(
            schedule_id,
            end_behavior="release",
            phases=[
                {"items": [{"price": current_price, "quantity": 1}],
                 "start_date": phase["start_date"], "end_date": phase["end_date"]},
                {"items": [{"price_data": _price_data(plan, interval, product_id), "quantity": 1}],
                 # one billing period at the new price, then the schedule releases
                 # and the subscription carries on (end_behavior). `duration`
                 # replaced `iterations` in newer Stripe API versions.
                 "duration": {"interval": interval, "interval_count": 1},
                 "metadata": {"user_id": str(user.id), "kind": "subscription", "plan": plan, "interval": interval}},
            ],
        )
    except payments.PaymentError as e:
        if schedule_id:  # don't leave a half-configured schedule on the subscription
            try:
                payments.release_schedule(schedule_id)
            except payments.PaymentError:
                pass
        raise HTTPException(status_code=502, detail=e.message)
    sub.pending_plan, sub.pending_interval, sub.schedule_id = plan, interval, schedule_id
    sub.cancel_at_period_end = False
    db.commit()
    return billing_summary(db, user)


def change_plan(db, user, plan, interval):
    """An upgrade applies now, prorated and charged by Stripe, and tops the
    plan bucket up to the new plan's monthly credits. A downgrade is
    scheduled for the end of the current period and changes nothing until
    then (the customer keeps the plan, features and credits they paid for)."""
    if plan not in plans.PLANS or interval not in plans.INTERVALS:
        raise HTTPException(status_code=400, detail="Unknown plan or billing interval.")
    if not plans.PLANS[plan]["available"]:
        raise HTTPException(status_code=400, detail=f"The {plans.PLANS[plan]['name']} plan isn't available yet.")
    sub = _live_subscription(db, user)
    if sub.plan == plan and sub.interval == interval:
        # asking for the current plan while a downgrade is queued = keep it
        if sub.pending_plan:
            return cancel_pending_change(db, user)
        raise HTTPException(status_code=409, detail="You are already on that plan.")
    if sub.pending_plan == plan and sub.pending_interval == interval:
        raise HTTPException(status_code=409, detail="That change is already scheduled.")

    if is_downgrade(sub.plan, sub.interval, plan, interval):
        if sub.cancel_at_period_end:
            raise HTTPException(
                status_code=409,
                detail="Your plan is set to end. Choose \"Keep my plan\" first if you'd rather switch to a cheaper one.",
            )
        return _schedule_downgrade(db, user, sub, plan, interval)

    _release_pending(db, sub)   # an upgrade supersedes any queued downgrade
    stripe_sub = payments.retrieve_subscription(sub.stripe_subscription_id)
    items = ((stripe_sub.get("items") or {}).get("data")) or []
    if not items:
        raise HTTPException(status_code=502, detail="Could not read your current subscription from Stripe.")
    try:
        updated = payments.modify_subscription(
            sub.stripe_subscription_id,
            items=[{"id": items[0]["id"], "price_data": _price_data(plan, interval, _new_product(plan, interval))}],
            proration_behavior="always_invoice",
            cancel_at_period_end=False,
            metadata={"user_id": str(user.id), "kind": "subscription", "plan": plan, "interval": interval},
        )
    except payments.PaymentError as e:
        raise HTTPException(status_code=502, detail=e.message)
    # Top up to the new allotment rather than adding a fixed difference, so
    # switching back and forth can't mint credits.
    extra = plans.PLANS[plan]["credits_per_month"] - billing.get_balances(db, user)["plan"]
    old_plan = sub.plan
    sub.plan, sub.interval = plan, interval
    _apply_stripe_state(sub, updated)
    sub.cancel_at_period_end = False
    db.commit()
    if extra > 0:
        billing.grant(db, user, "plan", extra, f"plan_change:{old_plan}->{plan}")
    return billing_summary(db, user)


def payment_method(db, user):
    """Card on file, or None. Never raises for a missing/unreachable card:
    the billing page should still render."""
    sub = db.query(models.Subscription).filter(models.Subscription.user_id == user.id).first()
    if not payments.is_configured() or not user.stripe_customer_id or not sub or not sub.stripe_subscription_id:
        return {"card": None}
    try:
        return {"card": payments.retrieve_default_card(sub.stripe_subscription_id, user.stripe_customer_id)}
    except Exception as e:  # a Stripe outage must not break the page
        print(f"WARNING: could not load payment method for user {user.id}: {e}")
        return {"card": None}


def portal_url(db, user):
    """Stripe's hosted page for updating the card and viewing invoices."""
    if not payments.is_configured():
        raise HTTPException(status_code=503, detail="Payments are not available on this server yet.")
    if not user.stripe_customer_id:
        raise HTTPException(status_code=409, detail="You haven't made a purchase yet.")
    try:
        return {"url": payments.create_portal_session(user.stripe_customer_id, _frontend("/dashboard/account"))}
    except payments.PaymentError as e:
        raise HTTPException(status_code=502, detail=e.message)
