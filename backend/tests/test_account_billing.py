"""
Account/billing page backend: credit history, cancel/resume, plan change,
card on file and the Stripe portal link. Stripe itself is faked.
"""
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

import billing
import models
import payments
from database import SessionLocal
from main import app

from test_api import _signup_and_login
from test_subscriptions import _clean_billing_tables, fake_stripe  # noqa: F401  (fixtures)

client = TestClient(app)


def _subscribe(email, plan="starter", interval="month", status="active"):
    session = SessionLocal()
    try:
        user = session.query(models.User).filter_by(email=email).first()
        user.stripe_customer_id = f"cus_acct_{user.id}"
        session.add(models.Subscription(
            user_id=user.id, plan=plan, interval=interval, status=status,
            stripe_subscription_id=f"sub_acct_{user.id}",
            current_period_end=datetime.utcnow() + timedelta(days=20),
        ))
        session.commit()
        return user.id
    finally:
        session.close()


def _give_plan_credits(email, amount):
    session = SessionLocal()
    try:
        user = session.query(models.User).filter_by(email=email).first()
        billing.grant(session, user, "plan", amount, "test plan credits")
    finally:
        session.close()


def _stored(email):
    session = SessionLocal()
    try:
        user = session.query(models.User).filter_by(email=email).first()
        return session.query(models.Subscription).filter_by(user_id=user.id).first()
    finally:
        session.close()


@pytest.fixture
def stripe_calls(monkeypatch, fake_stripe):
    calls = {"modify": [], "portal": [], "schedule": [], "release": []}
    state = {"cancel": False}

    def retrieve(sub_id):
        return {"id": sub_id, "status": "active", "cancel_at_period_end": state["cancel"],
                "items": {"data": [{"id": "si_1", "price": {"product": "prod_1"}}]}}

    def modify(sub_id, **params):
        calls["modify"].append((sub_id, params))
        if "cancel_at_period_end" in params:
            state["cancel"] = params["cancel_at_period_end"]
        return {"id": sub_id, "status": "active", "cancel_at_period_end": state["cancel"]}

    def create_schedule(sub_id):
        calls["schedule"].append(("create", sub_id))
        return {"id": "sub_sched_1", "phases": [{
            "start_date": 1793521740, "end_date": 1796113740,
            "items": [{"price": "price_current", "quantity": 1}]}]}

    def update_schedule(schedule_id, **params):
        calls["schedule"].append(("update", schedule_id, params))
        return {"id": schedule_id}

    monkeypatch.setattr(payments, "create_schedule", create_schedule)
    monkeypatch.setattr(payments, "update_schedule", update_schedule)
    monkeypatch.setattr(payments, "release_schedule", lambda sid: calls["release"].append(sid) or {})
    monkeypatch.setattr(payments, "retrieve_subscription", retrieve)
    monkeypatch.setattr(payments, "modify_subscription", modify)
    monkeypatch.setattr(payments, "create_product", lambda name, metadata=None: "prod_active_1")
    monkeypatch.setattr(payments, "retrieve_default_card",
                        lambda sub_id, cus: {"brand": "visa", "last4": "4242", "exp_month": 12, "exp_year": 2030})
    monkeypatch.setattr(payments, "create_portal_session",
                        lambda cus, url: calls["portal"].append((cus, url)) or "https://billing.stripe.test/p/1")
    return calls


def test_credits_endpoint_reports_each_bucket_and_the_plan_id():
    _, headers = _signup_and_login("buckets", plan="starter")
    data = client.get("/me/credits", headers=headers).json()
    assert data["plan"] == "starter"
    assert {"free", "plan_credits", "topup", "total"} <= set(data)
    assert data["total"] == data["free"] + data["plan_credits"] + data["topup"]


def test_credit_history_requires_auth_and_lists_only_own_rows_newest_first():
    assert client.get("/me/credits/history").status_code == 401
    _, headers = _signup_and_login("hist", plan=None)
    _, other = _signup_and_login("hist2", plan=None)
    rows = client.get("/me/credits/history", headers=headers).json()
    assert rows and all({"bucket", "amount", "reason", "created_at"} <= set(r) for r in rows)
    assert [r["id"] for r in rows] == sorted((r["id"] for r in rows), reverse=True)
    other_ids = {r["id"] for r in client.get("/me/credits/history", headers=other).json()}
    assert not other_ids & {r["id"] for r in rows}


def test_cancel_and_resume_toggle_cancel_at_period_end(stripe_calls):
    email, headers = _signup_and_login("cancel", plan=None)
    _subscribe(email)
    resp = client.post("/billing/cancel", headers=headers)
    assert resp.status_code == 200 and resp.json()["subscription"]["cancel_at_period_end"] is True
    assert stripe_calls["modify"][-1][1] == {"cancel_at_period_end": True}
    assert _stored(email).cancel_at_period_end is True

    resp = client.post("/billing/resume", headers=headers)
    assert resp.json()["subscription"]["cancel_at_period_end"] is False
    assert _stored(email).cancel_at_period_end is False


def test_cancel_without_a_subscription_is_refused(stripe_calls):
    _, headers = _signup_and_login("nosub", plan=None)
    assert client.post("/billing/cancel", headers=headers).status_code == 409


def test_billing_management_needs_auth_and_configured_payments(monkeypatch):
    for path in ("/billing/cancel", "/billing/resume", "/billing/portal"):
        assert client.post(path).status_code == 401
    monkeypatch.setattr(payments, "is_configured", lambda: False)
    email, headers = _signup_and_login("unconfigured", plan=None)
    _subscribe(email)
    assert client.post("/billing/cancel", headers=headers).status_code == 503


def test_upgrade_changes_plan_prorated_and_tops_up_the_extra_credits(stripe_calls):
    email, headers = _signup_and_login("upgrade", plan=None, grant_credits=False)
    _subscribe(email, plan="starter")
    _give_plan_credits(email, 50)   # what the Starter invoice granted
    before = client.get("/me/credits", headers=headers).json()
    resp = client.post("/billing/change-plan", headers=headers, json={"plan": "pro", "interval": "month"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["subscription"]["plan"] == "pro"
    _, params = stripe_calls["modify"][-1]
    assert params["items"][0]["id"] == "si_1"
    assert params["items"][0]["price_data"]["unit_amount"] == 2900
    assert params["items"][0]["price_data"]["product"] == "prod_active_1"
    assert params["proration_behavior"] == "always_invoice"
    assert params["metadata"]["plan"] == "pro"
    after = client.get("/me/credits", headers=headers).json()
    assert after["plan_credits"] - before["plan_credits"] == 150  # 200 - 50
    assert after["plan"] == "pro" and "street_view" in after["features"]


def test_downgrade_is_scheduled_for_period_end_and_changes_nothing_now(stripe_calls):
    email, headers = _signup_and_login("downgrade", plan=None, grant_credits=False)
    _subscribe(email, plan="pro")
    _give_plan_credits(email, 120)
    before = client.get("/me/credits", headers=headers).json()
    resp = client.post("/billing/change-plan", headers=headers, json={"plan": "starter", "interval": "month"})
    assert resp.status_code == 200, resp.text
    pending = resp.json()["subscription"]["pending_change"]
    assert pending["plan"] == "starter" and pending["interval"] == "month" and pending["effective"]
    # still Pro with Pro's features and every credit
    after = client.get("/me/credits", headers=headers).json()
    assert after["plan"] == "pro" and "street_view" in after["features"] and after["total"] == before["total"]
    assert _stored(email).plan == "pro"
    # no immediate subscription edit and no proration: only a schedule
    assert not stripe_calls["modify"]
    kind, schedule_id, params = stripe_calls["schedule"][-1]
    assert kind == "update" and schedule_id == "sub_sched_1" and params["end_behavior"] == "release"
    first, second = params["phases"]
    assert first["items"][0]["price"] == "price_current" and first["end_date"] == 1796113740
    assert second["items"][0]["price_data"]["unit_amount"] == 1000
    assert second["items"][0]["price_data"]["product"] == "prod_active_1"
    assert second["metadata"]["plan"] == "starter"
    assert second["duration"] == {"interval": "month", "interval_count": 1} and "iterations" not in second


def test_annual_to_monthly_on_the_same_plan_is_a_scheduled_downgrade(stripe_calls):
    email, headers = _signup_and_login("annualdown", plan=None, grant_credits=False)
    _subscribe(email, plan="pro", interval="year")
    resp = client.post("/billing/change-plan", headers=headers, json={"plan": "pro", "interval": "month"})
    assert resp.json()["subscription"]["pending_change"]["interval"] == "month"
    assert not stripe_calls["modify"]


def test_monthly_to_annual_on_the_same_plan_applies_at_once(stripe_calls):
    email, headers = _signup_and_login("monthlyup", plan=None, grant_credits=False)
    _subscribe(email, plan="starter")
    resp = client.post("/billing/change-plan", headers=headers, json={"plan": "starter", "interval": "year"})
    assert resp.status_code == 200 and resp.json()["subscription"]["interval"] == "year"
    assert stripe_calls["modify"] and not stripe_calls["schedule"]


def test_keeping_the_current_plan_cancels_the_scheduled_change(stripe_calls):
    email, headers = _signup_and_login("keepplan", plan=None, grant_credits=False)
    _subscribe(email, plan="pro")
    client.post("/billing/change-plan", headers=headers, json={"plan": "starter", "interval": "month"})
    resp = client.delete("/billing/pending-change", headers=headers)
    assert resp.status_code == 200 and resp.json()["subscription"]["pending_change"] is None
    assert stripe_calls["release"] == ["sub_sched_1"]
    assert client.delete("/billing/pending-change", headers=headers).status_code == 409


def test_choosing_the_current_plan_again_while_a_downgrade_is_queued_cancels_it(stripe_calls):
    email, headers = _signup_and_login("again", plan=None, grant_credits=False)
    _subscribe(email, plan="pro")
    client.post("/billing/change-plan", headers=headers, json={"plan": "starter", "interval": "month"})
    resp = client.post("/billing/change-plan", headers=headers, json={"plan": "pro", "interval": "month"})
    assert resp.status_code == 200 and resp.json()["subscription"]["pending_change"] is None


def test_scheduling_the_same_downgrade_twice_is_refused(stripe_calls):
    email, headers = _signup_and_login("twice2", plan=None, grant_credits=False)
    _subscribe(email, plan="pro")
    body = {"plan": "starter", "interval": "month"}
    assert client.post("/billing/change-plan", headers=headers, json=body).status_code == 200
    assert client.post("/billing/change-plan", headers=headers, json=body).status_code == 409


def test_cancelling_the_subscription_drops_a_queued_downgrade(stripe_calls):
    email, headers = _signup_and_login("supersede", plan=None, grant_credits=False)
    _subscribe(email, plan="pro", interval="year")
    client.post("/billing/change-plan", headers=headers, json={"plan": "starter", "interval": "year"})
    assert client.get("/me/billing", headers=headers).json()["subscription"]["pending_change"]["plan"] == "starter"
    resp = client.post("/billing/cancel", headers=headers)
    assert resp.json()["subscription"]["pending_change"] is None and stripe_calls["release"]


def test_an_upgrade_drops_a_queued_downgrade(stripe_calls):
    email, headers = _signup_and_login("upgradequeue", plan=None, grant_credits=False)
    _subscribe(email, plan="pro")
    client.post("/billing/change-plan", headers=headers, json={"plan": "starter", "interval": "month"})
    resp = client.post("/billing/change-plan", headers=headers, json={"plan": "pro", "interval": "year"})
    assert resp.status_code == 200 and resp.json()["subscription"]["pending_change"] is None
    assert stripe_calls["release"] == ["sub_sched_1"] and stripe_calls["modify"]


def test_a_failed_schedule_is_released_and_nothing_is_recorded(stripe_calls, monkeypatch):
    def refuse(schedule_id, **params):
        raise payments.PaymentError("Stripe said no.")
    monkeypatch.setattr(payments, "update_schedule", refuse)
    email, headers = _signup_and_login("sched_fail", plan=None, grant_credits=False)
    _subscribe(email, plan="pro")
    resp = client.post("/billing/change-plan", headers=headers, json={"plan": "starter", "interval": "month"})
    assert resp.status_code == 502 and resp.json()["detail"] == "Stripe said no."
    assert stripe_calls["release"] == ["sub_sched_1"]
    assert _stored(email).pending_plan is None


def test_change_plan_rejects_bad_requests(stripe_calls):
    email, headers = _signup_and_login("badchange", plan=None)
    _subscribe(email, plan="starter")
    post = lambda body: client.post("/billing/change-plan", headers=headers, json=body).status_code
    assert post({"plan": "starter", "interval": "month"}) == 409   # same plan
    assert post({"plan": "nope", "interval": "month"}) == 400
    assert post({"plan": "pro", "interval": "week"}) == 400
    assert not stripe_calls["modify"]


def test_subscription_updated_webhook_mirrors_a_plan_change(db_session=None):
    from subscriptions import _on_subscription_updated
    session = SessionLocal()
    try:
        email, _ = _signup_and_login("mirror", plan=None)
        uid = _subscribe(email, plan="starter")
        sub = session.query(models.Subscription).filter_by(user_id=uid).first()
        _on_subscription_updated(session, {
            "id": sub.stripe_subscription_id, "status": "active",
            "metadata": {"plan": "pro", "interval": "year"},
        })
        session.commit()
        session.refresh(sub)
        assert (sub.plan, sub.interval) == ("pro", "year")
    finally:
        session.close()


def test_payment_method_returns_the_card_or_none(stripe_calls, monkeypatch):
    email, headers = _signup_and_login("card", plan=None)
    assert client.get("/me/payment-method", headers=headers).json() == {"card": None}  # no subscription
    _subscribe(email)
    card = client.get("/me/payment-method", headers=headers).json()["card"]
    assert card["brand"] == "visa" and card["last4"] == "4242"

    def boom(*a):
        raise RuntimeError("stripe is down")
    monkeypatch.setattr(payments, "retrieve_default_card", boom)
    assert client.get("/me/payment-method", headers=headers).json() == {"card": None}


def test_portal_link_needs_a_customer_and_returns_the_stripe_url(stripe_calls):
    email, headers = _signup_and_login("portal", plan=None)
    assert client.post("/billing/portal", headers=headers).status_code == 409
    _subscribe(email)
    resp = client.post("/billing/portal", headers=headers)
    assert resp.status_code == 200 and resp.json()["url"] == "https://billing.stripe.test/p/1"
    assert stripe_calls["portal"][0][1].endswith("/dashboard/account")


def test_stripe_refusals_become_a_readable_502_not_a_crash(stripe_calls, monkeypatch):
    def refuse(*a, **k):
        raise payments.PaymentError("Your card was declined.")
    monkeypatch.setattr(payments, "modify_subscription", refuse)
    email, headers = _signup_and_login("refused", plan=None)
    _subscribe(email)
    for call in (lambda: client.post("/billing/cancel", headers=headers),
                 lambda: client.post("/billing/change-plan", headers=headers, json={"plan": "pro", "interval": "month"})):
        resp = call()
        assert resp.status_code == 502 and resp.json()["detail"] == "Your card was declined."


def test_upgrade_after_a_downgrade_cannot_mint_credits(stripe_calls):
    email, headers = _signup_and_login("cycler", plan=None, grant_credits=False)
    _subscribe(email, plan="starter")
    _give_plan_credits(email, 50)
    switch = lambda plan: client.post("/billing/change-plan", headers=headers, json={"plan": plan, "interval": "month"})
    total = lambda: client.get("/me/credits", headers=headers).json()["plan_credits"]
    assert switch("pro").status_code == 200 and total() == 200
    for _ in range(3):
        assert switch("starter").status_code == 200 and total() == 200   # queued, nothing changes
        assert switch("pro").status_code == 200 and total() == 200       # cancels the queue


def test_downgrade_is_refused_while_the_plan_is_set_to_cancel(stripe_calls):
    email, headers = _signup_and_login("cancelthendown", plan=None, grant_credits=False)
    _subscribe(email, plan="pro")
    client.post("/billing/cancel", headers=headers)
    resp = client.post("/billing/change-plan", headers=headers, json={"plan": "starter", "interval": "month"})
    assert resp.status_code == 409 and "Keep my plan" in resp.json()["detail"]
    assert not stripe_calls["schedule"]
    # resuming makes the downgrade possible again
    client.post("/billing/resume", headers=headers)
    assert client.post("/billing/change-plan", headers=headers, json={"plan": "starter", "interval": "month"}).status_code == 200


# ---------- payment method lookup against Stripe's real shapes ----------

class _FakeObj(dict):
    def to_dict(self):
        return dict(self)


def _fake_methods(monkeypatch, sub_method, customer_method=None):
    import stripe
    monkeypatch.setattr(payments, "_key", lambda: "sk_test_x")
    monkeypatch.setattr(stripe.Subscription, "retrieve",
                        lambda *a, **k: _FakeObj({"default_payment_method": sub_method}))
    monkeypatch.setattr(stripe.Customer, "retrieve",
                        lambda *a, **k: _FakeObj({"invoice_settings": {"default_payment_method": customer_method}}))


def test_a_card_is_described_with_brand_last4_and_expiry(monkeypatch):
    _fake_methods(monkeypatch, {"type": "card", "card": {"brand": "mastercard", "last4": "4444", "exp_month": 3, "exp_year": 2031}})
    card = payments.retrieve_default_card("sub_1", "cus_1")
    assert card["last4"] == "4444" and card["exp_year"] == 2031 and card["label"] == "Mastercard ending in 4444"


def test_stripe_link_is_described_instead_of_reported_as_no_payment_method(monkeypatch):
    """Seen for real: the portal saved the customer's Link wallet as default."""
    _fake_methods(monkeypatch, {"type": "link", "link": {"email": "umar@example.com"}})
    method = payments.retrieve_default_card("sub_1", "cus_1")
    assert method["type"] == "link" and method["label"] == "Stripe Link (umar@example.com)"
    assert "last4" not in method


def test_other_method_types_get_a_readable_label(monkeypatch):
    _fake_methods(monkeypatch, {"type": "us_bank_account", "us_bank_account": {"bank_name": "STRIPE TEST BANK", "last4": "6789"}})
    assert payments.retrieve_default_card("sub_1", "cus_1")["label"] == "STRIPE TEST BANK ending in 6789"
    _fake_methods(monkeypatch, {"type": "cashapp"})
    assert payments.retrieve_default_card("sub_1", "cus_1")["label"] == "Cashapp"


def test_falls_back_to_the_customers_default_and_returns_none_when_there_is_none(monkeypatch):
    _fake_methods(monkeypatch, None, {"type": "card", "card": {"brand": "visa", "last4": "4242"}})
    assert payments.retrieve_default_card("sub_1", "cus_1")["last4"] == "4242"
    _fake_methods(monkeypatch, None, None)
    assert payments.retrieve_default_card("sub_1", "cus_1") is None


def test_checkout_is_limited_to_cards(monkeypatch):
    import stripe
    seen = {}
    monkeypatch.setattr(payments, "_key", lambda: "sk_test_x")
    monkeypatch.setattr(stripe.checkout.Session, "create",
                        lambda **kw: seen.update(kw) or {"id": "cs_1", "url": "https://x.test"})
    payments.create_checkout_session(
        customer_id="cus_1", mode="payment", line_items=[], metadata={},
        success_url="https://a", cancel_url="https://b")
    assert seen["payment_method_types"] == ["card"]
