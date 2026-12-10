"""The few Stripe calls AssoCORE makes, behind one small interface (F11).

`get_stripe()` returns the real client when `STRIPE_SECRET_KEY` is set, and
otherwise `FakeStripe`, which answers locally: tests and development without a
Stripe account use it. Tests replace it with `set_stripe()`.

The SDK's async methods need httpx, which the backend doesn't ship: the real
client runs the synchronous SDK in a thread.

Only what each call needs leaves AssoCORE (GDPR art. 28): an amount, a line
label, and the payer's email when Checkout must prefill it or a subscriber's
Customer needs one. Never a member's other data.
"""

import asyncio
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from uuid import uuid4
from typing import Any, Protocol

import stripe

CURRENCY = "eur"


def row_key(name: str, row_id: int, created_at: datetime, *more) -> str:
    """An idempotency key for a row: the same for that row, so a retried call is
    made once, but different for a row with the same ID in another database on
    the same Stripe account (a reset, a second dev stack, a restored backup),
    where Stripe would refuse the reused key for 24 hours (#422)."""
    if created_at.tzinfo is None:  # as MariaDB gives it back: UTC
        created_at = created_at.replace(tzinfo=timezone.utc)
    return "-".join([name, str(row_id), str(int(created_at.timestamp())), *map(str, more)])


class StripeUnavailable(Exception):
    """Stripe refused the call or couldn't be reached."""


class InvalidSignature(Exception):
    """A webhook whose signature doesn't match `STRIPE_WEBHOOK_SECRET`."""


@dataclass(frozen=True)
class CheckoutSession:
    id: str
    url: str


@dataclass(frozen=True)
class RecurringPrice:
    product_id: str
    price_id: str


class StripeClient(Protocol):
    async def create_checkout_session(
        self,
        *,
        amount_cents: int,
        label: str,
        success_url: str,
        cancel_url: str,
        expires_at: datetime,
        customer_email: str | None,
        idempotency_key: str,
        customer_id: str | None = None,
        save_card: bool = False,
    ) -> CheckoutSession: ...

    async def create_subscription_checkout(
        self,
        *,
        customer_id: str,
        price_id: str,
        success_url: str,
        cancel_url: str,
        expires_at: datetime,
        idempotency_key: str,
    ) -> CheckoutSession: ...

    async def create_customer(self, *, email: str, idempotency_key: str) -> str: ...

    async def delete_customer(self, customer_id: str) -> None: ...

    async def create_recurring_price(
        self,
        *,
        product_id: str | None,
        name: str,
        amount_cents: int,
        interval: str,
        interval_count: int,
        idempotency_key: str,
    ) -> RecurringPrice: ...

    async def create_anchored_subscription(
        self,
        *,
        customer_id: str,
        price_id: str,
        anchor: datetime,
        payment_intent_id: str,
        idempotency_key: str,
    ) -> str: ...

    async def invoice_payment_intent(self, invoice_id: str) -> str | None: ...

    async def portal_url(self, *, customer_id: str, return_url: str) -> str: ...

    async def refund(
        self, *, payment_intent_id: str, amount_cents: int, idempotency_key: str
    ) -> str: ...

    async def expire_checkout_session(self, session_id: str) -> None: ...


class RealStripe:
    def __init__(self, api_key: str):
        self._client = stripe.StripeClient(api_key)

    async def _call(self, fn, *args, **kwargs):
        try:
            return await asyncio.to_thread(fn, *args, **kwargs)
        except stripe.StripeError as e:
            raise StripeUnavailable(type(e).__name__) from e

    async def create_checkout_session(
        self,
        *,
        amount_cents,
        label,
        success_url,
        cancel_url,
        expires_at,
        customer_email,
        idempotency_key,
        customer_id=None,
        save_card=False,
    ) -> CheckoutSession:
        params: dict[str, Any] = {
            "mode": "payment",
            "line_items": [
                {
                    "quantity": 1,
                    "price_data": {
                        "currency": CURRENCY,
                        "unit_amount": amount_cents,
                        "product_data": {"name": label},
                    },
                }
            ],
            "success_url": success_url,
            "cancel_url": cancel_url,
            "expires_at": int(expires_at.timestamp()),
        }
        if customer_id:
            params["customer"] = customer_id
        elif customer_email:
            params["customer_email"] = customer_email
        if save_card:
            # Kept on the Customer for the subscription created once this is paid.
            params["payment_intent_data"] = {"setup_future_usage": "off_session"}
        s = await self._call(
            self._client.v1.checkout.sessions.create,
            params,
            {"idempotency_key": idempotency_key},
        )
        return CheckoutSession(id=s.id, url=s.url)

    async def create_subscription_checkout(
        self,
        *,
        customer_id,
        price_id,
        success_url,
        cancel_url,
        expires_at,
        idempotency_key,
    ) -> CheckoutSession:
        s = await self._call(
            self._client.v1.checkout.sessions.create,
            {
                "mode": "subscription",
                "customer": customer_id,
                "line_items": [{"price": price_id, "quantity": 1}],
                "success_url": success_url,
                "cancel_url": cancel_url,
                "expires_at": int(expires_at.timestamp()),
            },
            {"idempotency_key": idempotency_key},
        )
        return CheckoutSession(id=s.id, url=s.url)

    async def create_customer(self, *, email, idempotency_key) -> str:
        c = await self._call(
            self._client.v1.customers.create,
            {"email": email},
            {"idempotency_key": idempotency_key},
        )
        return c.id

    async def delete_customer(self, customer_id: str) -> None:
        try:
            await asyncio.to_thread(self._client.v1.customers.delete, customer_id)
        except stripe.InvalidRequestError as e:
            if e.code != "resource_missing":
                raise StripeUnavailable(type(e).__name__) from e
        except stripe.StripeError as e:
            raise StripeUnavailable(type(e).__name__) from e

    async def create_recurring_price(
        self,
        *,
        product_id,
        name,
        amount_cents,
        interval,
        interval_count,
        idempotency_key,
    ) -> RecurringPrice:
        if product_id is None:
            product = await self._call(
                self._client.v1.products.create,
                {"name": name},
                {"idempotency_key": f"{idempotency_key}-product"},
            )
            product_id = product.id
        price = await self._call(
            self._client.v1.prices.create,
            {
                "product": product_id,
                "currency": CURRENCY,
                "unit_amount": amount_cents,
                "recurring": {"interval": interval, "interval_count": interval_count},
            },
            {"idempotency_key": f"{idempotency_key}-price"},
        )
        return RecurringPrice(product_id=product_id, price_id=price.id)

    async def create_anchored_subscription(
        self, *, customer_id, price_id, anchor, payment_intent_id, idempotency_key
    ) -> str:
        """Bill from `anchor` on, nothing before it: Checkout can't combine a full
        first charge with an anchor and no proration, so the first period is a
        one-off payment that saved the card this subscription then uses."""
        intent = await self._call(
            self._client.v1.payment_intents.retrieve, payment_intent_id
        )
        sub = await self._call(
            self._client.v1.subscriptions.create,
            {
                "customer": customer_id,
                "items": [{"price": price_id}],
                "billing_cycle_anchor": int(anchor.timestamp()),
                "proration_behavior": "none",
                "default_payment_method": intent.payment_method,
            },
            {"idempotency_key": idempotency_key},
        )
        return sub.id

    async def invoice_payment_intent(self, invoice_id: str) -> str | None:
        payments = await self._call(
            self._client.v1.invoice_payments.list, {"invoice": invoice_id}
        )
        for p in payments.data:
            if p.payment.type == "payment_intent" and p.payment.payment_intent:
                intent = p.payment.payment_intent
                return intent if isinstance(intent, str) else intent.id
        return None

    async def portal_url(self, *, customer_id, return_url) -> str:
        s = await self._call(
            self._client.v1.billing_portal.sessions.create,
            {"customer": customer_id, "return_url": return_url},
        )
        return s.url

    async def refund(self, *, payment_intent_id, amount_cents, idempotency_key) -> str:
        r = await self._call(
            self._client.v1.refunds.create,
            {"payment_intent": payment_intent_id, "amount": amount_cents},
            {"idempotency_key": idempotency_key},
        )
        return r.id

    async def expire_checkout_session(self, session_id: str) -> None:
        await self._call(self._client.v1.checkout.sessions.expire, session_id)


@dataclass
class FakeStripe:
    """Answers like Stripe, locally. Records the calls, for tests."""

    sessions: dict[str, dict] = field(default_factory=dict)
    refunds: list[dict] = field(default_factory=list)
    expired: list[str] = field(default_factory=list)
    customers: dict[str, str] = field(default_factory=dict)
    deleted_customers: list[str] = field(default_factory=list)
    prices: dict[str, dict] = field(default_factory=dict)
    subscriptions: dict[str, dict] = field(default_factory=dict)
    # invoice ID → its PaymentIntent, as `invoice_payment_intent()` answers.
    invoice_intents: dict[str, str] = field(default_factory=dict)
    fail: bool = False

    def _check(self):
        if self.fail:
            raise StripeUnavailable("FakeStripe told to fail")

    async def create_checkout_session(self, **kwargs) -> CheckoutSession:
        self._check()
        sid = f"cs_test_{uuid4().hex}"
        self.sessions[sid] = kwargs
        return CheckoutSession(id=sid, url=f"https://checkout.stripe.test/{sid}")

    async def refund(self, *, payment_intent_id, amount_cents, idempotency_key) -> str:
        self._check()
        self.refunds.append(
            {
                "payment_intent": payment_intent_id,
                "amount": amount_cents,
                "key": idempotency_key,
            }
        )
        return f"re_test_{uuid4().hex}"

    async def expire_checkout_session(self, session_id: str) -> None:
        self._check()
        self.expired.append(session_id)

    async def create_subscription_checkout(self, **kwargs) -> CheckoutSession:
        self._check()
        sid = f"cs_test_{uuid4().hex}"
        self.sessions[sid] = {"mode": "subscription", **kwargs}
        return CheckoutSession(id=sid, url=f"https://checkout.stripe.test/{sid}")

    async def create_customer(self, *, email, idempotency_key) -> str:
        self._check()
        cid = f"cus_test_{uuid4().hex}"
        self.customers[cid] = email
        return cid

    async def delete_customer(self, customer_id: str) -> None:
        self._check()
        self.customers.pop(customer_id, None)
        self.deleted_customers.append(customer_id)

    async def create_recurring_price(self, **kwargs) -> RecurringPrice:
        self._check()
        product = kwargs["product_id"] or f"prod_test_{uuid4().hex}"
        price = f"price_test_{uuid4().hex}"
        self.prices[price] = {**kwargs, "product_id": product}
        return RecurringPrice(product_id=product, price_id=price)

    async def create_anchored_subscription(self, **kwargs) -> str:
        self._check()
        sub = f"sub_test_{uuid4().hex}"
        self.subscriptions[sub] = kwargs
        return sub

    async def invoice_payment_intent(self, invoice_id: str) -> str | None:
        self._check()
        return self.invoice_intents.get(invoice_id)

    async def portal_url(self, *, customer_id, return_url) -> str:
        self._check()
        return f"https://billing.stripe.test/{customer_id}"


_client: StripeClient | None = None


def get_stripe() -> StripeClient:
    global _client
    if _client is None:
        key = os.getenv("STRIPE_SECRET_KEY")
        _client = RealStripe(key) if key else FakeStripe()
    return _client


def set_stripe(client: StripeClient | None) -> None:
    """Tests install a `FakeStripe`; None goes back to the environment's choice."""
    global _client
    _client = client


def is_live() -> bool:
    return isinstance(get_stripe(), RealStripe)


def verify_event(payload: bytes, signature: str | None) -> dict:
    """The webhook's event, once its signature checks out against
    `STRIPE_WEBHOOK_SECRET` (and its timestamp is under 5 minutes old)."""
    secret = os.getenv("STRIPE_WEBHOOK_SECRET")
    if not secret:
        raise InvalidSignature("STRIPE_WEBHOOK_SECRET is not set")
    try:
        event = stripe.Webhook.construct_event(payload, signature, secret)
    except (stripe.SignatureVerificationError, ValueError) as e:
        raise InvalidSignature(type(e).__name__) from e
    return event.to_dict()
