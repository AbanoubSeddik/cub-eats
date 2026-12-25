"""iOS Live Activity backend (see CLAUDE.md "iOS Live Activity & widget").

Covers: token registration (auth, scoping to the student's own / group
order, validation, rotation, encryption at rest, caps, purge), the snapshot
endpoint, the content-state/aps payload against Apple's documented fields,
the ES256 provider token (verified with the public key, and with PyJWT as
an independent implementation when it is importable), header format,
sending after commit only, best-effort behaviour, dead-token cleanup,
end-of-activity cleanup and disabled-by-default.

APNs is never contacted: a fake ApnsTransport records requests.
"""

import base64
import json
from datetime import timedelta
from unittest import mock

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from django.core.cache import cache
from django.db import transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from apps.groups.models import GroupMember, GroupOrder
from apps.liveactivities import apns, content, crypto, services
from apps.liveactivities.models import LiveActivityToken
from apps.orders import services as order_services
from apps.orders.models import OrderActor, OrderStatus
from apps.orders.tests.helpers import LOCMEM_CACHES, auth, berlin, frozen_now, make_drop_point, make_restaurant, make_student
from apps.orders.tests.test_prep_time import IN_MEMORY_LAYERS, PICKUP, place

TOKEN_A = "a1" * 32  # 64 hex chars, the usual 32-byte token
TOKEN_B = "b2" * 40


def _p8_pem():
    key = ec.generate_private_key(ec.SECP256R1())
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    return key, pem.decode()


SIGNING_KEY, SIGNING_PEM = _p8_pem()
APNS_ON = dict(
    LIVE_ACTIVITY_PUSH_ENABLED=True, APNS_KEY_ID="ABC123DEFG", APNS_TEAM_ID="DEF123GHIJ",
    APNS_AUTH_KEY=SIGNING_PEM, APNS_AUTH_KEY_PATH="", APNS_BUNDLE_ID="com.cubeats.student", APNS_USE_SANDBOX=True,
)


class FakeTransport(apns.ApnsTransport):
    def __init__(self, responses=None):
        self.requests = []
        self.responses = list(responses or [])

    def post(self, *, host, device_token, headers, body):
        self.requests.append({"host": host, "device_token": device_token, "headers": headers, "body": json.loads(body)})
        if self.responses:
            response = self.responses.pop(0)
            if isinstance(response, Exception):
                raise response
            return response
        return apns.ApnsResponse(status=200)


def _b64url_decode(part):
    return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))


@override_settings(CACHES=LOCMEM_CACHES, CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class LiveActivityTestBase(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.restaurant = make_restaurant(name="Wok This Way", **PICKUP)
        self.drop_point = make_drop_point()
        self.student, self.token = make_student()
        self.order = place(self.restaurant, self.student, drop_point=self.drop_point)
        self.transport = FakeTransport()
        apns.set_transport_for_tests(self.transport)
        self.addCleanup(apns.set_transport_for_tests, None)
        apns._token_cache["fingerprint"] = None

    def register(self, order=None, token=TOKEN_A, student_token=None, method="post"):
        url = reverse("live-activity-token", args=[(order or self.order).id])
        call = getattr(self.client, method)
        return call(url, {"token": token}, format="json", **auth(student_token or self.token))

    def accept(self, prep=20):
        with self.captureOnCommitCallbacks(execute=True):
            order_services.transition_order_status(order_id=self.order.id, to_status=OrderStatus.CONFIRMED, actor=OrderActor.RESTAURANT, prep_minutes=prep)
        self.order.refresh_from_db()


class RegistrationTests(LiveActivityTestBase):
    def test_register_stores_encrypted_token_and_digest(self):
        response = self.register()
        self.assertEqual(response.status_code, 204, getattr(response, "data", None))
        row = LiveActivityToken.objects.get()
        self.assertEqual((row.order_id, row.student_id), (self.order.id, self.student.id))
        self.assertNotIn(TOKEN_A, row.token_ciphertext)
        self.assertNotEqual(row.token_digest, TOKEN_A)
        self.assertEqual(crypto.decrypt_token(row.token_ciphertext), TOKEN_A)
        self.assertEqual(row.token_digest, crypto.token_digest(TOKEN_A))

    def test_uppercase_token_normalized(self):
        self.assertEqual(self.register(token=TOKEN_A.upper()).status_code, 204)
        self.assertEqual(crypto.decrypt_token(LiveActivityToken.objects.get().token_ciphertext), TOKEN_A)

    def test_reregistering_same_token_is_idempotent(self):
        self.register()
        self.register()
        self.assertEqual(LiveActivityToken.objects.count(), 1)

    def test_new_token_replaces_previous_for_same_student_and_order(self):
        self.register(token=TOKEN_A)
        self.register(token=TOKEN_B)
        row = LiveActivityToken.objects.get()
        self.assertEqual(crypto.decrypt_token(row.token_ciphertext), TOKEN_B)

    def test_requires_student_token(self):
        url = reverse("live-activity-token", args=[self.order.id])
        self.assertEqual(self.client.post(url, {"token": TOKEN_A}, format="json").status_code, 401)
        self.assertEqual(self.client.post(url, {"token": TOKEN_A}, format="json", **auth("not-a-token")).status_code, 401)
        dash = {"HTTP_AUTHORIZATION": f"Bearer {self.restaurant.dashboard_token}"}
        self.assertEqual(self.client.post(url, {"token": TOKEN_A}, format="json", **dash).status_code, 401)
        self.assertFalse(LiveActivityToken.objects.exists())

    def test_other_students_order_is_404(self):
        _other, other_token = make_student(name="Sam")
        self.assertEqual(self.register(student_token=other_token).status_code, 404)
        self.assertEqual(self.register(student_token=other_token, method="delete").status_code, 404)
        self.assertFalse(LiveActivityToken.objects.exists())

    def test_unknown_order_is_404(self):
        url = reverse("live-activity-token", args=[999999])
        self.assertEqual(self.client.post(url, {"token": TOKEN_A}, format="json", **auth(self.token)).status_code, 404)

    def test_group_member_may_register_for_group_order(self):
        member, member_token = make_student(name="Sam")
        group = GroupOrder.objects.create(code="grp-live-1", host=self.student, restaurant=self.restaurant, drop_point=self.drop_point, order=self.order)
        GroupMember.objects.create(group=group, student=member, position=2)
        self.assertEqual(self.register(student_token=member_token, token=TOKEN_B).status_code, 204)
        self.assertEqual(self.register().status_code, 204)
        self.assertEqual(LiveActivityToken.objects.filter(order=self.order).count(), 2)

    def test_invalid_tokens_rejected(self):
        for bad in ["", "xyz", "a1" * 8, "abc", "zz" * 32, "a1" * 300, "a1 " * 20]:
            with self.subTest(bad=bad):
                self.assertEqual(self.register(token=bad).status_code, 400)
        response = self.client.post(reverse("live-activity-token", args=[self.order.id]), {}, format="json", **auth(self.token))
        self.assertEqual(response.status_code, 400)
        self.assertFalse(LiveActivityToken.objects.exists())

    def test_ended_order_rejected(self):
        order_services.transition_order_status(order_id=self.order.id, to_status=OrderStatus.CANCELLED, actor=OrderActor.STUDENT)
        self.assertEqual(self.register().status_code, 400)

    def test_delete_unregisters(self):
        self.register()
        self.assertEqual(self.register(method="delete").status_code, 204)
        self.assertFalse(LiveActivityToken.objects.exists())

    @override_settings(LIVE_ACTIVITY_MAX_TOKENS_PER_ORDER=2)
    def test_tokens_per_order_capped(self):
        group = GroupOrder.objects.create(code="grp-live-2", host=self.student, restaurant=self.restaurant, drop_point=self.drop_point, order=self.order)
        tokens = []
        for index in range(3):
            member, member_token = make_student(name=f"M{index}")
            GroupMember.objects.create(group=group, student=member, position=index + 2)
            tokens.append(member_token)
            self.assertEqual(self.register(student_token=member_token, token=f"{index:02x}" * 32).status_code, 204)
        self.assertEqual(LiveActivityToken.objects.filter(order=self.order).count(), 2)

    def test_stale_tokens_purged_on_registration(self):
        self.register()
        LiveActivityToken.objects.update(updated_at=self.order.placed_at - timedelta(hours=13))
        other_order = place(self.restaurant, self.student, drop_point=self.drop_point)
        self.register(order=other_order, token=TOKEN_B)
        self.assertEqual(list(LiveActivityToken.objects.values_list("order_id", flat=True)), [other_order.id])

    def test_throttled_per_student(self):
        with mock.patch("apps.liveactivities.throttling.LiveActivityTokenThrottle.THROTTLE_RATES", {"live_activity_token": "2/min"}):
            self.assertEqual(self.register().status_code, 204)
            self.assertEqual(self.register().status_code, 204)
            self.assertEqual(self.register().status_code, 429)


class SnapshotTests(LiveActivityTestBase):
    def url(self, order=None):
        return reverse("live-activity-snapshot", args=[(order or self.order).id])

    def test_snapshot_for_placed_order(self):
        response = self.client.get(self.url(), **auth(self.token))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.data["attributes"],
            {"orderId": self.order.id, "orderNumber": self.order.order_number, "restaurantName": "Wok This Way", "dropOff": "Krupp — Block A"},
        )
        state = response.data["content_state"]
        self.assertEqual(set(state), set(content.CONTENT_STATE_KEYS))
        self.assertEqual((state["status"], state["step"], state["readyAt"], state["etaAt"]), ("placed", 0, None, None))
        self.assertTrue(response.data["active"])
        self.assertEqual(response.data["restaurant_id"], self.restaurant.id)
        self.assertFalse(response.data["push_updates"])

    def test_snapshot_after_accept_has_unix_times_from_eta(self):
        now = berlin(2026, 12, 24, 19, 10)
        with frozen_now(now):
            self.accept(prep=30)
            response = self.client.get(self.url(), **auth(self.token))
        state = response.data["content_state"]
        # 19:10 + 30 prep = 19:40 ready; + 11 min travel (see test_prep_time) = 19:51.
        self.assertEqual(state["readyAt"], int(berlin(2026, 12, 24, 19, 40).timestamp()))
        self.assertEqual(state["etaAt"], int(berlin(2026, 12, 24, 19, 51).timestamp()))
        self.assertEqual(state["updatedAt"], int(now.timestamp()))
        self.assertEqual((state["status"], state["step"]), ("confirmed", 1))

    def test_snapshot_scoping(self):
        _other, other_token = make_student(name="Sam")
        self.assertEqual(self.client.get(self.url(), **auth(other_token)).status_code, 404)
        self.assertEqual(self.client.get(self.url()).status_code, 401)

    def test_terminal_snapshot_inactive_with_failed_step(self):
        order_services.transition_order_status(order_id=self.order.id, to_status=OrderStatus.REFUSED, actor=OrderActor.RESTAURANT, reason="Closed")
        response = self.client.get(self.url(), **auth(self.token))
        self.assertFalse(response.data["active"])
        self.assertEqual((response.data["content_state"]["status"], response.data["content_state"]["step"]), ("refused", -1))

    def test_custom_drop_off_label_shortened(self):
        order = place(self.restaurant, self.student, custom=(53.17, 8.65))
        order.custom_address = "A" * 100
        order.save(update_fields=["custom_address"])
        label = content.attributes(order)["dropOff"]
        self.assertEqual(len(label), content.MAX_DROP_OFF_LENGTH)
        self.assertTrue(label.endswith("…"))


class ProviderTokenTests(TestCase):
    def test_es256_jwt_header_claims_and_signature(self):
        token = apns.make_provider_token(key_id="ABC123DEFG", team_id="DEF123GHIJ", signing_key=SIGNING_KEY, issued_at=1437179036)
        header_b64, claims_b64, signature_b64 = token.split(".")
        self.assertEqual(json.loads(_b64url_decode(header_b64)), {"alg": "ES256", "kid": "ABC123DEFG"})
        self.assertEqual(json.loads(_b64url_decode(claims_b64)), {"iss": "DEF123GHIJ", "iat": 1437179036})
        self.assertNotIn("=", token)
        raw = _b64url_decode(signature_b64)
        self.assertEqual(len(raw), 64)  # JWS ES256: r || s, not DER
        der = encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big"))
        SIGNING_KEY.public_key().verify(der, f"{header_b64}.{claims_b64}".encode(), ec.ECDSA(hashes.SHA256()))

    def test_verifies_with_independent_jwt_library(self):
        try:
            import jwt
        except ImportError:  # pragma: no cover - PyJWT is only transitively installed
            self.skipTest("PyJWT not importable")
        token = apns.make_provider_token(key_id="K", team_id="T", signing_key=SIGNING_KEY, issued_at=1700000000)
        decoded = jwt.decode(token, SIGNING_KEY.public_key(), algorithms=["ES256"], options={"verify_iat": False})
        self.assertEqual(decoded, {"iss": "T", "iat": 1700000000})
        self.assertEqual(jwt.get_unverified_header(token)["kid"], "K")

    def test_cache_reuses_for_30_minutes_then_refreshes(self):
        clock = [1_000_000]
        cache_ = apns.ProviderTokenCache(key_id="K", team_id="T", signing_key=SIGNING_KEY, clock=lambda: clock[0])
        first = cache_.get()
        clock[0] += 29 * 60
        self.assertEqual(cache_.get(), first)
        clock[0] += 60
        second = cache_.get()
        self.assertNotEqual(second, first)
        self.assertEqual(json.loads(_b64url_decode(second.split(".")[1]))["iat"], clock[0])
        cache_.invalidate()
        self.assertNotEqual(cache_.get(), second)

    def test_rejects_non_p256_or_garbage_key(self):
        rsa_like = ec.generate_private_key(ec.SECP384R1()).private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption(),
        ).decode()
        for pem in ["", "not a key", rsa_like]:
            with self.subTest(pem=pem[:10]), self.assertRaises(apns.ApnsConfigError):
                apns.load_signing_key(pem)

    @override_settings(**{**APNS_ON, "APNS_AUTH_KEY": SIGNING_PEM.replace("\n", "\\n")})
    def test_escaped_newlines_in_env_value(self):
        self.assertIsNotNone(apns.load_signing_key(apns.read_auth_key_pem()))

    def test_headers(self):
        headers = apns.build_headers(provider_token="tok", topic=apns.topic_for("com.cubeats.student"), priority=10, expiration=123, apns_id="id-1")
        self.assertEqual(
            headers,
            {
                "authorization": "bearer tok",
                "apns-push-type": "liveactivity",
                "apns-topic": "com.cubeats.student.push-type.liveactivity",
                "apns-priority": "10",
                "apns-id": "id-1",
                "apns-expiration": "123",
            },
        )
        self.assertEqual(apns.host_for(True), "api.sandbox.push.apple.com")
        self.assertEqual(apns.host_for(False), "api.push.apple.com")


class PayloadTests(LiveActivityTestBase):
    def test_update_payload_matches_apple_aps_format(self):
        now = berlin(2026, 12, 24, 19, 10)
        with frozen_now(now):
            self.accept(prep=30)
            payload = apns.build_payload(self.order, now=now)
        aps = payload["aps"]
        self.assertEqual(set(payload), {"aps"})
        self.assertEqual(set(aps), {"timestamp", "event", "content-state", "stale-date"})
        self.assertEqual(aps["event"], "update")
        self.assertEqual(aps["timestamp"], int(now.timestamp()))
        self.assertIsInstance(aps["timestamp"], int)
        self.assertEqual(set(aps["content-state"]), set(content.CONTENT_STATE_KEYS))
        eta_at = int(berlin(2026, 12, 24, 19, 51).timestamp())
        self.assertEqual(aps["stale-date"], eta_at + 30 * 60)
        self.assertLess(len(apns.encode_payload(payload)), apns.MAX_PAYLOAD_BYTES)

    def test_end_payload_for_each_terminal_status(self):
        now = berlin(2026, 12, 24, 20, 0)
        cases = {OrderStatus.DELIVERED: 30, OrderStatus.REFUSED: 15, OrderStatus.CANCELLED: 15, OrderStatus.EXPIRED: 15}
        for status_value, minutes in cases.items():
            with self.subTest(status=status_value):
                self.order.status = status_value
                if status_value == OrderStatus.DELIVERED:
                    self.order.delivered_at = now
                aps = apns.build_payload(self.order, now=now)["aps"]
                self.assertEqual(aps["event"], "end")
                self.assertEqual(aps["dismissal-date"], int((now + timedelta(minutes=minutes)).timestamp()))
                self.assertNotIn("stale-date", aps)
                self.assertEqual(aps["content-state"]["status"], status_value)

    def test_alert_included_when_given(self):
        alert = {"title": "Out for delivery", "body": "x"}
        aps = apns.build_payload(self.order, now=berlin(2026, 12, 24, 19, 0), alert=alert)["aps"]
        self.assertEqual(aps["alert"], alert)

    def test_oversized_payload_refused(self):
        with self.assertRaises(ValueError):
            apns.encode_payload({"aps": {"alert": {"body": "x" * 5000}}})


class SendingTests(LiveActivityTestBase):
    def setUp(self):
        super().setUp()
        self.register()

    @override_settings(**APNS_ON)
    def test_status_change_sends_after_commit_only(self):
        with self.captureOnCommitCallbacks(execute=False) as callbacks:
            order_services.transition_order_status(order_id=self.order.id, to_status=OrderStatus.CONFIRMED, actor=OrderActor.RESTAURANT, prep_minutes=20)
        self.assertEqual(self.transport.requests, [])  # nothing before commit
        for callback in callbacks:
            callback()
        self.assertEqual(len(self.transport.requests), 1)
        request = self.transport.requests[0]
        self.assertEqual(request["host"], "api.sandbox.push.apple.com")
        self.assertEqual(request["device_token"], TOKEN_A)
        self.assertEqual(request["headers"]["apns-push-type"], "liveactivity")
        self.assertEqual(request["headers"]["apns-topic"], "com.cubeats.student.push-type.liveactivity")
        self.assertEqual(request["headers"]["apns-priority"], "10")
        self.assertTrue(request["headers"]["authorization"].startswith("bearer "))
        self.assertEqual(request["body"]["aps"]["event"], "update")
        self.assertEqual(request["body"]["aps"]["content-state"]["status"], "confirmed")
        self.assertIsNotNone(LiveActivityToken.objects.get().last_sent_at)

    @override_settings(**APNS_ON)
    def test_rolled_back_transition_sends_nothing(self):
        with self.captureOnCommitCallbacks(execute=True):
            try:
                with transaction.atomic():
                    order_services.transition_order_status(order_id=self.order.id, to_status=OrderStatus.CONFIRMED, actor=OrderActor.RESTAURANT, prep_minutes=20)
                    raise RuntimeError("boom")
            except RuntimeError:
                pass
        self.assertEqual(self.transport.requests, [])

    @override_settings(**APNS_ON)
    def test_out_for_delivery_has_alert_and_eta_change_is_low_priority(self):
        self.accept()
        self.transport.requests.clear()
        with self.captureOnCommitCallbacks(execute=True):
            order_services.adjust_ready_time(order_id=self.order.id, restaurant=self.restaurant, action="delay", delay_minutes=10, actor=OrderActor.RESTAURANT)
        eta_push = self.transport.requests[-1]
        self.assertEqual(eta_push["headers"]["apns-priority"], "5")
        self.assertNotIn("alert", eta_push["body"]["aps"])
        with self.captureOnCommitCallbacks(execute=True):
            order_services.transition_order_status(order_id=self.order.id, to_status=OrderStatus.OUT_FOR_DELIVERY, actor=OrderActor.RESTAURANT)
        dispatch = self.transport.requests[-1]
        self.assertEqual(dispatch["headers"]["apns-priority"], "10")
        self.assertEqual(dispatch["body"]["aps"]["alert"]["title"], "Out for delivery")
        self.assertIn("Krupp — Block A", dispatch["body"]["aps"]["alert"]["body"])

    @override_settings(**APNS_ON)
    def test_delivered_sends_end_and_deletes_tokens(self):
        self.accept()
        for target in (OrderStatus.OUT_FOR_DELIVERY, OrderStatus.DELIVERED):
            with self.captureOnCommitCallbacks(execute=True):
                order_services.transition_order_status(order_id=self.order.id, to_status=target, actor=OrderActor.RESTAURANT)
        final = self.transport.requests[-1]["body"]["aps"]
        self.assertEqual(final["event"], "end")
        self.assertEqual(final["content-state"]["step"], 3)
        self.assertIn("dismissal-date", final)
        self.assertFalse(LiveActivityToken.objects.exists())

    @override_settings(**APNS_ON)
    def test_refused_cancelled_expired_end_the_activity(self):
        for target, actor in ((OrderStatus.REFUSED, OrderActor.RESTAURANT), (OrderStatus.CANCELLED, OrderActor.STUDENT), (OrderStatus.EXPIRED, OrderActor.SYSTEM)):
            with self.subTest(target=target):
                order = place(self.restaurant, self.student, drop_point=self.drop_point)
                self.register(order=order, token=TOKEN_B)
                with self.captureOnCommitCallbacks(execute=True):
                    order_services.transition_order_status(order_id=order.id, to_status=target, actor=actor, reason="x" if target == OrderStatus.REFUSED else "")
                self.assertEqual(self.transport.requests[-1]["body"]["aps"]["event"], "end")
                self.assertFalse(LiveActivityToken.objects.filter(order=order).exists())

    @override_settings(**APNS_ON)
    def test_dead_token_deleted(self):
        self.transport.responses = [apns.ApnsResponse(status=410, reason="Unregistered")]
        self.accept()
        self.assertFalse(LiveActivityToken.objects.exists())

    @override_settings(**APNS_ON)
    def test_bad_device_token_deleted_other_errors_kept(self):
        self.transport.responses = [apns.ApnsResponse(status=500, reason="InternalServerError")]
        with self.assertLogs("apps.liveactivities.services", level="ERROR"):
            self.accept()
        self.assertTrue(LiveActivityToken.objects.exists())
        self.transport.responses = [apns.ApnsResponse(status=400, reason="BadDeviceToken")]
        with self.captureOnCommitCallbacks(execute=True):
            order_services.adjust_ready_time(order_id=self.order.id, restaurant=self.restaurant, action="delay", delay_minutes=5, actor=OrderActor.RESTAURANT)
        self.assertFalse(LiveActivityToken.objects.exists())

    @override_settings(**APNS_ON)
    def test_expired_provider_token_refreshed_and_retried_once(self):
        self.transport.responses = [apns.ApnsResponse(status=403, reason="ExpiredProviderToken"), apns.ApnsResponse(status=200)]
        self.accept()
        self.assertEqual(len(self.transport.requests), 2)
        self.assertNotEqual(self.transport.requests[0]["headers"]["authorization"], self.transport.requests[1]["headers"]["authorization"])

    @override_settings(**APNS_ON)
    def test_network_error_never_breaks_the_transition(self):
        self.transport.responses = [ConnectionError("unreachable")]
        with self.assertLogs("apps.liveactivities.services", level="ERROR"):
            self.accept()
        self.assertEqual(self.order.status, OrderStatus.CONFIRMED)
        self.assertTrue(LiveActivityToken.objects.exists())

    @override_settings(**APNS_ON)
    def test_unexpected_exception_swallowed(self):
        with mock.patch("apps.liveactivities.apns.build_payload", side_effect=RuntimeError("bug")):
            with self.assertLogs("apps.liveactivities.services", level="ERROR"):
                self.accept()
        self.assertEqual(self.order.status, OrderStatus.CONFIRMED)

    @override_settings(**APNS_ON)
    def test_undecryptable_token_dropped(self):
        LiveActivityToken.objects.update(token_ciphertext="garbage")
        self.accept()
        self.assertEqual(self.transport.requests, [])
        self.assertFalse(LiveActivityToken.objects.exists())

    @override_settings(**APNS_ON)
    def test_no_tokens_no_requests(self):
        LiveActivityToken.objects.all().delete()
        self.accept()
        self.assertEqual(self.transport.requests, [])

    @override_settings(**{**APNS_ON, "APNS_USE_SANDBOX": False})
    def test_production_host(self):
        self.accept()
        self.assertEqual(self.transport.requests[0]["host"], "api.push.apple.com")


class DisabledByDefaultTests(LiveActivityTestBase):
    def setUp(self):
        super().setUp()
        self.register()

    def test_default_settings_send_nothing_and_log(self):
        with self.assertLogs("apps.liveactivities.apns", level="INFO") as logs:
            self.accept()
        self.assertEqual(self.transport.requests, [])
        self.assertIn("LIVE_ACTIVITY_PUSH_ENABLED is off", "\n".join(logs.output))
        self.assertTrue(LiveActivityToken.objects.exists())  # kept for if it's enabled mid-order

    @override_settings(**{**APNS_ON, "APNS_AUTH_KEY": "", "APNS_AUTH_KEY_PATH": ""})
    def test_enabled_without_key_sends_nothing(self):
        with self.assertLogs("apps.liveactivities.apns", level="INFO") as logs:
            self.accept()
        self.assertEqual(self.transport.requests, [])
        self.assertIn("APNS_AUTH_KEY", "\n".join(logs.output))

    @override_settings(**{**APNS_ON, "APNS_AUTH_KEY": "garbage"})
    def test_invalid_key_logged_not_raised(self):
        with self.assertLogs("apps.liveactivities.apns", level="ERROR"):
            self.accept()
        self.assertEqual(self.transport.requests, [])

    def test_disabled_still_cleans_up_on_end(self):
        order_services.transition_order_status(order_id=self.order.id, to_status=OrderStatus.CONFIRMED, actor=OrderActor.RESTAURANT, prep_minutes=20)
        with self.captureOnCommitCallbacks(execute=True):
            order_services.transition_order_status(order_id=self.order.id, to_status=OrderStatus.OUT_FOR_DELIVERY, actor=OrderActor.RESTAURANT)
            order_services.transition_order_status(order_id=self.order.id, to_status=OrderStatus.DELIVERED, actor=OrderActor.RESTAURANT)
        self.assertFalse(LiveActivityToken.objects.exists())

    @override_settings(**APNS_ON)
    def test_no_http2_client_means_no_send(self):
        apns.set_transport_for_tests(None)
        with mock.patch.object(apns, "http2_client_available", return_value=(False, "the 'h2' package is not installed")):
            with self.assertLogs("apps.liveactivities.apns", level="WARNING") as logs:
                self.accept()
        self.assertIn("h2", "\n".join(logs.output))

    def test_this_environment_has_no_http2_stack(self):
        """Documents the finding in HANDOFF: nothing installed speaks HTTP/2
        (httpx2 is present via anthropic, but without h2). If this starts
        failing, someone installed httpx[http2] — wire Http2Transport up."""
        available, detail = apns.http2_client_available()
        self.assertFalse(available, detail)
