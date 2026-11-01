"""
Plans, top-ups, checkout and Stripe webhook handling. The Stripe SDK is
never called: payments.py (the one module that talks to Stripe) is replaced
with an in-memory fake, and webhook events are plain dicts shaped like
Stripe's. Real Stripe is exercised separately with test-mode keys.
"""
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

import billing
import main
import models
import payments
import plans
import subscriptions
from database import SessionLocal
from main import app

from test_api import _signup_and_login, _unique_email, _unique_username

client = TestClient(app)


@pytest.fixture(autouse=True)
def _clean_billing_tables():
    """The test database lives for the whole run and these tests reuse fixed
    Stripe ids (sub_1, in_fixed), so start each test with no subscription,
    payment or webhook-event rows."""
    session = SessionLocal()
    try:
        for model in (models.Subscription, models.Payment, models.StripeEvent):
            session.query(model).delete()
        session.commit()
    finally:
        session.close()


@pytest.fixture
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def _make_user(db, tag="sub"):
    user = models.User(
        email=_unique_email(tag), username=_unique_username(tag),
        hashed_password="x", is_verified=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


_event_counter = [0]


def _event(event_type, obj):
    _event_counter[0] += 1
    return {"id": f"evt_{_event_counter[0]}_{datetime.utcnow().timestamp()}", "type": event_type, "data": {"object": obj}}


def _ts(dt):
    return int(dt.replace(tzinfo=timezone.utc).timestamp())


def _fake_subscription(status="active", start=None, end=None, cancel=False):
    start = start or datetime.utcnow()
    end = end or (start + timedelta(days=30))
    return {
        "status": status, "current_period_start": _ts(start),
        "current_period_end": _ts(end), "cancel_at_period_end": cancel,
    }


@pytest.fixture
def stripe_sub(monkeypatch):
    """Holds the subscription payload payments.retrieve_subscription returns."""
    holder = {"sub": _fake_subscription()}
    monkeypatch.setattr(payments, "retrieve_subscription", lambda sub_id: holder["sub"])
    return holder


def _balances(db, user):
    db.expire_all()
    return billing.get_balances(db, user)


# ---------- plan allotments, rollover cap, expiry ----------

def test_plan_allotment_rolls_over_up_to_the_cap(db):
    user = _make_user(db)
    for expected in (50, 100, 100):  # starter: 50/month, cap 100
        billing.grant_plan_allotment(db, user, "starter", "test")
        assert billing.get_balances(db, user)["plan"] == expected


def test_plan_allotment_is_topped_up_to_the_cap_not_over(db):
    user = _make_user(db)
    billing.grant(db, user, "plan", 80, "seed")
    billing.grant_plan_allotment(db, user, "starter", "test")  # 80 + 50 would be 130
    assert billing.get_balances(db, user)["plan"] == 100


def test_expire_plan_credits_only_touches_the_plan_bucket(db):
    user = _make_user(db)
    billing.grant(db, user, "plan", 40, "seed")
    billing.grant(db, user, "topup", 7, "seed")
    billing.expire_plan_credits(db, user)
    balances = billing.get_balances(db, user)
    assert balances["plan"] == 0 and balances["topup"] == 7 and balances["free"] == 3


def test_annual_plan_credits_arrive_monthly_without_a_scheduler(db):
    user = _make_user(db)
    now = datetime.utcnow()
    db.add(models.Subscription(
        user_id=user.id, plan="pro", interval="year", status="active",
        current_period_start=now - timedelta(days=70), current_period_end=now + timedelta(days=295),
        next_credit_grant_at=now - timedelta(days=40),  # two monthly grants overdue
    ))
    db.commit()

    balances = billing.get_balances(db, user)

    assert balances["plan"] == 400  # 2 x 200
    sub = db.query(models.Subscription).filter_by(user_id=user.id).first()
    assert sub.next_credit_grant_at > now
    assert billing.get_balances(db, user)["plan"] == 400  # not granted twice


def test_annual_grants_stop_at_the_end_of_the_paid_period(db):
    user = _make_user(db)
    now = datetime.utcnow()
    db.add(models.Subscription(
        user_id=user.id, plan="starter", interval="year", status="active",
        current_period_start=now - timedelta(days=360), current_period_end=now - timedelta(days=5),
        next_credit_grant_at=now - timedelta(days=1),  # scheduled AFTER the paid year ended
    ))
    db.commit()
    assert billing.get_balances(db, user)["plan"] == 0


def test_inactive_subscription_gets_no_lazy_grants(db):
    user = _make_user(db)
    now = datetime.utcnow()
    db.add(models.Subscription(
        user_id=user.id, plan="starter", interval="year", status="canceled",
        current_period_start=now - timedelta(days=60), current_period_end=now + timedelta(days=300),
        next_credit_grant_at=now - timedelta(days=1),
    ))
    db.commit()
    assert billing.get_balances(db, user)["plan"] == 0


# ---------- top-up webhooks ----------

def _topup_session(user, pack="pack_20", amount=None, paid="paid", session_id=None):
    pack_def = plans.TOPUP_PACKS[pack]
    return {
        "id": session_id or f"cs_{pack}_{user.id}_{datetime.utcnow().timestamp()}",
        "mode": "payment", "payment_status": paid, "customer": "cus_123",
        "amount_total": pack_def["price_cents"] if amount is None else amount,
        "currency": "usd",
        "metadata": {"user_id": str(user.id), "kind": "topup", "pack": pack},
    }


def test_paid_topup_checkout_grants_credits_and_records_the_payment(db):
    user = _make_user(db)
    result = subscriptions.handle_event(db, _event("checkout.session.completed", _topup_session(user)))
    assert result == "processed"
    assert _balances(db, user)["topup"] == 20
    payment = db.query(models.Payment).filter_by(user_id=user.id).first()
    assert payment.kind == "topup" and payment.amount_cents == 500


def test_the_same_webhook_event_is_never_applied_twice(db):
    user = _make_user(db)
    event = _event("checkout.session.completed", _topup_session(user))
    assert subscriptions.handle_event(db, event) == "processed"
    assert subscriptions.handle_event(db, event) == "duplicate"
    assert _balances(db, user)["topup"] == 20


def test_a_second_event_for_the_same_checkout_session_does_not_double_grant(db):
    user = _make_user(db)
    session = _topup_session(user, session_id="cs_same")
    subscriptions.handle_event(db, _event("checkout.session.completed", session))
    subscriptions.handle_event(db, _event("checkout.session.async_payment_succeeded", session))
    assert _balances(db, user)["topup"] == 20


def test_unpaid_topup_session_grants_nothing(db):
    user = _make_user(db)
    subscriptions.handle_event(db, _event("checkout.session.completed", _topup_session(user, paid="unpaid")))
    assert _balances(db, user)["topup"] == 0


def test_topup_with_a_mismatched_amount_grants_nothing(db):
    user = _make_user(db)
    subscriptions.handle_event(db, _event("checkout.session.completed", _topup_session(user, amount=1)))
    assert _balances(db, user)["topup"] == 0


def test_topup_for_an_unknown_pack_or_user_is_ignored(db):
    user = _make_user(db)
    bad_pack = _topup_session(user)
    bad_pack["metadata"]["pack"] = "pack_999999"
    subscriptions.handle_event(db, _event("checkout.session.completed", bad_pack))
    ghost = _topup_session(user)
    ghost["metadata"]["user_id"] = "99999999"
    subscriptions.handle_event(db, _event("checkout.session.completed", ghost))
    assert _balances(db, user)["topup"] == 0


# ---------- subscription lifecycle webhooks ----------

def _sub_session(user, plan="starter", interval="month", sub_id="sub_1"):
    return {
        "id": f"cs_sub_{user.id}", "mode": "subscription", "payment_status": "paid",
        "customer": "cus_777", "subscription": sub_id,
        "metadata": {"user_id": str(user.id), "kind": "subscription", "plan": plan, "interval": interval},
    }


def _invoice(sub_id="sub_1", reason="subscription_create", amount=1000, inv_id=None, new_shape=False):
    inv = {
        "id": inv_id or f"in_{datetime.utcnow().timestamp()}", "billing_reason": reason,
        "amount_paid": amount, "currency": "usd", "hosted_invoice_url": "https://stripe.test/inv",
    }
    if new_shape:
        inv["parent"] = {"subscription_details": {"subscription": sub_id}}
    else:
        inv["subscription"] = sub_id
    return inv


def test_subscription_checkout_creates_an_incomplete_subscription_and_saves_the_customer(db):
    user = _make_user(db)
    subscriptions.handle_event(db, _event("checkout.session.completed", _sub_session(user)))
    sub = db.query(models.Subscription).filter_by(user_id=user.id).first()
    assert sub.plan == "starter" and sub.interval == "month" and sub.status == "incomplete"
    assert sub.stripe_subscription_id == "sub_1"
    db.refresh(user)
    assert user.stripe_customer_id == "cus_777"
    assert _balances(db, user)["plan"] == 0  # credits only arrive when the invoice is paid


def test_first_paid_invoice_activates_the_plan_and_grants_the_monthly_credits(db, stripe_sub):
    user = _make_user(db)
    subscriptions.handle_event(db, _event("checkout.session.completed", _sub_session(user)))
    subscriptions.handle_event(db, _event("invoice.paid", _invoice()))
    sub = db.query(models.Subscription).filter_by(user_id=user.id).first()
    assert sub.status == "active" and sub.next_credit_grant_at is None
    assert _balances(db, user)["plan"] == 50
    assert db.query(models.Payment).filter_by(user_id=user.id, kind="subscription").count() == 1


def test_renewal_invoice_grants_again_up_to_the_rollover_cap(db, stripe_sub):
    user = _make_user(db)
    subscriptions.handle_event(db, _event("checkout.session.completed", _sub_session(user)))
    for reason, expected in (("subscription_create", 50), ("subscription_cycle", 100), ("subscription_cycle", 100)):
        subscriptions.handle_event(db, _event("invoice.paid", _invoice(reason=reason)))
        assert _balances(db, user)["plan"] == expected


def test_proration_invoices_do_not_grant_credits(db, stripe_sub):
    user = _make_user(db)
    subscriptions.handle_event(db, _event("checkout.session.completed", _sub_session(user)))
    subscriptions.handle_event(db, _event("invoice.paid", _invoice(reason="subscription_update")))
    assert _balances(db, user)["plan"] == 0


def test_invoice_paid_understands_the_newer_stripe_invoice_shape(db, stripe_sub):
    user = _make_user(db)
    subscriptions.handle_event(db, _event("checkout.session.completed", _sub_session(user)))
    subscriptions.handle_event(db, _event("invoice.paid", _invoice(new_shape=True)))
    assert _balances(db, user)["plan"] == 50


def test_period_dates_are_read_from_the_subscription_item_when_not_top_level(db, monkeypatch):
    start = datetime.utcnow()
    end = start + timedelta(days=30)
    monkeypatch.setattr(payments, "retrieve_subscription", lambda sub_id: {
        "status": "active", "cancel_at_period_end": False,
        "items": {"data": [{"current_period_start": _ts(start), "current_period_end": _ts(end)}]},
    })
    user = _make_user(db)
    subscriptions.handle_event(db, _event("checkout.session.completed", _sub_session(user)))
    subscriptions.handle_event(db, _event("invoice.paid", _invoice()))
    sub = db.query(models.Subscription).filter_by(user_id=user.id).first()
    assert abs((sub.current_period_end - end.replace(microsecond=0)).total_seconds()) < 2


def test_annual_subscription_grants_the_first_month_and_schedules_the_rest(db, stripe_sub):
    stripe_sub["sub"] = _fake_subscription(end=datetime.utcnow() + timedelta(days=365))
    user = _make_user(db)
    subscriptions.handle_event(db, _event("checkout.session.completed", _sub_session(user, plan="pro", interval="year")))
    subscriptions.handle_event(db, _event("invoice.paid", _invoice(amount=29000)))
    sub = db.query(models.Subscription).filter_by(user_id=user.id).first()
    assert _balances(db, user)["plan"] == 200
    assert sub.next_credit_grant_at is not None and sub.next_credit_grant_at > datetime.utcnow()


def test_failed_payment_marks_the_subscription_past_due_and_stops_lazy_grants(db, stripe_sub):
    user = _make_user(db)
    subscriptions.handle_event(db, _event("checkout.session.completed", _sub_session(user)))
    subscriptions.handle_event(db, _event("invoice.paid", _invoice()))
    subscriptions.handle_event(db, _event("invoice.payment_failed", _invoice(reason="subscription_cycle")))
    sub = db.query(models.Subscription).filter_by(user_id=user.id).first()
    assert sub.status == "past_due"


def test_cancelled_subscription_expires_plan_credits_but_keeps_topups(db, stripe_sub):
    user = _make_user(db)
    billing.grant(db, user, "topup", 9, "seed")
    subscriptions.handle_event(db, _event("checkout.session.completed", _sub_session(user)))
    subscriptions.handle_event(db, _event("invoice.paid", _invoice()))
    assert _balances(db, user)["plan"] == 50

    subscriptions.handle_event(db, _event("customer.subscription.deleted", {"id": "sub_1", "status": "canceled"}))

    sub = db.query(models.Subscription).filter_by(user_id=user.id).first()
    assert sub.status == "canceled"
    balances = _balances(db, user)
    assert balances["plan"] == 0 and balances["topup"] == 9


def test_subscription_updated_syncs_cancel_at_period_end(db, stripe_sub):
    user = _make_user(db)
    subscriptions.handle_event(db, _event("checkout.session.completed", _sub_session(user)))
    subscriptions.handle_event(db, _event("invoice.paid", _invoice()))
    subscriptions.handle_event(db, _event("customer.subscription.updated", {
        "id": "sub_1", "status": "active", "cancel_at_period_end": True,
        **{k: v for k, v in _fake_subscription().items() if k.startswith("current_period")},
    }))
    sub = db.query(models.Subscription).filter_by(user_id=user.id).first()
    assert sub.cancel_at_period_end is True and sub.status == "active"


def test_events_for_unknown_subscriptions_and_unknown_types_are_ignored(db, stripe_sub):
    assert subscriptions.handle_event(db, _event("invoice.paid", _invoice(sub_id="sub_nope"))) == "processed"
    assert subscriptions.handle_event(db, _event("customer.created", {"id": "cus_x"})) == "processed"
    assert db.query(models.Payment).count() == 0  # an invoice for a subscription we don't know records nothing
    assert db.query(models.Subscription).count() == 0


def test_duplicate_invoice_does_not_double_record_or_double_grant(db, stripe_sub):
    user = _make_user(db)
    subscriptions.handle_event(db, _event("checkout.session.completed", _sub_session(user)))
    invoice = _invoice(inv_id="in_fixed")
    subscriptions.handle_event(db, _event("invoice.paid", invoice))
    subscriptions.handle_event(db, _event("invoice.paid", invoice))  # new event id, same invoice
    assert _balances(db, user)["plan"] == 50
    assert db.query(models.Payment).filter_by(stripe_ref="in_fixed").count() == 1


# ---------- catalogue ----------

def test_annual_price_is_ten_months_of_the_monthly_price():
    for plan in plans.PLANS.values():
        assert plan["annual_cents"] == plan["monthly_cents"] * 10


def test_every_topup_pack_costs_at_least_the_cheapest_plan_rate_per_credit():
    starter_rate = plans.PLANS["starter"]["monthly_cents"] / plans.PLANS["starter"]["credits_per_month"]
    for pack in plans.TOPUP_PACKS.values():
        assert pack["price_cents"] / pack["credits"] >= starter_rate


def test_rollover_cap_is_twice_the_monthly_allotment():
    for plan in plans.PLANS.values():
        assert plan["rollover_cap"] == 2 * plan["credits_per_month"]


# ---------- HTTP: catalogue, checkout, webhook, summary ----------

class FakeStripe:
    def __init__(self):
        self.customers = []
        self.sessions = []
        self.event = None

    def install(self, monkeypatch):
        monkeypatch.setattr(payments, "is_configured", lambda: True)
        monkeypatch.setattr(payments, "create_customer", self.create_customer)
        monkeypatch.setattr(payments, "create_checkout_session", self.create_checkout_session)
        monkeypatch.setattr(payments, "construct_event", self.construct_event)

    def create_customer(self, email, user_id):
        self.customers.append((email, user_id))
        return f"cus_fake_{user_id}"

    def create_checkout_session(self, **kwargs):
        self.sessions.append(kwargs)
        return {"id": "cs_fake", "url": "https://checkout.stripe.test/pay/cs_fake"}

    def construct_event(self, payload, signature):
        if signature != "good-signature":
            raise payments.WebhookSignatureError("bad signature")
        return self.event


@pytest.fixture
def fake_stripe(monkeypatch):
    fake = FakeStripe()
    fake.install(monkeypatch)
    return fake


def test_plans_endpoint_is_public_and_lists_plans_and_packs():
    resp = client.get("/billing/plans")
    assert resp.status_code == 200
    data = resp.json()
    by_id = {p["id"]: p for p in data["plans"]}
    assert by_id["starter"]["monthly_cents"] == 1000 and by_id["starter"]["annual_cents"] == 10000
    assert by_id["pro"]["credits_per_month"] == 200
    assert by_id["team"]["available"] is True and by_id["team"]["seats"] == 5
    assert {p["id"] for p in data["packs"]} == set(plans.TOPUP_PACKS)
    assert data["currency"] == "usd"


def test_checkout_requires_auth():
    assert client.post("/billing/checkout", json={"kind": "topup", "pack": "pack_20"}).status_code == 401


def test_checkout_reports_503_when_payments_are_not_configured(monkeypatch):
    monkeypatch.setattr(payments, "is_configured", lambda: False)
    _, headers = _signup_and_login("nostripe", plan=None)
    resp = client.post("/billing/checkout", headers=headers, json={"kind": "topup", "pack": "pack_20"})
    assert resp.status_code == 503


def test_subscription_checkout_builds_the_session_from_the_server_side_catalogue(fake_stripe):
    email, headers = _signup_and_login("checkoutsub", plan=None)
    resp = client.post("/billing/checkout", headers=headers,
                       json={"kind": "subscription", "plan": "pro", "interval": "year"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["url"] == "https://checkout.stripe.test/pay/cs_fake"
    session = fake_stripe.sessions[0]
    assert session["mode"] == "subscription"
    item = session["line_items"][0]["price_data"]
    assert item["unit_amount"] == 29000 and item["currency"] == "usd"
    assert item["recurring"] == {"interval": "year"}
    assert session["metadata"]["plan"] == "pro" and session["metadata"]["interval"] == "year"
    assert session["subscription_metadata"]["plan"] == "pro"
    assert session["success_url"].startswith("http") and "checkout=success" in session["success_url"]


def test_topup_checkout_charges_the_catalogue_price(fake_stripe):
    _, headers = _signup_and_login("checkouttop", plan=None)
    resp = client.post("/billing/checkout", headers=headers, json={"kind": "topup", "pack": "pack_60"})
    assert resp.status_code == 200, resp.text
    session = fake_stripe.sessions[0]
    assert session["mode"] == "payment"
    assert session["line_items"][0]["price_data"]["unit_amount"] == 1300
    assert session["metadata"]["pack"] == "pack_60" and session["metadata"]["kind"] == "topup"


@pytest.mark.parametrize("body", [
    {"kind": "subscription", "plan": "enterprise", "interval": "month"},
    {"kind": "subscription", "plan": "pro", "interval": "weekly"},
    {"kind": "topup", "pack": "pack_1000000"},
    {"kind": "gift"},
])
def test_checkout_rejects_invalid_or_unavailable_choices(fake_stripe, body):
    _, headers = _signup_and_login("checkoutbad", plan=None)
    resp = client.post("/billing/checkout", headers=headers, json=body)
    assert resp.status_code == 400
    assert fake_stripe.sessions == []


def test_checkout_creates_the_stripe_customer_once_and_reuses_it(fake_stripe):
    _, headers = _signup_and_login("checkoutcust", plan=None)
    client.post("/billing/checkout", headers=headers, json={"kind": "topup", "pack": "pack_20"})
    client.post("/billing/checkout", headers=headers, json={"kind": "topup", "pack": "pack_20"})
    assert len(fake_stripe.customers) == 1
    assert fake_stripe.sessions[0]["customer_id"] == fake_stripe.sessions[1]["customer_id"]


def test_a_second_subscription_checkout_is_refused_while_one_is_active(fake_stripe):
    email, headers = _signup_and_login("checkoutdup", plan=None)
    session = SessionLocal()
    try:
        user = session.query(models.User).filter_by(email=email).first()
        session.add(models.Subscription(user_id=user.id, plan="starter", interval="month", status="active"))
        session.commit()
    finally:
        session.close()
    resp = client.post("/billing/checkout", headers=headers,
                       json={"kind": "subscription", "plan": "pro", "interval": "month"})
    assert resp.status_code == 409
    assert fake_stripe.sessions == []


def test_webhook_rejects_a_bad_signature(fake_stripe):
    resp = client.post("/billing/webhook", content=b"{}", headers={"stripe-signature": "forged"})
    assert resp.status_code == 400


def test_webhook_applies_a_verified_event(fake_stripe):
    email, headers = _signup_and_login("webhookok", grant_credits=False, plan=None)
    session = SessionLocal()
    try:
        user = session.query(models.User).filter_by(email=email).first()
        fake_stripe.event = _event("checkout.session.completed", _topup_session(user))
    finally:
        session.close()

    resp = client.post("/billing/webhook", content=b"{}", headers={"stripe-signature": "good-signature"})

    assert resp.status_code == 200
    assert client.get("/me/credits", headers=headers).json()["topup"] == 20


def test_me_billing_reports_no_subscription_then_the_current_one(fake_stripe):
    email, headers = _signup_and_login("mebilling", plan=None)
    assert client.get("/me/billing", headers=headers).json()["subscription"] is None

    session = SessionLocal()
    try:
        user = session.query(models.User).filter_by(email=email).first()
        session.add(models.Subscription(
            user_id=user.id, plan="pro", interval="year", status="active",
            current_period_end=datetime.utcnow() + timedelta(days=100), cancel_at_period_end=True,
        ))
        session.commit()
    finally:
        session.close()

    sub = client.get("/me/billing", headers=headers).json()["subscription"]
    assert sub["plan"] == "pro" and sub["plan_name"] == "Pro" and sub["interval"] == "year"
    assert sub["status"] == "active" and sub["cancel_at_period_end"] is True
    assert sub["credits_per_month"] == 200


def test_me_billing_hides_zero_dollar_invoices(fake_stripe):
    """A scheduled downgrade (or other proration edge case) can leave a real
    $0 invoice on the account -- true, but confusing to show as a 'payment'.
    The row stays in the DB, it's just left out of what /me/billing returns."""
    email, headers = _signup_and_login("mebillingzero", plan=None)
    session = SessionLocal()
    try:
        user = session.query(models.User).filter_by(email=email).first()
        session.add(models.Payment(
            user_id=user.id, kind="subscription", description="Starter plan (monthly)",
            amount_cents=0, currency="usd", stripe_ref="in_zero",
        ))
        session.add(models.Payment(
            user_id=user.id, kind="subscription", description="Pro plan (monthly)",
            amount_cents=2900, currency="usd", stripe_ref="in_real",
        ))
        session.commit()
    finally:
        session.close()

    payments_list = client.get("/me/billing", headers=headers).json()["payments"]
    assert len(payments_list) == 1
    assert payments_list[0]["amount_cents"] == 2900


def test_invoice_paid_arriving_before_checkout_completed_still_activates_the_plan(db, stripe_sub):
    """Stripe doesn't guarantee event order (seen for real: invoice.paid came
    first). The invoice event must create the subscription from Stripe's own
    metadata, and the later checkout event must not knock it back to
    incomplete or double-grant credits."""
    user = _make_user(db)
    stripe_sub["sub"]["metadata"] = {
        "user_id": str(user.id), "kind": "subscription", "plan": "starter", "interval": "month",
    }
    subscriptions.handle_event(db, _event("invoice.paid", _invoice(new_shape=True)))
    sub = db.query(models.Subscription).filter_by(user_id=user.id).first()
    assert sub.status == "active" and sub.plan == "starter"
    assert _balances(db, user)["plan"] == 50

    subscriptions.handle_event(db, _event("checkout.session.completed", _sub_session(user)))
    db.refresh(sub)
    assert sub.status == "active"
    assert _balances(db, user)["plan"] == 50
    assert db.query(models.Payment).filter_by(user_id=user.id, kind="subscription").count() == 1


def test_invoice_for_an_unknown_subscription_without_our_metadata_is_ignored(db, stripe_sub):
    user = _make_user(db)
    stripe_sub["sub"]["metadata"] = {}
    subscriptions.handle_event(db, _event("invoice.paid", _invoice(sub_id="sub_stranger")))
    assert db.query(models.Subscription).filter_by(user_id=user.id).first() is None
    assert _balances(db, user)["plan"] == 0


def _queue_downgrade(db, user, to_plan="starter"):
    sub = db.query(models.Subscription).filter_by(user_id=user.id).first()
    sub.pending_plan, sub.pending_interval, sub.schedule_id = to_plan, "month", "sub_sched_1"
    db.commit()
    return sub


def _active_pro(db):
    user = _make_user(db)
    subscriptions.handle_event(db, _event("checkout.session.completed", _sub_session(user, plan="pro")))
    subscriptions.handle_event(db, _event("invoice.paid", _invoice()))
    return user


def test_renewal_invoice_applies_a_scheduled_downgrade_and_bills_the_new_plan(db, stripe_sub):
    user = _active_pro(db)
    assert _balances(db, user)["plan"] == 200
    sub = _queue_downgrade(db, user)
    subscriptions.handle_event(db, _event("invoice.paid", _invoice(reason="subscription_cycle", amount=1000, inv_id="in_renew")))
    db.refresh(sub)
    assert sub.plan == "starter" and sub.pending_plan is None and sub.schedule_id is None
    assert db.query(models.Payment).filter_by(stripe_ref="in_renew").first().description == "Starter plan (monthly)"
    assert _balances(db, user)["plan"] == 200   # above Starter's cap of 100: nothing added, nothing taken away


def test_a_proration_invoice_does_not_apply_the_scheduled_downgrade(db, stripe_sub):
    user = _active_pro(db)
    sub = _queue_downgrade(db, user)
    subscriptions.handle_event(db, _event("invoice.paid", _invoice(reason="subscription_update", amount=500, inv_id="in_prorate")))
    db.refresh(sub)
    assert sub.plan == "pro" and sub.pending_plan == "starter"


def test_subscription_updated_with_the_new_plan_clears_the_pending_change(db, stripe_sub):
    user = _active_pro(db)
    sub = _queue_downgrade(db, user)
    obj = {"id": "sub_1", "status": "active", "metadata": {"plan": "starter", "interval": "month"}}
    subscriptions.handle_event(db, _event("customer.subscription.updated", obj))
    db.refresh(sub)
    assert sub.plan == "starter" and sub.pending_plan is None


def test_a_deleted_subscription_clears_the_pending_change(db, stripe_sub):
    user = _active_pro(db)
    sub = _queue_downgrade(db, user)
    subscriptions.handle_event(db, _event("customer.subscription.deleted", {"id": "sub_1"}))
    db.refresh(sub)
    assert sub.status == "canceled" and sub.pending_plan is None
