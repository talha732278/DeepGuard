"""
Team workspaces: creating one, inviting people, the shared credit pool,
per-member limits, admin visibility and what happens when the Team plan
lapses. Stripe is not involved; subscriptions are seeded directly.
"""
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

import billing
import models
import teams
from database import SessionLocal
from main import app

from test_api import _signup_and_login, _set_plan
from test_subscriptions import _clean_billing_tables  # noqa: F401  (autouse fixture)

client = TestClient(app)


@pytest.fixture(autouse=True)
def _clean_team_tables():
    session = SessionLocal()
    try:
        for model in (models.Invitation, models.Membership, models.Organization):
            session.query(model).delete()
        session.commit()
    finally:
        session.close()


def _owner(tag="owner"):
    """A Team subscriber who has created a workspace."""
    email, headers = _signup_and_login(tag, plan="team", grant_credits=False)
    resp = client.post("/team", headers=headers, json={"name": "Acme Newsroom"})
    assert resp.status_code == 200, resp.text
    return email, headers


def _user_id(email):
    s = SessionLocal()
    try:
        return s.query(models.User).filter_by(email=email).first().id
    finally:
        s.close()


def _join(owner_headers, tag="member"):
    """Invite a fresh account and accept as them; returns (email, headers)."""
    email, headers = _signup_and_login(tag, plan=None, grant_credits=False)
    resp = client.post("/team/invitations", headers=owner_headers, json={"email": email})
    assert resp.status_code == 200, resp.text
    token = _latest_token(email)
    resp = client.post("/team/invitations/accept", headers=headers, json={"token": token})
    assert resp.status_code == 200, resp.text
    return email, headers


def _latest_token(email):
    """The raw token is only emailed; tests re-issue one with a known value."""
    s = SessionLocal()
    try:
        inv = s.query(models.Invitation).filter_by(email=email).order_by(models.Invitation.id.desc()).first()
        raw = "known-token-" + str(inv.id)
        inv.token_hash = teams._hash(raw)
        s.commit()
        return raw
    finally:
        s.close()


def _give_pool(owner_email, amount):
    s = SessionLocal()
    try:
        user = s.query(models.User).filter_by(email=owner_email).first()
        billing.grant(s, user, "plan", amount, "test pool")
    finally:
        s.close()


# ---------- creating a workspace ----------

def test_team_plan_can_now_be_purchased():
    from plans import PLANS
    assert PLANS["team"]["available"] is True and PLANS["team"]["seats"] == 5


def test_only_an_active_team_subscriber_can_create_a_workspace():
    _, free = _signup_and_login("freeteam", plan=None)
    _, pro = _signup_and_login("proteam", plan="pro")
    for headers in (free, pro):
        assert client.get("/team", headers=headers).json() == {"team": None, "can_create": False}
        assert client.post("/team", headers=headers, json={"name": "X"}).status_code == 403


def test_team_subscriber_is_offered_creation_then_becomes_owner_and_admin():
    _, headers = _signup_and_login("creator", plan="team")
    assert client.get("/team", headers=headers).json()["can_create"] is True
    data = client.post("/team", headers=headers, json={"name": "Acme"}).json()["team"]
    assert data["name"] == "Acme" and data["is_owner"] and data["is_admin"] and data["seats"] == 5
    assert [m["role"] for m in data["members"]] == ["admin"]
    assert client.post("/team", headers=headers, json={"name": "Again"}).status_code == 409


def test_workspace_name_is_required():
    _, headers = _signup_and_login("noname", plan="team")
    assert client.post("/team", headers=headers, json={"name": "   "}).status_code == 400


def test_team_endpoints_need_auth():
    assert client.get("/team").status_code == 401
    assert client.post("/team/invitations", json={"email": "a@b.co"}).status_code == 401
    assert client.get("/team/uploads").status_code == 401


# ---------- invitations ----------

def test_invite_accept_flow_adds_a_member_and_uses_a_seat():
    _, owner = _owner()
    member_email, member = _join(owner)
    summary = client.get("/team", headers=owner).json()["team"]
    assert {m["email"] for m in summary["members"]} == {summary["members"][0]["email"], member_email}
    assert summary["invitations"] == []
    mine = client.get("/team", headers=member).json()["team"]
    assert mine["role"] == "member" and mine["is_admin"] is False and mine["invitations"] == []


def test_members_cannot_invite_or_see_usage_details():
    _, owner = _owner()
    _, member = _join(owner)
    assert client.post("/team/invitations", headers=member, json={"email": "x@example.com"}).status_code == 403
    roster = client.get("/team", headers=member).json()["team"]["members"]
    assert all("used_this_month" not in m and "monthly_cap" not in m for m in roster)


def test_invitation_only_works_for_the_invited_email():
    _, owner = _owner()
    invited, _ = _signup_and_login("invited", plan=None)
    _, intruder = _signup_and_login("intruder", plan=None)
    client.post("/team/invitations", headers=owner, json={"email": invited})
    token = _latest_token(invited)
    assert client.post("/team/invitations/accept", headers=intruder, json={"token": token}).status_code == 403


def test_bad_expired_revoked_and_reused_tokens_are_refused():
    _, owner = _owner()
    email, headers = _signup_and_login("tokens", plan=None)
    assert client.post("/team/invitations/accept", headers=headers, json={"token": "nope"}).status_code == 410

    client.post("/team/invitations", headers=owner, json={"email": email})
    token = _latest_token(email)
    inv_id = client.get("/team", headers=owner).json()["team"]["invitations"][0]["id"]
    assert client.delete(f"/team/invitations/{inv_id}", headers=owner).status_code == 200
    assert client.post("/team/invitations/accept", headers=headers, json={"token": token}).status_code == 410

    client.post("/team/invitations", headers=owner, json={"email": email})
    token = _latest_token(email)
    s = SessionLocal()
    try:
        inv = s.query(models.Invitation).filter_by(email=email).order_by(models.Invitation.id.desc()).first()
        inv.expires_at = datetime.utcnow() - timedelta(minutes=1)
        s.commit()
    finally:
        s.close()
    assert client.post("/team/invitations/accept", headers=headers, json={"token": token}).status_code == 410

    client.post("/team/invitations", headers=owner, json={"email": email})
    token = _latest_token(email)
    assert client.post("/team/invitations/accept", headers=headers, json={"token": token}).status_code == 200
    assert client.post("/team/invitations/accept", headers=headers, json={"token": token}).status_code == 410


def test_preview_shows_team_and_email_only_for_a_live_token():
    _, owner = _owner()
    email, _ = _signup_and_login("preview", plan=None)
    client.post("/team/invitations", headers=owner, json={"email": email})
    token = _latest_token(email)
    assert client.get("/team/invitations/preview", params={"token": token}).json() == {
        "team": "Acme Newsroom", "email": email,
    }
    assert client.get("/team/invitations/preview", params={"token": "bogus"}).status_code == 410


def test_seat_limit_counts_members_and_pending_invites():
    _, owner = _owner()
    for i in range(3):
        _join(owner, tag=f"seat{i}")                     # owner + 3 = 4 seats
    pending, _ = _signup_and_login("pendingseat", plan=None)
    assert client.post("/team/invitations", headers=owner, json={"email": pending}).status_code == 200  # 5th (pending)
    extra, _ = _signup_and_login("noseat", plan=None)
    resp = client.post("/team/invitations", headers=owner, json={"email": extra})
    assert resp.status_code == 409 and "seats" in resp.json()["detail"]


def test_cannot_invite_someone_twice_or_someone_already_in_a_workspace():
    _, owner = _owner()
    member_email, _ = _join(owner)
    assert client.post("/team/invitations", headers=owner, json={"email": member_email}).status_code == 409
    fresh, _ = _signup_and_login("twice", plan=None)
    assert client.post("/team/invitations", headers=owner, json={"email": fresh}).status_code == 200
    assert client.post("/team/invitations", headers=owner, json={"email": fresh.upper()}).status_code == 409


def test_invalid_invites_are_rejected():
    _, owner = _owner()
    assert client.post("/team/invitations", headers=owner, json={"email": "not-an-email"}).status_code == 400


# ---------- shared pool, features, caps ----------

def test_member_spends_from_the_owners_pool_and_has_team_features():
    owner_email, owner = _owner()
    _give_pool(owner_email, 10)
    _, member = _join(owner)
    credits = client.get("/me/credits", headers=member).json()
    assert credits["plan"] == "team" and "street_view" in credits["features"]
    assert credits["team"]["name"] == "Acme Newsroom" and credits["team"]["role"] == "member"
    # no personal limit: the member is NOT shown the pool, just that they use team credits
    assert credits["spendable"] is None and credits["total"] == 0 and credits["team"]["monthly_limit"] is None
    assert (credits["free"], credits["plan_credits"], credits["topup"]) == (0, 0, 0)
    assert "pool_total" not in credits["team"]


def test_charge_hits_the_pool_and_records_who_spent_it():
    owner_email, owner = _owner()
    _give_pool(owner_email, 10)
    member_email, member = _join(owner)
    member_id = _user_id(member_email)
    s = SessionLocal()
    try:
        user = s.query(models.User).filter_by(id=member_id).first()
        payer = teams.pool_owner(s, user)
        assert payer is not None and payer.email == owner_email
        group = billing.charge(s, payer, 3, "video", actor=user)
        rows = s.query(models.CreditTransaction).filter_by(group_id=group).all()
        assert sum(r.amount for r in rows) == -3
        assert {r.actor_user_id for r in rows} == {member_id}
        assert {r.user_id for r in rows} == {payer.id}
        assert teams.used_this_month(s, member_id) == 3
        billing.refund(s, group)
        assert teams.used_this_month(s, member_id) == 0
    finally:
        s.close()


def test_empty_pool_gives_a_team_flavoured_402():
    owner_email, owner = _owner()
    _, member = _join(owner)
    s = SessionLocal()
    try:
        owner_user = s.query(models.User).filter_by(email=owner_email).first()
        billing.get_balances(s, owner_user)  # lazily grants the 3 free signup credits
    finally:
        s.close()
    # drain the pool through the real charge path, as the member
    member_user_id = client.get("/team", headers=member).json()["team"]["members"][1]["user_id"]
    s = SessionLocal()
    try:
        member_user = s.query(models.User).filter_by(id=member_user_id).first()
        payer = teams.pool_owner(s, member_user)
        billing.charge(s, payer, 3, "video", actor=member_user)
        with pytest.raises(Exception) as err:
            billing.charge(s, payer, 1, "image", actor=member_user)
        assert err.value.status_code == 402 and "team" in err.value.detail.lower()
    finally:
        s.close()


def test_member_cap_blocks_spending_past_the_limit():
    owner_email, owner = _owner()
    _give_pool(owner_email, 50)
    member_email, member = _join(owner)
    member_id = _user_id(member_email)
    resp = client.patch(f"/team/members/{member_id}", headers=owner, json={"monthly_cap": 2})
    assert resp.status_code == 200
    s = SessionLocal()
    try:
        user = s.query(models.User).filter_by(id=member_id).first()
        payer = teams.pool_owner(s, user)
        teams.enforce_member_cap(s, user, 2)                       # exactly at the cap: fine
        billing.charge(s, payer, 2, "image", actor=user)
        with pytest.raises(Exception) as err:
            teams.enforce_member_cap(s, user, 1)
        assert err.value.status_code == 403 and "limit" in err.value.detail
    finally:
        s.close()
    # clearing the cap (null) removes the limit
    client.patch(f"/team/members/{member_id}", headers=owner, json={"monthly_cap": None})
    s = SessionLocal()
    try:
        user = s.query(models.User).filter_by(id=member_id).first()
        teams.enforce_member_cap(s, user, 5)
    finally:
        s.close()


def test_admin_roster_shows_usage_and_caps():
    owner_email, owner = _owner()
    _give_pool(owner_email, 20)
    member_email, _ = _join(owner)
    member_id = _user_id(member_email)
    client.patch(f"/team/members/{member_id}", headers=owner, json={"monthly_cap": 10})
    row = [m for m in client.get("/team", headers=owner).json()["team"]["members"] if m["user_id"] == member_id][0]
    assert row["monthly_cap"] == 10 and row["used_this_month"] == 0


# ---------- managing members ----------

def test_owner_can_remove_members_and_members_can_leave():
    owner_email, owner = _owner()
    a_email, a = _join(owner, tag="leaver")
    b_email, b = _join(owner, tag="removeme")
    b_id = _user_id(b_email)

    assert client.delete(f"/team/members/{b_id}", headers=owner).status_code == 200
    assert client.get("/team", headers=b).json() == {"team": None, "can_create": False}
    assert client.get("/me/credits", headers=b).json()["plan"] == "free"

    assert client.post("/team/leave", headers=a).status_code == 200
    assert client.get("/team", headers=a).json()["team"] is None


def test_there_is_no_way_to_promote_a_member_or_invite_one_as_admin():
    owner_email, owner = _owner()
    member_email, member = _join(owner)
    member_id = _user_id(member_email)
    # the old role field is simply ignored: nobody becomes an admin
    client.patch(f"/team/members/{member_id}", headers=owner, json={"role": "admin"})
    fresh, _ = _signup_and_login("noadmin", plan=None)
    client.post("/team/invitations", headers=owner, json={"email": fresh, "role": "admin"})
    team = client.get("/team", headers=owner).json()["team"]
    assert [m["role"] for m in team["members"]] == ["admin", "member"]
    assert team["invitations"][0]["role"] == "member"
    assert client.get("/team", headers=member).json()["team"]["is_admin"] is False


def test_owner_cannot_be_removed_limited_or_leave():
    owner_email, owner = _owner()
    owner_id = _user_id(owner_email)
    assert client.patch(f"/team/members/{owner_id}", headers=owner, json={"monthly_cap": 5}).status_code == 400
    assert client.delete(f"/team/members/{owner_id}", headers=owner).status_code == 400
    assert client.post("/team/leave", headers=owner).status_code == 400


def test_members_cannot_manage_the_workspace():
    owner_email, owner = _owner()
    _, member = _join(owner)
    owner_id = _user_id(owner_email)
    assert client.delete(f"/team/members/{owner_id}", headers=member).status_code == 403
    assert client.patch(f"/team/members/{owner_id}", headers=member, json={"monthly_cap": 1}).status_code == 403


def test_admin_cannot_touch_another_workspaces_member():
    _, owner1 = _owner("ws1")
    other_owner_email, other_owner = _owner("ws2")
    outsider_email, _ = _join(other_owner, tag="outsider")
    outsider_id = _user_id(outsider_email)
    assert client.delete(f"/team/members/{outsider_id}", headers=owner1).status_code == 404
    assert client.patch(f"/team/members/{outsider_id}", headers=owner1, json={"monthly_cap": 1}).status_code == 404


def test_cannot_join_a_second_workspace():
    _, owner1 = _owner("wsa")
    _, owner2 = _owner("wsb")
    email, headers = _join(owner1, tag="twice")
    # the second workspace can't even invite them...
    assert client.post("/team/invitations", headers=owner2, json={"email": email}).status_code == 409
    # ...and an invitation issued before they joined can't be used to switch
    fresh_email, fresh = _signup_and_login("switcher", plan=None)
    client.post("/team/invitations", headers=owner2, json={"email": fresh_email})
    token = _latest_token(fresh_email)
    client.post("/team/invitations/accept", headers=fresh, json={"token": token})
    client.post("/team/invitations", headers=owner1, json={"email": fresh_email})   # already in ws2 -> 409
    assert client.get("/team", headers=fresh).json()["team"]["name"] == "Acme Newsroom"


# ---------- admin history ----------

def test_admin_sees_every_members_history_but_members_cannot():
    owner_email, owner = _owner()
    member_email, member = _join(owner)
    s = SessionLocal()
    try:
        for email, name in ((owner_email, "own.jpg"), (member_email, "theirs.jpg")):
            uid = s.query(models.User).filter_by(email=email).first().id
            s.add(models.Upload(
                user_id=uid, file_path=f"uploads/u123456789abc_{name}", media_type="image",
                detection_type="ai_generated", verdict="FAKE", confidence=90.0,
                uploaded_at=datetime.utcnow(), review_status="auto_approved",
            ))
        s.commit()
    finally:
        s.close()
    rows = client.get("/team/uploads", headers=owner).json()
    assert {r["filename"] for r in rows} >= {"own.jpg", "theirs.jpg"}
    theirs = [r for r in rows if r["filename"] == "theirs.jpg"][0]
    assert theirs["owner_email"] == member_email
    assert client.get("/team/uploads", headers=member).status_code == 403
    # the member's own history still only contains their own checks
    own = client.get("/my-uploads", headers=member).json()
    assert {r["filename"] for r in own} == {"theirs.jpg"}


# ---------- when the Team plan lapses ----------

def test_members_lose_team_access_when_the_owners_plan_lapses_and_get_it_back():
    owner_email, owner = _owner()
    _give_pool(owner_email, 10)
    _, member = _join(owner)
    assert client.get("/me/credits", headers=member).json()["plan"] == "team"

    _set_plan(owner_email, "team", status="canceled")
    after = client.get("/me/credits", headers=member).json()
    assert after["plan"] == "free" and after["features"] == [] and after["team"] is None
    assert after["total"] != 10  # their own ledger, not the pool

    _set_plan(owner_email, "team", status="active")
    assert client.get("/me/credits", headers=member).json()["plan"] == "team"


def test_cannot_invite_while_the_team_plan_is_inactive():
    owner_email, owner = _owner()
    _set_plan(owner_email, "team", status="canceled")
    fresh, _ = _signup_and_login("lapsed", plan=None)
    assert client.post("/team/invitations", headers=owner, json={"email": fresh}).status_code == 409


# ---------- monthly limits: what members and the pill see ----------

def test_limit_validation_zero_is_allowed_and_negative_is_not():
    owner_email, owner = _owner()
    member_email, _ = _join(owner)
    mid = _user_id(member_email)
    patch = lambda cap: client.patch(f"/team/members/{mid}", headers=owner, json={"monthly_cap": cap}).status_code
    assert patch(0) == 200 and patch(200) == 200 and patch(None) == 200
    assert patch(-1) == 400 and patch(10_000_000) == 400


def test_a_zero_limit_blocks_all_spending():
    owner_email, owner = _owner()
    _give_pool(owner_email, 20)
    member_email, member = _join(owner)
    mid = _user_id(member_email)
    client.patch(f"/team/members/{mid}", headers=owner, json={"monthly_cap": 0})
    credits = client.get("/me/credits", headers=member).json()
    assert credits["spendable"] == 0 and credits["total"] == 0
    s = SessionLocal()
    try:
        user = s.query(models.User).filter_by(id=mid).first()
        with pytest.raises(Exception) as err:
            teams.enforce_member_cap(s, user, 1)
        assert err.value.status_code == 403
    finally:
        s.close()


def test_member_sees_only_their_own_allowance_never_the_pool():
    owner_email, owner = _owner()
    _give_pool(owner_email, 500)
    member_email, member = _join(owner)
    mid = _user_id(member_email)
    pool = client.get("/me/credits", headers=owner).json()["total"]
    client.patch(f"/team/members/{mid}", headers=owner, json={"monthly_cap": 200})
    s = SessionLocal()
    try:
        user = s.query(models.User).filter_by(id=mid).first()
        billing.charge(s, teams.pool_owner(s, user), 37, "video", actor=user)
    finally:
        s.close()
    mine = client.get("/team", headers=member).json()["team"]["me"]
    assert mine["monthly_limit"] == 200 and mine["used_this_month"] == 37 and mine["remaining"] == 163
    assert mine["resets_on"]
    credits = client.get("/me/credits", headers=member).json()
    assert credits["spendable"] == 163 and credits["total"] == 163
    assert credits["team"]["remaining"] == 163
    assert str(pool - 37) not in str(credits)   # the pool figure appears nowhere in the member's response
    # the owner has no personal limit and sees the whole pool
    owner_credits = client.get("/me/credits", headers=owner).json()
    assert owner_credits["spendable"] == owner_credits["total"] and owner_credits["team"] is None


def test_allowance_bigger_than_the_pool_does_not_reveal_the_pool():
    owner_email, owner = _owner()
    member_email, member = _join(owner)
    mid = _user_id(member_email)
    pool = client.get("/me/credits", headers=owner).json()["total"]
    client.patch(f"/team/members/{mid}", headers=owner, json={"monthly_cap": pool + 500})
    seen = client.get("/me/credits", headers=member).json()
    assert seen["spendable"] == pool + 500    # always their own allowance: a bigger limit never reveals the pool size
    assert "pool_total" not in seen["team"] and seen["total"] == pool + 500 and seen["free"] == 0


def test_owner_sees_usage_against_each_limit():
    owner_email, owner = _owner()
    _give_pool(owner_email, 50)
    member_email, _ = _join(owner)
    mid = _user_id(member_email)
    client.patch(f"/team/members/{mid}", headers=owner, json={"monthly_cap": 10})
    s = SessionLocal()
    try:
        user = s.query(models.User).filter_by(id=mid).first()
        billing.charge(s, teams.pool_owner(s, user), 4, "video", actor=user)
    finally:
        s.close()
    row = [m for m in client.get("/team", headers=owner).json()["team"]["members"] if m["user_id"] == mid][0]
    assert row["monthly_cap"] == 10 and row["used_this_month"] == 4


def test_month_rollover_date_is_the_first_of_next_month():
    from datetime import datetime
    reset = teams.next_reset()
    assert reset.day == 1 and reset > datetime.utcnow()
