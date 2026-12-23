"""An in-memory stand-in for the parts of the Stripe SDK the platform uses.

Patches the SDK's *class methods* (stripe.PaymentIntent.create, …), so all
of our own code — stripe_client's parameters, error wrapping and
re-read-on-error logic, verification, services, views — runs for real,
and nothing ever reaches the network. `authorize(id)` plays the part of
Stripe.js confirming the Payment Element in the browser.
"""

import itertools
from contextlib import ExitStack
from types import SimpleNamespace
from unittest import mock

import stripe


class FakeIntent(SimpleNamespace):
    def get(self, key, default=None):
        return getattr(self, key, default)


class FakeStripe:
    def __init__(self):
        self.intents = {}
        self.accounts = {}
        self.refunds = []
        self.calls = []
        self.fail_capture = False
        self.fail_cancel = False
        self.fail_refund = False
        # An exception instance to raise from PaymentIntent.create /
        # .retrieve / Account.create (provider-error tests).
        self.fail_create = None
        self.fail_retrieve = None
        self.fail_account_create = None
        # (call name, idempotency_key) for every call that passed one.
        self.idempotency_keys = []
        self._ids = itertools.count(1)

    # --- PaymentIntent ---
    def _key(self, name, params):
        if params.get("idempotency_key"):
            self.idempotency_keys.append((name, params["idempotency_key"]))

    def pi_create(self, **params):
        self.calls.append(("pi.create", params))
        self._key("pi.create", params)
        if self.fail_create is not None:
            raise self.fail_create
        n = next(self._ids)
        intent = FakeIntent(
            # Same shape as real ids/secrets (Stripe.js validates the
            # "<id>_secret_<secret>" form before doing anything else).
            id=f"pi_3Fake{n:010d}",
            client_secret=f"pi_3Fake{n:010d}_secret_FakeSecret{n}",
            status="requires_payment_method",
            amount=params["amount"],
            currency=params["currency"],
            capture_method=params.get("capture_method", "automatic"),
            on_behalf_of=params.get("on_behalf_of"),
            transfer_data=params.get("transfer_data"),
            application_fee_amount=params.get("application_fee_amount"),
            metadata=params.get("metadata", {}),
        )
        self.intents[intent.id] = intent
        return intent

    def authorize(self, intent_id):
        self.intents[intent_id].status = "requires_capture"

    def _get(self, intent_id):
        if intent_id not in self.intents:
            raise stripe.error.InvalidRequestError(f"No such payment_intent: {intent_id}", param="id")
        return self.intents[intent_id]

    def pi_retrieve(self, intent_id, **params):
        if self.fail_retrieve is not None:
            raise self.fail_retrieve
        return self._get(intent_id)

    def pi_capture(self, intent_id, **params):
        self.calls.append(("pi.capture", intent_id))
        self._key("pi.capture", params)
        intent = self._get(intent_id)
        if self.fail_capture or intent.status != "requires_capture":
            raise stripe.error.InvalidRequestError("This PaymentIntent could not be captured", param=None)
        intent.status = "succeeded"
        return intent

    def pi_cancel(self, intent_id, **params):
        self.calls.append(("pi.cancel", intent_id))
        self._key("pi.cancel", params)
        intent = self._get(intent_id)
        if self.fail_cancel or intent.status in {"succeeded", "canceled"}:
            raise stripe.error.InvalidRequestError("Cannot cancel", param=None)
        intent.status = "canceled"
        return intent

    def refund_create(self, **params):
        self.calls.append(("refund.create", params))
        self._key("refund.create", params)
        if self.fail_refund:
            raise stripe.error.InvalidRequestError("Refund failed", param=None)
        refund = SimpleNamespace(id=f"re_fake_{next(self._ids)}", **{k: v for k, v in params.items() if k != "api_key"})
        self.refunds.append(refund)
        return refund

    # --- Connect ---
    def account_create(self, **params):
        self.calls.append(("account.create", params))
        if self.fail_account_create is not None:
            raise self.fail_account_create
        account = FakeIntent(id=f"acct_fake_{next(self._ids)}", charges_enabled=False, payouts_enabled=False, details_submitted=False)
        self.accounts[account.id] = account
        return account

    def account_retrieve(self, account_id, **params):
        return self.accounts[account_id]

    def account_link_create(self, **params):
        self.calls.append(("account_link.create", params))
        return SimpleNamespace(url=f"https://connect.stripe.test/setup/{params['account']}")

    def login_link_create(self, account_id, **params):
        self.calls.append(("login_link.create", account_id))
        return SimpleNamespace(url=f"https://connect.stripe.test/express/{account_id}")

    def patch(self):
        stack = ExitStack()
        for target, attr, fn in [
            (stripe.PaymentIntent, "create", self.pi_create),
            (stripe.PaymentIntent, "retrieve", self.pi_retrieve),
            (stripe.PaymentIntent, "capture", self.pi_capture),
            (stripe.PaymentIntent, "cancel", self.pi_cancel),
            (stripe.Refund, "create", self.refund_create),
            (stripe.Account, "create", self.account_create),
            (stripe.Account, "retrieve", self.account_retrieve),
            (stripe.Account, "create_login_link", self.login_link_create),
            (stripe.AccountLink, "create", self.account_link_create),
        ]:
            stack.enter_context(mock.patch.object(target, attr, side_effect=fn))
        return stack

    def count(self, name):
        return sum(1 for call in self.calls if call[0] == name)
