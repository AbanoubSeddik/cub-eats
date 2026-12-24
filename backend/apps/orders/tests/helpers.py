"""Shared fixtures for the backend test suite (the repo's first tests).

Plain helper functions rather than a factory library — the models are
small and explicit setup keeps each test's preconditions readable.
External services are never called: Stripe verification is patched at
the view's import site, Twilio isn't reachable from any tested path, and
WebSocket tests swap in the in-memory channel layer.
"""

import datetime
from contextlib import contextmanager
from unittest import mock
from zoneinfo import ZoneInfo

from apps.locations.models import College, DropPoint
from apps.restaurants.models import Bundle, BundleItem, DeliverySlot, MenuItem, Restaurant
from apps.students.models import Student, StudentSession

BERLIN = ZoneInfo("Europe/Berlin")


def berlin(year, month, day, hour, minute=0):
    return datetime.datetime(year, month, day, hour, minute, tzinfo=BERLIN)


@contextmanager
def frozen_now(moment):
    """Pins django.utils.timezone.now (what every slot/expiry computation
    in this codebase reads) without adding a freezegun dependency."""
    with mock.patch("django.utils.timezone.now", return_value=moment):
        yield


def make_restaurant(name="Test Kebab", **kwargs):
    return Restaurant.objects.create(name=name, **kwargs)


def make_menu_item(restaurant, name="Falafel Wrap", price="6.50", **kwargs):
    return MenuItem.objects.create(restaurant=restaurant, name=name, price=price, **kwargs)


def make_bundle(restaurant, items, name="Buddy Menu", price="12.00", **kwargs):
    bundle = Bundle.objects.create(restaurant=restaurant, name=name, price=price, **kwargs)
    for menu_item, quantity in items:
        BundleItem.objects.create(bundle=bundle, menu_item=menu_item, quantity=quantity)
    return bundle


def make_slot(restaurant, hour, minute=0, cutoff_minutes=30, **kwargs):
    return DeliverySlot.objects.create(
        restaurant=restaurant, time=datetime.time(hour, minute), cutoff_minutes=cutoff_minutes, **kwargs,
    )


def make_drop_point():
    college = College.objects.create(name="Krupp", mascot="Phoenix", primary_color="#E63946")
    return DropPoint.objects.create(college=college, block_label="A", lat="53.167241", lng="8.652965")


_phone_counter = iter(range(10_000_000))


def make_student(name="Alex", credits=0):
    student = Student.objects.create(
        phone_number=f"+4915{next(_phone_counter):08d}", name=name, free_service_fee_credits=credits,
    )
    session = StudentSession.objects.create(student=student)
    return student, str(session.token)


def auth(token):
    return {"HTTP_AUTHORIZATION": f"Bearer {token}"}


def stripe_ok():
    """Patch only the PaymentIntent verification (our PaymentAttempt record
    + Stripe's copy, apps.payments.checkout._verify); everything else
    (replay protection, amount bookkeeping, order creation) runs for real.
    Orders placed this way are payment_status=authorized; accepting one
    attempts a capture, which fails fast without network (placeholder key
    in tests) unless the test patches stripe_client."""
    return mock.patch("apps.payments.checkout._verify", return_value=None)


LOCMEM_CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "cubeats-tests"}}
