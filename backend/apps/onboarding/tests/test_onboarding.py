"""Restaurant self-service onboarding — see CLAUDE.md "Restaurant
self-service onboarding". Covers: admin-only invite creation, hash-only
storage, redemption happy path + every invalid state → one generic 400,
concurrent redemption creating exactly one restaurant, the new token
working (and never shown again), the "hidden until open with an available
item" rule on every student-facing path, the per-IP throttle and log
redaction."""

import hashlib
import io
import logging
import shutil
import tempfile
import threading
from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from PIL import Image
from rest_framework.test import APIClient

from apps.orders.serializers import OrderCreateSerializer
from apps.restaurants.models import Deal, DeliverySlot, MenuItem, Restaurant
from config.logging_filters import RedactTokensFilter

from ..models import InviteStatus, RestaurantInvite, RestaurantOnboarding
from ..services import InviteInvalid, create_invite, redeem_invite, revoke_invites
from ..throttling import InviteIPThrottle
from ..visibility import listed_restaurants

CHECK_URL = "/api/onboarding/invites/check/"
REDEEM_URL = "/api/onboarding/invites/redeem/"
ME_URL = "/api/onboarding/me/"
PROFILE_URL = "/api/onboarding/me/profile/"
COMPLETE_URL = "/api/onboarding/me/complete/"
GENERIC = {"detail": "This invite link is not valid any more. Ask CUB Eats for a new one.", "code": "invite_invalid"}

MEDIA = tempfile.mkdtemp(prefix="cubeats-onboarding-tests-")


def png_upload(name="photo.png"):
    buf = io.BytesIO()
    Image.new("RGB", (40, 30), (200, 20, 30)).save(buf, format="PNG")
    return SimpleUploadedFile(name, buf.getvalue(), content_type="image/png")


class Base(TestCase):
    def setUp(self):
        cache.clear()  # throttle buckets live in the real cache
        self.client = APIClient()

    def redeem(self, token, **fields):
        payload = {"invite": token, "name": "Doner Palace", **fields}
        return self.client.post(REDEEM_URL, payload, format="json")

    def dashboard(self, token):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        return client


@override_settings(MEDIA_ROOT=MEDIA)
class InviteAdminTests(TestCase):
    ADD_URL = "/admin/onboarding/restaurantinvite/add/"

    def setUp(self):
        User = get_user_model()
        self.superuser = User.objects.create_superuser("founder", "f@example.com", "pw-123456789")
        self.staff = User.objects.create_user("staff", "s@example.com", "pw-123456789", is_staff=True)
        self.plain = User.objects.create_user("plain", "p@example.com", "pw-123456789")

    def post_add(self, **extra):
        data = {"prefill_name": "Kebab Corner", "contact_name": "Ali", "contact_phone": "+49 151 1", "contact_email": "", "valid_days": 7, "note": ""}
        data.update(extra)
        return self.client.post(self.ADD_URL, data, follow=True)

    def test_anonymous_and_non_staff_are_sent_to_login(self):
        for user in (None, self.plain):
            if user:
                self.client.force_login(user)
            response = self.client.get(self.ADD_URL)
            self.assertEqual(response.status_code, 302)
            self.assertIn("/login/", response["Location"])
        self.assertEqual(self.client.post(self.ADD_URL, {"valid_days": 7}).status_code, 302)
        self.assertFalse(RestaurantInvite.objects.exists())

    def test_staff_without_permission_is_forbidden(self):
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(self.ADD_URL).status_code, 403)
        self.assertEqual(self.client.post(self.ADD_URL, {"valid_days": 7}).status_code, 403)
        self.assertFalse(RestaurantInvite.objects.exists())

    def test_staff_with_add_permission_can_create(self):
        self.staff.user_permissions.add(Permission.objects.get(codename="add_restaurantinvite"))
        self.client.force_login(self.staff)
        response = self.post_add()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(RestaurantInvite.objects.count(), 1)

    def test_superuser_creates_invite_and_sees_link_once(self):
        self.client.force_login(self.superuser)
        page = self.client.get(self.ADD_URL)
        self.assertContains(page, "Create restaurant invite")
        before = timezone.now()
        response = self.post_add(valid_days=3)
        invite = RestaurantInvite.objects.get()
        messages = [str(m) for m in response.context["messages"]]
        link_msgs = [m for m in messages if "/join#i=" in m]
        self.assertEqual(len(link_msgs), 1)
        raw = link_msgs[0].split("/join#i=")[1].split("<")[0]
        # Only the hash is stored.
        self.assertEqual(invite.token_hash, hashlib.sha256(raw.encode()).hexdigest())
        for field in RestaurantInvite._meta.concrete_fields:
            self.assertNotIn(raw, str(getattr(invite, field.attname)))
        self.assertEqual(invite.prefill_name, "Kebab Corner")
        self.assertEqual(invite.created_by, self.superuser)
        self.assertAlmostEqual((invite.expires_at - before).total_seconds(), 3 * 86400, delta=60)
        # Never shown again: the change page and the list don't contain it.
        self.assertNotContains(self.client.get(f"/admin/onboarding/restaurantinvite/{invite.pk}/change/"), raw)
        self.assertNotContains(self.client.get("/admin/onboarding/restaurantinvite/"), raw)

    def test_valid_days_is_bounded(self):
        self.client.force_login(self.superuser)
        response = self.client.post(self.ADD_URL, {"valid_days": 365})
        self.assertEqual(response.status_code, 200)  # form re-rendered with an error
        self.assertFalse(RestaurantInvite.objects.exists())

    def test_list_shows_status_filter_and_revoke_action(self):
        pending = create_invite(prefill_name="P")
        create_invite(prefill_name="E").__class__.objects.filter(prefill_name="E").update(expires_at=timezone.now() - timedelta(days=1))
        self.client.force_login(self.superuser)
        listing = self.client.get("/admin/onboarding/restaurantinvite/")
        self.assertContains(listing, "Pending")
        self.assertContains(listing, "Expired")
        filtered = self.client.get("/admin/onboarding/restaurantinvite/?status=expired")
        self.assertEqual([i.prefill_name for i in filtered.context["cl"].queryset], ["E"])
        self.client.post("/admin/onboarding/restaurantinvite/", {"action": "revoke_selected", "_selected_action": [pending.pk]})
        pending.refresh_from_db()
        self.assertEqual(pending.status, InviteStatus.REVOKED)

    def test_restaurant_admin_shows_source_and_progress(self):
        invite = create_invite()
        restaurant = redeem_invite(invite.token, name="Via Invite")
        Restaurant.objects.create(name="Founder Made")
        self.client.force_login(self.superuser)
        listing = self.client.get("/admin/restaurants/restaurant/")
        self.assertContains(listing, "Invite")
        change = self.client.get(f"/admin/restaurants/restaurant/{restaurant.pk}/change/")
        self.assertContains(change, "Self-service onboarding")
        self.assertContains(change, "Visible to students")
        progress = self.client.get("/admin/onboarding/restaurantonboarding/")
        self.assertContains(progress, "Via Invite")
        self.assertContains(progress, "Not started")  # Stripe


class InviteStorageTests(TestCase):
    def test_raw_token_only_on_the_fresh_instance(self):
        invite = create_invite(prefill_name="X")
        self.assertTrue(invite.token)
        self.assertEqual(invite.token_hash, hashlib.sha256(invite.token.encode()).hexdigest())
        self.assertIsNone(RestaurantInvite.objects.get(pk=invite.pk).token)

    def test_status(self):
        invite = create_invite()
        self.assertEqual(invite.status, InviteStatus.PENDING)
        RestaurantInvite.objects.filter(pk=invite.pk).update(expires_at=timezone.now())
        invite.refresh_from_db()
        self.assertEqual(invite.status, InviteStatus.EXPIRED)
        other = create_invite()
        revoke_invites(RestaurantInvite.objects.filter(pk=other.pk))
        other.refresh_from_db()
        self.assertEqual(other.status, InviteStatus.REVOKED)

    @override_settings(RESTAURANT_INVITE_DEFAULT_DAYS=2)
    def test_default_expiry_is_configurable(self):
        invite = create_invite()
        self.assertAlmostEqual((invite.expires_at - timezone.now()).total_seconds(), 2 * 86400, delta=60)


@override_settings(MEDIA_ROOT=MEDIA)
class RedeemTests(Base):
    def test_check_returns_prefill_only(self):
        invite = create_invite(prefill_name="Kebab Corner", contact_name="Ali", contact_phone="+49151")
        response = self.client.post(CHECK_URL, {"invite": invite.token}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.data), {"prefill_name", "expires_at"})
        self.assertEqual(response.data["prefill_name"], "Kebab Corner")

    def test_happy_path(self):
        invite = create_invite()
        response = self.redeem(invite.token, description="Turkish grill", is_active=False, alert_phone="+49 151 23456789")
        self.assertEqual(response.status_code, 201, response.data)
        token = response.data["token"]
        self.assertTrue(response.data["login_url"].endswith(f"/login#t={token}"))
        self.assertIn("/r/doner-palace?ref=wa", response.data["share_url"])

        restaurant = Restaurant.objects.get(name="Doner Palace")
        self.assertEqual(restaurant.description, "Turkish grill")
        self.assertFalse(restaurant.is_active)
        self.assertEqual(restaurant.alert_phone, "+4915123456789")
        self.assertEqual(restaurant.dashboard_token_hash, hashlib.sha256(token.encode()).hexdigest())
        onboarding = RestaurantOnboarding.objects.get(restaurant=restaurant)
        self.assertEqual(onboarding.invite, invite)
        invite.refresh_from_db()
        self.assertEqual(invite.status, InviteStatus.USED)

        # The new token logs the dashboard in…
        me = self.dashboard(token).get("/api/dashboard/me/")
        self.assertEqual(me.status_code, 200)
        self.assertEqual(me.data["name"], "Doner Palace")
        # …and is never handed out again.
        state = self.dashboard(token).get(ME_URL)
        self.assertEqual(state.status_code, 200)
        self.assertNotIn(token, str(state.content))
        self.assertTrue(state.data["created_via_invite"])
        self.assertFalse(state.data["progress"]["listed"])
        again = self.redeem(invite.token, name="Second Try")
        self.assertEqual((again.status_code, again.data), (400, GENERIC))
        self.assertNotIn(token, str(again.content))
        self.assertEqual(self.client.post(CHECK_URL, {"invite": invite.token}, format="json").status_code, 400)

    def test_is_active_defaults_to_open_even_multipart(self):
        invite = create_invite()
        response = self.client.post(REDEEM_URL, {"invite": invite.token, "name": "Multi Part", "image": png_upload()}, format="multipart")
        self.assertEqual(response.status_code, 201, response.data)
        restaurant = Restaurant.objects.get(name="Multi Part")
        self.assertTrue(restaurant.is_active)
        self.assertTrue(restaurant.image.name.endswith(".png"))
        self.assertNotIn("photo", restaurant.image.name)  # sanitized → random name

    def test_bad_photo_rejected_and_invite_unused(self):
        invite = create_invite()
        bogus = SimpleUploadedFile("x.png", b"<svg onload=alert(1)>", content_type="image/png")
        response = self.client.post(REDEEM_URL, {"invite": invite.token, "name": "Svg Place", "image": bogus}, format="multipart")
        self.assertEqual(response.status_code, 400)
        self.assertIn("image", response.data)
        self.assertFalse(Restaurant.objects.filter(name="Svg Place").exists())
        invite.refresh_from_db()
        self.assertTrue(invite.is_redeemable)

    def test_invalid_states_all_get_the_same_generic_error(self):
        expired = create_invite()
        RestaurantInvite.objects.filter(pk=expired.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
        revoked = create_invite()
        revoke_invites(RestaurantInvite.objects.filter(pk=revoked.pk))
        used = create_invite()
        redeem_invite(used.token, name="Already Here")
        cases = {
            "expired": expired.token,
            "revoked": revoked.token,
            "used": used.token,
            "garbage": "not-a-token",
            "unknown-uuid": "4b0c4a3e-58a5-4f27-9a8a-0e2d6f7b8c9d",
            "empty": "",
        }
        before = Restaurant.objects.count()
        for label, token in cases.items():
            for url, payload in ((REDEEM_URL, {"invite": token, "name": f"New {label}"}), (CHECK_URL, {"invite": token})):
                response = self.client.post(url, payload, format="json")
                self.assertEqual((response.status_code, response.data), (400, GENERIC), (label, url))
        missing = self.client.post(REDEEM_URL, {"name": "No Invite"}, format="json")
        self.assertEqual((missing.status_code, missing.data), (400, GENERIC))
        self.assertEqual(Restaurant.objects.count(), before)

    def test_field_errors_do_not_consume_the_invite(self):
        Restaurant.objects.create(name="Taken Name")
        invite = create_invite()
        for payload in ({"name": "taken name"}, {"name": ""}, {"alert_phone": "+447911123456"}):
            response = self.redeem(invite.token, **payload)
            self.assertEqual(response.status_code, 400)
            self.assertNotIn("code", response.data)
        invite.refresh_from_db()
        self.assertTrue(invite.is_redeemable)
        self.assertEqual(self.redeem(invite.token).status_code, 201)

    def test_profile_update_and_complete(self):
        restaurant = redeem_invite(create_invite().token, name="Old Name")
        Restaurant.objects.create(name="Other")
        client = self.dashboard(restaurant.dashboard_token)
        self.assertEqual(client.patch(PROFILE_URL, {"name": "other"}, format="json").status_code, 400)
        response = client.patch(PROFILE_URL, {"name": "New Name", "description": "Best falafel"}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        restaurant.refresh_from_db()
        self.assertEqual((restaurant.name, restaurant.description), ("New Name", "Best falafel"))
        self.assertEqual(client.post(COMPLETE_URL).status_code, 200)
        self.assertIsNotNone(RestaurantOnboarding.objects.get(restaurant=restaurant).wizard_completed_at)

    def test_dashboard_endpoints_need_a_restaurant_token(self):
        for method, url in (("get", ME_URL), ("patch", PROFILE_URL), ("post", COMPLETE_URL)):
            self.assertEqual(getattr(self.client, method)(url).status_code, 401, url)

    def test_founder_restaurant_reports_not_via_invite(self):
        restaurant = Restaurant.objects.create(name="Classic")
        state = self.dashboard(restaurant.dashboard_token).get(ME_URL)
        self.assertFalse(state.data["created_via_invite"])
        self.assertTrue(state.data["progress"]["listed"])
        self.assertIn("menu_import", state.data["features"])


class ThrottleTests(Base):
    def test_redemption_is_throttled_per_ip(self):
        with mock.patch.object(InviteIPThrottle, "rate", "3/hour", create=True):
            codes = [self.client.post(REDEEM_URL, {"invite": "nope", "name": f"N{i}"}, format="json").status_code for i in range(4)]
            self.assertEqual(codes, [400, 400, 400, 429])
            # Shared bucket with the check endpoint, and a valid invite doesn't bypass it.
            self.assertEqual(self.client.post(CHECK_URL, {"invite": create_invite().token}, format="json").status_code, 429)
            # Another IP has its own bucket.
            other = self.client.post(CHECK_URL, {"invite": "nope"}, format="json", REMOTE_ADDR="10.9.9.9")
            self.assertEqual(other.status_code, 400)

    def test_spoofed_forwarded_for_does_not_reset_the_bucket(self):
        with mock.patch.object(InviteIPThrottle, "rate", "2/hour", create=True):
            codes = [
                self.client.post(CHECK_URL, {"invite": "nope"}, format="json", HTTP_X_FORWARDED_FOR=f"1.2.3.{i}").status_code
                for i in range(3)
            ]
            self.assertEqual(codes, [400, 400, 429])


class VisibilityTests(Base):
    def setUp(self):
        super().setUp()
        self.legacy = Restaurant.objects.create(name="Legacy Closed", is_active=False)
        self.new = redeem_invite(create_invite().token, name="Fresh Place", is_active=True)
        Deal.objects.create(
            restaurant=self.new, title="Opening", discount_type="flat", discount_value="1.00",
            starts_at=timezone.now() - timedelta(hours=1), ends_at=timezone.now() + timedelta(hours=1),
        )
        DeliverySlot.objects.create(restaurant=self.new, time="23:59")

    def public_ids(self):
        return {r["id"] for r in self.client.get("/api/restaurants/").json()}

    def assert_hidden(self):
        self.assertNotIn(self.new.id, self.public_ids())
        for url in (f"/api/restaurants/{self.new.id}/menu/", f"/api/restaurants/by-slug/{self.new.slug}/",
                    f"/api/restaurants/{self.new.id}/active-deal/", f"/api/restaurants/{self.new.id}/slots/"):
            self.assertEqual(self.client.get(url).status_code, 404, url)
        serializer = OrderCreateSerializer()
        with self.assertRaises(Exception):
            serializer.validate_restaurant_id(self.new.id)

    def assert_visible(self):
        self.assertIn(self.new.id, self.public_ids())
        for url in (f"/api/restaurants/{self.new.id}/menu/", f"/api/restaurants/by-slug/{self.new.slug}/",
                    f"/api/restaurants/{self.new.id}/active-deal/", f"/api/restaurants/{self.new.id}/slots/"):
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_legacy_restaurants_are_unaffected(self):
        self.assertIn(self.legacy.id, self.public_ids())  # closed but listed, as before

    def test_open_without_items_is_hidden(self):
        self.assert_hidden()

    def test_unavailable_item_does_not_count(self):
        MenuItem.objects.create(restaurant=self.new, name="Soon", price="5.00", is_available=False)
        self.assert_hidden()

    def test_item_but_closed_is_hidden(self):
        Restaurant.objects.filter(pk=self.new.pk).update(is_active=False)
        MenuItem.objects.create(restaurant=self.new, name="Doner", price="6.50")
        self.assert_hidden()
        self.assertIsNone(RestaurantOnboarding.objects.get(restaurant=self.new).listed_at)

    def test_open_with_available_item_goes_live_and_stays_listed(self):
        MenuItem.objects.create(restaurant=self.new, name="Doner", price="6.50")
        self.assert_visible()
        self.assertEqual(OrderCreateSerializer().validate_restaurant_id(self.new.id), self.new.id)
        onboarding = RestaurantOnboarding.objects.get(restaurant=self.new)
        self.assertIsNotNone(onboarding.listed_at)
        # Latched: closing and emptying the menu afterwards just shows it closed.
        self.new.refresh_from_db()
        self.new.is_active = False
        self.new.save(update_fields=["is_active"])
        MenuItem.objects.filter(restaurant=self.new).update(is_available=False)
        self.assertIn(self.new.id, self.public_ids())

    def test_dashboard_open_toggle_triggers_listing(self):
        Restaurant.objects.filter(pk=self.new.pk).update(is_active=False)
        MenuItem.objects.create(restaurant=self.new, name="Doner", price="6.50")
        response = self.dashboard(self.new.dashboard_token).patch("/api/dashboard/status/", {"is_active": True}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertIsNotNone(RestaurantOnboarding.objects.get(restaurant=self.new).listed_at)
        self.assert_visible()

    def test_listed_queryset_helper(self):
        self.assertNotIn(self.new, listed_restaurants())
        self.assertIn(self.legacy, listed_restaurants())


class ConcurrentRedemptionTests(TransactionTestCase):
    """Two tabs submitting the same invite at the same moment: the row lock
    makes the second wait, then see it used — exactly one restaurant."""

    def test_two_simultaneous_redemptions_create_one_restaurant(self):
        invite = create_invite()
        barrier = threading.Barrier(2)
        results = []

        def attempt(name):
            try:
                barrier.wait()
                results.append(("ok", redeem_invite(invite.token, name=name).pk))
            except InviteInvalid:
                results.append(("invalid", None))
            finally:
                connection.close()

        threads = [threading.Thread(target=attempt, args=(f"Tab {i}",)) for i in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sorted(r[0] for r in results), ["invalid", "ok"])
        self.assertEqual(Restaurant.objects.filter(name__startswith="Tab ").count(), 1)
        self.assertEqual(RestaurantOnboarding.objects.filter(invite=invite).count(), 1)

    def test_slow_first_redeemer_holds_the_lock(self):
        """Deterministic variant: the first redemption is paused inside its
        transaction (after the lock) while a second one starts."""
        invite = create_invite()
        from .. import services

        first_inside = threading.Event()
        release_first = threading.Event()
        real_name_is_taken = services.name_is_taken
        results = {}

        def slow_name_check(name, exclude_pk=None):
            if name == "First":
                first_inside.set()
                release_first.wait(5)
            return real_name_is_taken(name, exclude_pk)

        def run(name):
            try:
                results[name] = redeem_invite(invite.token, name=name).pk
            except InviteInvalid:
                results[name] = "invalid"
            finally:
                connection.close()

        with mock.patch.object(services, "name_is_taken", slow_name_check):
            first = threading.Thread(target=run, args=("First",))
            first.start()
            self.assertTrue(first_inside.wait(5))
            second = threading.Thread(target=run, args=("Second",))
            second.start()
            second.join(0.5)
            self.assertTrue(second.is_alive(), "second redemption should be blocked on the invite row lock")
            release_first.set()
            first.join(5)
            second.join(5)
        self.assertIsInstance(results["First"], int)
        self.assertEqual(results["Second"], "invalid")
        self.assertEqual(Restaurant.objects.filter(name__in=["First", "Second"]).count(), 1)


class LogRedactionTests(TestCase):
    def test_invite_tokens_are_redacted(self):
        invite = create_invite()
        record = logging.LogRecord("x", logging.INFO, __file__, 1, "opened %s and %s", (
            f"http://localhost:5174/join#i={invite.token}", "pasted ?invite=abc-not-uuid-secret",
        ), None)
        RedactTokensFilter().filter(record)
        message = record.getMessage()
        self.assertNotIn(invite.token, message)
        self.assertNotIn("abc-not-uuid-secret", message)

    def test_redemption_logs_never_contain_the_token(self):
        invite = create_invite()
        with self.assertLogs(level="DEBUG") as captured:
            logging.getLogger("apps.onboarding").debug("probe")
            APIClient().post(REDEEM_URL, {"invite": invite.token, "name": "Quiet Place"}, format="json")
        self.assertFalse(any(invite.token in line for line in captured.output))


def tearDownModule():
    shutil.rmtree(MEDIA, ignore_errors=True)
