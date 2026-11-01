"""
The only module that talks to Stripe. Everything else (checkout, webhook
handling, the tests) goes through these few functions, so swapping Stripe
for a local gateway later means rewriting this one file.

Configured with STRIPE_SECRET_KEY and STRIPE_WEBHOOK_SECRET. With no secret
key set, is_configured() is False and the billing endpoints answer 503
instead of pretending payments work (same dev-mode pattern as the Brevo,
Anthropic and Google Maps keys).
"""
import os

import stripe


class PaymentError(Exception):
    """Stripe refused or failed a request we made. `.message` is safe to show."""
    def __init__(self, message):
        super().__init__(message)
        self.message = message


class WebhookSignatureError(Exception):
    """The webhook body wasn't signed by Stripe (or was tampered with)."""


def is_configured():
    return bool(os.getenv("STRIPE_SECRET_KEY"))


def _key():
    return os.getenv("STRIPE_SECRET_KEY")


def create_customer(email, user_id):
    customer = stripe.Customer.create(
        email=email, metadata={"user_id": str(user_id)}, api_key=_key(),
    )
    return customer["id"]


def create_checkout_session(*, customer_id, mode, line_items, metadata,
                            success_url, cancel_url, subscription_metadata=None):
    params = {
        "customer": customer_id,
        "mode": mode,
        "line_items": line_items,
        "metadata": metadata,
        "success_url": success_url,
        "cancel_url": cancel_url,
        # NOTE: `payment_method_types` is no longer accepted by Checkout
        # Session.create (Stripe removed it; confirmed via a real
        # InvalidRequestError on a live checkout attempt, not assumed).
        # Which methods Checkout offers (e.g. excluding Link) is now
        # configured in the Stripe Dashboard under Settings > Payment
        # methods, not in code.
        "api_key": _key(),
    }
    if mode == "subscription" and subscription_metadata:
        # Also stamped on the subscription itself, so later subscription.*
        # events can still be tied back to our plan and user.
        params["subscription_data"] = {"metadata": subscription_metadata}
    session = stripe.checkout.Session.create(**params)
    return {"id": session["id"], "url": session["url"]}


def construct_event(payload, signature):
    """Verify a webhook against STRIPE_WEBHOOK_SECRET and return the event as
    a plain dict. Raises WebhookSignatureError on anything unverifiable."""
    secret = os.getenv("STRIPE_WEBHOOK_SECRET")
    if not secret:
        raise WebhookSignatureError("STRIPE_WEBHOOK_SECRET is not configured")
    try:
        event = stripe.Webhook.construct_event(payload, signature, secret)
    except (ValueError, stripe.SignatureVerificationError) as e:
        raise WebhookSignatureError(str(e))
    return event.to_dict() if hasattr(event, "to_dict") else dict(event)


def retrieve_subscription(subscription_id):
    sub = stripe.Subscription.retrieve(subscription_id, api_key=_key())
    return sub.to_dict() if hasattr(sub, "to_dict") else dict(sub)


def _plain(obj):
    return obj.to_dict() if hasattr(obj, "to_dict") else dict(obj)


def _call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except stripe.StripeError as e:
        print(f"WARNING: Stripe request failed: {e}")
        raise PaymentError(getattr(e, "user_message", None) or "Stripe could not complete that request. Please try again.")


def modify_subscription(subscription_id, **params):
    return _plain(_call(stripe.Subscription.modify, subscription_id, api_key=_key(), **params))


def create_product(name, metadata=None):
    """An ACTIVE product. (The product Checkout creates from inline
    product_data is inactive, and Stripe refuses to move an existing
    subscription onto an inactive product.)"""
    return _call(stripe.Product.create, name=name, metadata=metadata or {}, api_key=_key())["id"]


def describe_payment_method(method):
    """A payment method as the billing page shows it. Cards give brand, last
    four and expiry; other types (Stripe Link, bank accounts, wallets) give a
    plain `label`, so the page never claims "no payment method" just because
    the customer chose something that isn't a card."""
    if not isinstance(method, dict):
        return None
    kind = method.get("type")
    card = method.get("card")
    if card:
        return {"type": "card", "brand": card.get("brand"), "last4": card.get("last4"),
                "exp_month": card.get("exp_month"), "exp_year": card.get("exp_year"),
                "label": f"{(card.get('brand') or 'Card').title()} ending in {card.get('last4')}"}
    if kind == "link":
        email = (method.get("link") or {}).get("email")
        return {"type": "link", "label": f"Stripe Link ({email})" if email else "Stripe Link"}
    if kind == "us_bank_account":
        bank = method.get("us_bank_account") or {}
        return {"type": kind, "label": f"{bank.get('bank_name') or 'Bank account'} ending in {bank.get('last4')}"}
    return {"type": kind, "label": (kind or "Payment method").replace("_", " ").title()}


def retrieve_default_card(subscription_id, customer_id):
    """The payment method that will be charged next: the subscription's own,
    else the customer's default. Returns None if there isn't one."""
    sub = _plain(stripe.Subscription.retrieve(
        subscription_id, expand=["default_payment_method"], api_key=_key()))
    method = sub.get("default_payment_method")
    if not isinstance(method, dict):
        customer = _plain(stripe.Customer.retrieve(
            customer_id, expand=["invoice_settings.default_payment_method"], api_key=_key()))
        method = (customer.get("invoice_settings") or {}).get("default_payment_method")
    return describe_payment_method(method)


def create_portal_session(customer_id, return_url):
    session = _call(stripe.billing_portal.Session.create,
                    customer=customer_id, return_url=return_url, api_key=_key())
    return session["url"]


def create_schedule(subscription_id):
    """Wrap a running subscription in a schedule so a later phase can change
    its plan at the end of the current period."""
    return _plain(_call(stripe.SubscriptionSchedule.create, from_subscription=subscription_id, api_key=_key()))


def update_schedule(schedule_id, **params):
    return _plain(_call(stripe.SubscriptionSchedule.modify, schedule_id, api_key=_key(), **params))


def release_schedule(schedule_id):
    """Detach the schedule; the subscription carries on unchanged."""
    return _plain(_call(stripe.SubscriptionSchedule.release, schedule_id, api_key=_key()))
