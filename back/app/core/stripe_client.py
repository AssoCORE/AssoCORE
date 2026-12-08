"""The few Stripe calls AssoCORE makes, behind one small interface (F11).

`get_stripe()` returns the real client when `STRIPE_SECRET_KEY` is set, and
otherwise `FakeStripe`, which answers locally: tests and development without a
Stripe account use it. Tests replace it with `set_stripe()`.

The SDK's async methods need httpx, which the backend doesn't ship: the real
client runs the synchronous SDK in a thread.

Only what each call needs leaves AssoCORE (GDPR art. 28): an amount, a line
label, and the payer's email when Checkout must prefill it. Never a member's
other data.
"""

import asyncio
import os
from dataclasses import dataclass, field
from datetime import datetime
from uuid import uuid4
from typing import Any, Protocol

import stripe

CURRENCY = "eur"


class StripeUnavailable(Exception):
    """Stripe refused the call or couldn't be reached."""


class InvalidSignature(Exception):
    """A webhook whose signature doesn't match `STRIPE_WEBHOOK_SECRET`."""


@dataclass(frozen=True)
class CheckoutSession:
    id: str
    url: str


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
    ) -> CheckoutSession: ...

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
        if customer_email:
            params["customer_email"] = customer_email
        s = await self._call(
            self._client.v1.checkout.sessions.create,
            params,
            {"idempotency_key": idempotency_key},
        )
        return CheckoutSession(id=s.id, url=s.url)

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
