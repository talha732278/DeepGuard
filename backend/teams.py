"""
Team workspaces.

A Team subscription belongs to one person (the owner), who creates a
workspace and invites up to plans.PLANS["team"]["seats"] people in total
(owner included). Everyone in the workspace:
  * spends from ONE pool: the owner's credit ledger (billing.charges
    resolves the payer through pool_owner()), with each charge recording
    who actually spent it so admins can see usage per member;
  * gets the Team plan's features, for as long as the owner's Team
    subscription is active -- when it lapses, members fall back to their
    own free account and the workspace waits for the owner to resubscribe.

The owner is the only admin: they invite people (always as members), remove
them, set an optional monthly credit limit per member, and see everyone's
history. Members can't be promoted. The owner can't be removed.
"""
import hashlib
import secrets
from datetime import datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import func

import models
import plans

INVITE_TTL_DAYS = 7


def _hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def _seats():
    return plans.PLANS["team"]["seats"]


def membership_of(db, user):
    return db.query(models.Membership).filter(models.Membership.user_id == user.id).first()


def _org(db, org_id):
    return db.query(models.Organization).filter(models.Organization.id == org_id).first()


def _owner_has_team_plan(db, org):
    sub = db.query(models.Subscription).filter(models.Subscription.user_id == org.owner_id).first()
    return bool(sub and sub.plan == "team" and sub.status in plans.ENTITLED_STATUSES)


def pool_owner(db, user):
    """The owner whose ledger pays for `user`'s checks, or None when the
    user pays for themselves (not in a workspace, they ARE the owner, or the
    workspace's Team plan isn't active)."""
    membership = membership_of(db, user)
    if not membership:
        return None
    org = _org(db, membership.org_id)
    if not org or org.owner_id == user.id or not _owner_has_team_plan(db, org):
        return None
    return db.query(models.User).filter(models.User.id == org.owner_id).first()


def has_active_team(db, user):
    """True if `user` belongs to a workspace whose Team plan is active."""
    membership = membership_of(db, user)
    if not membership:
        return False
    org = _org(db, membership.org_id)
    return bool(org and _owner_has_team_plan(db, org))


def _month_start():
    now = datetime.utcnow()
    return datetime(now.year, now.month, 1)


def next_reset():
    """First moment of next month (UTC): when monthly limits start over."""
    start = _month_start()
    return datetime(start.year + (start.month == 12), start.month % 12 + 1, 1)


def allowance(db, user):
    """A member's personal monthly limit, what they've used, and what's left
    of it (None = no limit)."""
    membership = membership_of(db, user)
    cap = membership.monthly_cap if membership else None
    used = used_this_month(db, user.id)
    return {
        "monthly_limit": cap, "used_this_month": used,
        "remaining": None if cap is None else max(0, cap - used),
        "resets_on": next_reset(),
    }


def used_this_month(db, user_id):
    """Net credits `user_id` has spent from the shared pool this calendar
    month (refunds net out)."""
    total = db.query(func.sum(models.CreditTransaction.amount)).filter(
        models.CreditTransaction.actor_user_id == user_id,
        models.CreditTransaction.created_at >= _month_start(),
        models.CreditTransaction.amount < 0,
    ).scalar() or 0
    refunded = db.query(func.sum(models.CreditTransaction.amount)).filter(
        models.CreditTransaction.actor_user_id == user_id,
        models.CreditTransaction.created_at >= _month_start(),
        models.CreditTransaction.amount > 0,
        models.CreditTransaction.reason.like("refund:%"),
    ).scalar() or 0
    return int(-(total + refunded))


def enforce_member_cap(db, user, cost):
    """Refuse a charge that would push a member past the monthly cap their
    admin set. Called before the pool is touched."""
    membership = membership_of(db, user)
    if not membership or membership.monthly_cap is None:
        return
    if used_this_month(db, user.id) + cost > membership.monthly_cap:
        raise HTTPException(
            status_code=403,
            detail=f"You've reached the monthly limit of {membership.monthly_cap} credits "
                   "your team admin set for you. Ask an admin to raise it.",
        )


# ---------- workspace lifecycle ----------

def create_team(db, user, name):
    name = (name or "").strip()
    if not 1 <= len(name) <= 60:
        raise HTTPException(status_code=400, detail="Give your workspace a name (up to 60 characters).")
    if membership_of(db, user):
        raise HTTPException(status_code=409, detail="You're already part of a workspace.")
    sub = db.query(models.Subscription).filter(models.Subscription.user_id == user.id).first()
    if not sub or sub.plan != "team" or sub.status not in plans.ENTITLED_STATUSES:
        raise HTTPException(status_code=403, detail="Creating a workspace needs an active Team plan.")
    org = models.Organization(name=name, owner_id=user.id)
    db.add(org)
    db.flush()
    db.add(models.Membership(org_id=org.id, user_id=user.id, role="admin"))
    db.commit()
    return org


def _require_admin(db, user):
    membership = membership_of(db, user)
    if not membership:
        raise HTTPException(status_code=404, detail="You're not part of a workspace.")
    if membership.role != "admin":
        raise HTTPException(status_code=403, detail="Only workspace admins can do that.")
    return membership, _org(db, membership.org_id)


def _pending_invites(db, org):
    return db.query(models.Invitation).filter(
        models.Invitation.org_id == org.id,
        models.Invitation.accepted_at.is_(None),
        models.Invitation.revoked.is_(False),
        models.Invitation.expires_at > datetime.utcnow(),
    ).all()


def _member_count(db, org):
    return db.query(models.Membership).filter(models.Membership.org_id == org.id).count()


def create_invitation(db, user, email):
    """Returns (invitation, raw_token). The token is only ever returned
    here, to be emailed; the database keeps just its hash."""
    _, org = _require_admin(db, user)
    email = (email or "").strip().lower()
    if "@" not in email or len(email) > 254:
        raise HTTPException(status_code=400, detail="Enter a valid email address.")
    if not _owner_has_team_plan(db, org):
        raise HTTPException(status_code=409, detail="The workspace's Team plan isn't active.")
    existing_user = db.query(models.User).filter(func.lower(models.User.email) == email).first()
    if existing_user and membership_of(db, existing_user):
        raise HTTPException(status_code=409, detail="That person is already in a workspace.")
    if any(i.email == email for i in _pending_invites(db, org)):
        raise HTTPException(status_code=409, detail="That person already has a pending invitation.")
    if _member_count(db, org) + len(_pending_invites(db, org)) >= _seats():
        raise HTTPException(status_code=409, detail=f"All {_seats()} seats are in use.")
    token = secrets.token_urlsafe(32)
    invitation = models.Invitation(
        org_id=org.id, email=email, role="member", token_hash=_hash(token), invited_by=user.id,
        expires_at=datetime.utcnow() + timedelta(days=INVITE_TTL_DAYS),
    )
    db.add(invitation)
    db.commit()
    return invitation, token


def revoke_invitation(db, user, invitation_id):
    _, org = _require_admin(db, user)
    invitation = db.query(models.Invitation).filter(
        models.Invitation.id == invitation_id, models.Invitation.org_id == org.id,
    ).first()
    if not invitation:
        raise HTTPException(status_code=404, detail="Invitation not found.")
    invitation.revoked = True
    db.commit()


def invitation_preview(db, token):
    """What the accept page may show before login: just the workspace name
    and invited email, for a live invitation."""
    invitation = _live_invitation(db, token)
    return {"team": _org(db, invitation.org_id).name, "email": invitation.email}


def _live_invitation(db, token):
    invitation = db.query(models.Invitation).filter(models.Invitation.token_hash == _hash(token or "")).first()
    if (not invitation or invitation.revoked or invitation.accepted_at
            or invitation.expires_at <= datetime.utcnow()):
        raise HTTPException(status_code=410, detail="This invitation is invalid or has expired.")
    return invitation


def accept_invitation(db, user, token):
    invitation = _live_invitation(db, token)
    if (user.email or "").strip().lower() != invitation.email:
        raise HTTPException(status_code=403, detail="This invitation was sent to a different email address.")
    if membership_of(db, user):
        raise HTTPException(status_code=409, detail="You're already part of a workspace.")
    org = _org(db, invitation.org_id)
    if not org or not _owner_has_team_plan(db, org):
        raise HTTPException(status_code=409, detail="This workspace's Team plan isn't active.")
    if _member_count(db, org) >= _seats():
        raise HTTPException(status_code=409, detail="This workspace has no free seats.")
    db.add(models.Membership(org_id=org.id, user_id=user.id, role="member"))
    invitation.accepted_at = datetime.utcnow()
    db.commit()
    return org


def remove_member(db, user, target_user_id):
    _, org = _require_admin(db, user)
    target = db.query(models.Membership).filter(
        models.Membership.org_id == org.id, models.Membership.user_id == target_user_id,
    ).first()
    if not target:
        raise HTTPException(status_code=404, detail="That person isn't in your workspace.")
    if target.user_id == org.owner_id:
        raise HTTPException(status_code=400, detail="The workspace owner can't be removed.")
    db.delete(target)
    db.commit()


def leave(db, user):
    membership = membership_of(db, user)
    if not membership:
        raise HTTPException(status_code=404, detail="You're not part of a workspace.")
    org = _org(db, membership.org_id)
    if org and org.owner_id == user.id:
        raise HTTPException(status_code=400, detail="The owner can't leave their own workspace.")
    db.delete(membership)
    db.commit()


def set_member_limit(db, user, target_user_id, monthly_cap):
    """Set (or clear, with None) a member's monthly credit limit. 0 is valid
    and means "may not spend anything"."""
    _, org = _require_admin(db, user)
    target = db.query(models.Membership).filter(
        models.Membership.org_id == org.id, models.Membership.user_id == target_user_id,
    ).first()
    if not target:
        raise HTTPException(status_code=404, detail="That person isn't in your workspace.")
    if target.user_id == org.owner_id:
        raise HTTPException(status_code=400, detail="The owner has no limit.")
    if monthly_cap is not None and not 0 <= monthly_cap <= 1_000_000:
        raise HTTPException(status_code=400, detail="Enter a whole number of credits, 0 or more.")
    target.monthly_cap = monthly_cap
    db.commit()


# ---------- read models ----------

def summary(db, user):
    """Everything the Team page needs. Admins also get the pending
    invitations; plain members get the roster without usage details."""
    membership = membership_of(db, user)
    sub = db.query(models.Subscription).filter(models.Subscription.user_id == user.id).first()
    can_create = bool(
        not membership and sub and sub.plan == "team" and sub.status in plans.ENTITLED_STATUSES
    )
    if not membership:
        return {"team": None, "can_create": can_create}

    org = _org(db, membership.org_id)
    is_admin = membership.role == "admin"
    rows = (
        db.query(models.Membership, models.User)
        .join(models.User, models.User.id == models.Membership.user_id)
        .filter(models.Membership.org_id == org.id)
        .order_by(models.Membership.id).all()
    )
    members = []
    for m, u in rows:
        entry = {
            "user_id": u.id, "username": u.username, "email": u.email, "role": m.role,
            "is_owner": u.id == org.owner_id, "is_you": u.id == user.id,
        }
        if is_admin:
            entry["monthly_cap"] = m.monthly_cap
            entry["used_this_month"] = used_this_month(db, u.id)
        members.append(entry)
    invitations = []
    if is_admin:
        invitations = [
            {"id": i.id, "email": i.email, "role": i.role, "expires_at": i.expires_at}
            for i in _pending_invites(db, org)
        ]
    return {
        "can_create": False,
        "team": {
            "id": org.id, "name": org.name, "role": membership.role, "is_admin": is_admin,
            "is_owner": org.owner_id == user.id, "seats": _seats(),
            "plan_active": _owner_has_team_plan(db, org),
            "me": allowance(db, user),
            "members": members, "invitations": invitations,
        },
    }


def team_uploads(db, user, limit=100):
    """Every member's checks, newest first -- admins only."""
    _, org = _require_admin(db, user)
    rows = (
        db.query(models.Upload, models.User)
        .join(models.User, models.User.id == models.Upload.user_id)
        .join(models.Membership, models.Membership.user_id == models.Upload.user_id)
        .filter(models.Membership.org_id == org.id)
        .order_by(models.Upload.uploaded_at.desc()).limit(max(1, min(limit, 200))).all()
    )
    return rows
