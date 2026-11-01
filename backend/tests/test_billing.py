"""
Credit ledger + enforcement tests. Everything here runs without model
checkpoints: the enforcement is exercised through endpoints that fail
validation before any model is touched (invalid image upload) and through
/fact-check with the Claude/Brave call monkeypatched out, so the suite
stays green on a machine with no trained models.
"""
import io

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import billing
import main
import models
from database import SessionLocal
from main import app

from test_api import _signup_and_login, _unique_email, _unique_username

client = TestClient(app)


@pytest.fixture
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def _make_user(db, tag="bill"):
    user = models.User(
        email=_unique_email(tag), username=_unique_username(tag),
        hashed_password="x", is_verified=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _user_id(email):
    session = SessionLocal()
    try:
        return session.query(models.User).filter(models.User.email == email).first().id
    finally:
        session.close()


def _credits_for(email):
    session = SessionLocal()
    try:
        user = session.query(models.User).filter(models.User.email == email).first()
        return billing.get_balances(session, user)
    finally:
        session.close()


# ---------- ledger ----------

def test_new_user_starts_with_three_free_credits(db):
    user = _make_user(db)
    balances = billing.get_balances(db, user)
    assert balances == {"free": 3, "plan": 0, "topup": 0, "total": 3}


def test_free_signup_grant_happens_only_once(db):
    user = _make_user(db)
    billing.get_balances(db, user)
    billing.get_balances(db, user)
    billing.charge(db, user, 2, "test")
    # Spending down to 1 must not make the lazy grant fire again.
    assert billing.get_balances(db, user)["free"] == 1


def test_charge_reduces_balance(db):
    user = _make_user(db)
    billing.charge(db, user, 2, "test")
    assert billing.get_balances(db, user)["total"] == 1


def test_charge_with_insufficient_credits_raises_402_and_deducts_nothing(db):
    user = _make_user(db)
    with pytest.raises(HTTPException) as exc:
        billing.charge(db, user, 4, "test")
    assert exc.value.status_code == 402
    assert billing.get_balances(db, user)["total"] == 3


def test_charge_spends_free_then_plan_then_topup(db):
    user = _make_user(db)
    billing.get_balances(db, user)  # materialise the 3 free credits
    billing.grant(db, user, "plan", 10, "test plan grant")
    billing.grant(db, user, "topup", 10, "test top-up")

    billing.charge(db, user, 5, "test")  # 3 free + 2 plan
    assert billing.get_balances(db, user) == {"free": 0, "plan": 8, "topup": 10, "total": 18}

    billing.charge(db, user, 9, "test")  # 8 plan + 1 topup
    assert billing.get_balances(db, user) == {"free": 0, "plan": 0, "topup": 9, "total": 9}


def test_refund_restores_the_exact_buckets_that_were_charged(db):
    user = _make_user(db)
    billing.get_balances(db, user)
    billing.grant(db, user, "topup", 5, "test top-up")
    group = billing.charge(db, user, 4, "test")  # 3 free + 1 topup
    assert billing.get_balances(db, user) == {"free": 0, "plan": 0, "topup": 4, "total": 4}

    billing.refund(db, group)

    assert billing.get_balances(db, user) == {"free": 3, "plan": 0, "topup": 5, "total": 8}


def test_refund_is_idempotent(db):
    user = _make_user(db)
    group = billing.charge(db, user, 2, "test")
    billing.refund(db, group)
    billing.refund(db, group)
    assert billing.get_balances(db, user)["total"] == 3


def test_grant_rejects_unknown_bucket_and_non_positive_amount(db):
    user = _make_user(db)
    with pytest.raises(ValueError):
        billing.grant(db, user, "bogus", 5, "x")
    with pytest.raises(ValueError):
        billing.grant(db, user, "topup", 0, "x")


def test_charge_rejects_non_positive_cost(db):
    user = _make_user(db)
    with pytest.raises(ValueError):
        billing.charge(db, user, 0, "x")


def test_feature_costs_are_defined_for_every_metered_feature():
    assert billing.COSTS == {
        "image": 1, "audio": 1, "video": 3,
        "fact_check": 2, "geolocate": 1, "streetview_verify": 2,
    }


# ---------- /me/credits ----------

def test_me_credits_requires_auth():
    assert client.get("/me/credits").status_code == 401


def test_me_credits_reports_balances_and_costs():
    email, headers = _signup_and_login("mecredits", grant_credits=False, plan="starter")
    resp = client.get("/me/credits", headers=headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["free"] == 3 and data["total"] == 3
    assert data["costs"]["video"] == 3


# ---------- enforcement through real endpoints ----------

def _tiny_text_file():
    return {"file": ("not_an_image.jpg", io.BytesIO(b"definitely not an image"), "image/jpeg")}


def test_failed_analysis_is_refunded():
    email, headers = _signup_and_login("refund", grant_credits=False, plan="starter")
    resp = client.post("/analyze/image", headers=headers, files=_tiny_text_file())
    assert resp.status_code == 400  # invalid image, rejected before inference
    assert _credits_for(email)["total"] == 3


def test_analyze_returns_402_when_out_of_credits():
    email, headers = _signup_and_login("broke", grant_credits=False, plan="starter")
    session = SessionLocal()
    try:
        user = session.query(models.User).filter(models.User.email == email).first()
        billing.charge(session, user, 3, "drain")
    finally:
        session.close()

    resp = client.post("/analyze/image", headers=headers, files=_tiny_text_file())

    assert resp.status_code == 402
    assert "credit" in resp.json()["detail"].lower()


def test_fact_check_charges_two_credits(monkeypatch):
    email, headers = _signup_and_login("factcost", grant_credits=False, plan="starter")
    monkeypatch.setattr(main.fact_check, "run_fact_check", lambda claim, image_path=None: {
        "verdict": "SUPPORTED", "explanation": "ok", "sources": [],
    })

    resp = client.post("/fact-check", headers=headers, data={"claim": "water is wet"})

    assert resp.status_code == 200, resp.text
    assert _credits_for(email)["total"] == 1


def test_fact_check_with_one_credit_left_is_rejected(monkeypatch):
    email, headers = _signup_and_login("factshort", grant_credits=False, plan="starter")
    monkeypatch.setattr(main.fact_check, "run_fact_check", lambda claim, image_path=None: {
        "verdict": "SUPPORTED", "explanation": "ok", "sources": [],
    })
    assert client.post("/fact-check", headers=headers, data={"claim": "a"}).status_code == 200

    resp = client.post("/fact-check", headers=headers, data={"claim": "b"})  # 1 credit left, costs 2

    assert resp.status_code == 402
    assert _credits_for(email)["total"] == 1


# ---------- daily safety ceilings (not a user-facing limit) ----------

def test_daily_safety_ceilings_are_one_hundred():
    assert main.FACT_CHECK_DAILY_LIMIT == 100
    assert main.STREETVIEW_VERIFY_DAILY_LIMIT == 100


def test_stats_api_does_not_expose_the_safety_ceilings():
    _, headers = _signup_and_login("hiddencap", plan="starter")
    data = client.get("/me/stats", headers=headers).json()
    for key in ("fact_checks_today", "fact_checks_daily_limit",
                "verifications_today", "verifications_daily_limit"):
        assert key not in data


def test_fact_check_ceiling_stops_a_runaway_script_without_revealing_the_number(monkeypatch):
    _, headers = _signup_and_login("runaway", plan="starter")
    monkeypatch.setattr(main.fact_check, "run_fact_check", lambda claim, image_path=None: {
        "verdict": "UNCLEAR", "explanation": "e", "sources": [],
    })
    monkeypatch.setattr(main, "FACT_CHECK_DAILY_LIMIT", 2)
    for _ in range(2):
        assert client.post("/fact-check", headers=headers, data={"claim": "x"}).status_code == 200

    resp = client.post("/fact-check", headers=headers, data={"claim": "one too many"})

    assert resp.status_code == 429
    assert not any(ch.isdigit() for ch in resp.json()["detail"])


def test_a_request_stopped_by_the_ceiling_is_not_charged(monkeypatch):
    email, headers = _signup_and_login("ceilingrefund", plan="starter")
    monkeypatch.setattr(main.fact_check, "run_fact_check", lambda claim, image_path=None: {
        "verdict": "UNCLEAR", "explanation": "e", "sources": [],
    })
    monkeypatch.setattr(main, "FACT_CHECK_DAILY_LIMIT", 1)
    assert client.post("/fact-check", headers=headers, data={"claim": "x"}).status_code == 200
    before = _credits_for(email)["total"]

    assert client.post("/fact-check", headers=headers, data={"claim": "y"}).status_code == 429

    assert _credits_for(email)["total"] == before
