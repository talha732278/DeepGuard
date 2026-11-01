"""
Credit accounting for metered features.

Balance = sum of a user's ledger rows (models.CreditTransaction), split into
three buckets that are spent in a fixed order — free signup credits first,
then subscription ("plan") credits, then paid top-ups last, so credits that
cost the user real money are the last to be used up.

No payment provider is involved here; Stripe (later phases) only ever calls
grant(). Keeping accounting and payments separate means the paywall works
and is testable before any provider exists.
"""
import calendar
import functools
import uuid
from datetime import datetime

from fastapi import HTTPException
from sqlalchemy import func

import models
import plans
import teams

FREE_SIGNUP_CREDITS = 3
BUCKETS = ("free", "plan", "topup")  # also the spend order

# Credits per use. Weighted by what each check really costs us: image/audio
# are cheap local inference, video is the heaviest CPU job, and fact-check
# and Street View verify each pay for external API calls.
COSTS = {
    "image": 1,
    "audio": 1,
    "video": 3,
    "fact_check": 2,
    "geolocate": 1,
    "streetview_verify": 2,
}


def _lock_user(db, user):
    """Serialise concurrent charges for one user. SELECT ... FOR UPDATE on
    Postgres; a no-op on SQLite, where writes are already serialised."""
    return db.query(models.User).filter(models.User.id == user.id).with_for_update().first()


def _ensure_signup_grant(db, user):
    """Lazily grant the lifetime free credits the first time a user's
    ledger is touched — covers new signups and every pre-existing account
    through one code path, with no migration script."""
    has_rows = db.query(models.CreditTransaction.id).filter(
        models.CreditTransaction.user_id == user.id
    ).first()
    if not has_rows:
        db.add(models.CreditTransaction(
            user_id=user.id, bucket="free", amount=FREE_SIGNUP_CREDITS, reason="signup_free_grant",
        ))
        db.flush()


def _bucket_sums(db, user):
    rows = (
        db.query(models.CreditTransaction.bucket, func.sum(models.CreditTransaction.amount))
        .filter(models.CreditTransaction.user_id == user.id)
        .group_by(models.CreditTransaction.bucket)
        .all()
    )
    sums = {bucket: 0 for bucket in BUCKETS}
    for bucket, total in rows:
        if bucket in sums:
            sums[bucket] = int(total or 0)
    return sums


def _add_month(dt):
    year = dt.year + dt.month // 12
    month = dt.month % 12 + 1
    day = min(dt.day, calendar.monthrange(year, month)[1])
    return dt.replace(year=year, month=month, day=day)


def _insert_allotment(db, user, plan_id, reason):
    """Add one month of a plan's credits, but never past its rollover cap:
    unused credits carry over, up to twice the monthly allotment. Returns
    how many credits were actually added (possibly 0)."""
    plan = plans.PLANS[plan_id]
    room = plan["rollover_cap"] - _bucket_sums(db, user)["plan"]
    amount = min(plan["credits_per_month"], room)
    if amount <= 0:
        return 0
    db.add(models.CreditTransaction(
        user_id=user.id, bucket="plan", amount=amount, reason=reason,
    ))
    db.flush()
    return amount


def _apply_due_plan_grants(db, user):
    """Annual plans are paid once a year but credits arrive monthly. Rather
    than run a scheduler, any overdue monthly grants are applied lazily the
    next time the user's balance is touched."""
    sub = db.query(models.Subscription).filter(models.Subscription.user_id == user.id).first()
    if (not sub or sub.status != "active" or sub.interval != "year"
            or sub.plan not in plans.PLANS or not sub.next_credit_grant_at):
        return
    now = datetime.utcnow()
    for _ in range(12):  # an annual plan has at most 12 monthly grants
        due = sub.next_credit_grant_at
        if due is None or due > now:
            break
        if sub.current_period_end and due >= sub.current_period_end:
            sub.next_credit_grant_at = None  # the paid year is over
            break
        _insert_allotment(db, user, sub.plan, "plan_monthly_grant")
        sub.next_credit_grant_at = _add_month(due)
    db.flush()


def _ensure_initialized(db, user):
    _ensure_signup_grant(db, user)
    _apply_due_plan_grants(db, user)


def grant_plan_allotment(db, user, plan_id, reason):
    """Public: grant one monthly allotment (capped). Used when a
    subscription invoice is paid."""
    _lock_user(db, user)
    _ensure_initialized(db, user)
    amount = _insert_allotment(db, user, plan_id, reason)
    db.commit()
    return amount


def expire_plan_credits(db, user):
    """Called when a subscription ends: its remaining plan credits lapse.
    Free credits and paid top-ups are untouched."""
    _lock_user(db, user)
    _ensure_initialized(db, user)
    remaining = _bucket_sums(db, user)["plan"]
    if remaining > 0:
        db.add(models.CreditTransaction(
            user_id=user.id, bucket="plan", amount=-remaining, reason="plan_expired",
        ))
    db.commit()


def get_balances(db, user):
    _lock_user(db, user)
    _ensure_initialized(db, user)
    db.commit()
    sums = _bucket_sums(db, user)
    sums["total"] = sum(sums[b] for b in BUCKETS)
    return sums


def grant(db, user, bucket, amount, reason, group_id=None):
    if bucket not in BUCKETS:
        raise ValueError(f"Unknown credit bucket '{bucket}'.")
    if amount <= 0:
        raise ValueError("A grant must be a positive number of credits.")
    _lock_user(db, user)
    _ensure_initialized(db, user)
    row = models.CreditTransaction(
        user_id=user.id, bucket=bucket, amount=amount, reason=reason, group_id=group_id,
    )
    db.add(row)
    db.commit()
    return row


def charge(db, user, cost, reason, actor=None):
    """Spend `cost` credits from `user`'s balance atomically (free -> plan ->
    topup) and return a group id that refund() can use. `actor` is who
    triggered it when that differs from whose balance pays (team members
    spend from the owner's pool). Raises HTTP 402 and changes nothing if the
    balance can't cover the whole cost."""
    actor = actor or user
    if cost <= 0:
        raise ValueError("A charge must be a positive number of credits.")
    _lock_user(db, user)
    _ensure_initialized(db, user)
    sums = _bucket_sums(db, user)
    available = sum(sums[b] for b in BUCKETS)
    if available < cost:
        db.rollback()
        if actor.id != user.id:
            raise HTTPException(
                status_code=402,
                detail=f"Your team doesn't have enough credits: this needs {cost}, the team has {available}. "
                       "Ask a workspace admin to add credits.",
            )
        raise HTTPException(
            status_code=402,
            detail=f"Not enough credits: this needs {cost}, you have {available}. "
                   "Upgrade your plan or buy a top-up to continue.",
        )
    group_id = uuid.uuid4().hex
    remaining = cost
    for bucket in BUCKETS:
        take = min(remaining, sums[bucket])
        if take > 0:
            db.add(models.CreditTransaction(
                user_id=user.id, bucket=bucket, amount=-take, reason=reason, group_id=group_id,
                actor_user_id=actor.id,
            ))
            remaining -= take
    db.commit()
    return group_id


def refund(db, group_id):
    """Return a charge to the exact buckets it came from. Idempotent: a
    group that already has a refund row is left alone."""
    rows = db.query(models.CreditTransaction).filter(
        models.CreditTransaction.group_id == group_id
    ).all()
    spent = [r for r in rows if r.amount < 0]
    if not spent or any(r.amount > 0 for r in rows):
        return
    for row in spent:
        db.add(models.CreditTransaction(
            user_id=row.user_id, bucket=row.bucket, amount=-row.amount,
            reason=f"refund:{row.reason}", group_id=group_id, actor_user_id=row.actor_user_id,
        ))
    db.commit()


def charges(feature):
    """Decorator for endpoints: charge COSTS[feature] before the body runs
    and refund if the body raises for any reason (invalid file, model
    unavailable, an unexpected 500). Relies on the endpoint taking `db` and
    `current_user` parameters, which every metered endpoint already does —
    functools.wraps keeps the signature so FastAPI still resolves them."""
    cost = COSTS[feature]

    def decorator(func_):
        @functools.wraps(func_)
        def wrapper(*args, **kwargs):
            db, user = kwargs["db"], kwargs["current_user"]
            # A team member spends from the workspace owner's pool, within
            # any monthly limit their admin set.
            payer = teams.pool_owner(db, user)
            if payer is not None:
                teams.enforce_member_cap(db, user, cost)
            group_id = charge(db, payer or user, cost, feature, actor=user)
            try:
                return func_(*args, **kwargs)
            except BaseException:
                db.rollback()
                refund(db, group_id)
                raise
        return wrapper
    return decorator
