"""Security hardening tests for student auth / SMS / push — see CLAUDE.md
"Security hardening: student auth/SMS/push". One test class per audit
finding (H2, L1, M9, H4, H1). Twilio and webpush are always mocked; the
throttle state lives in the real (Redis) cache, cleared per test.
"""

from datetime import timedelta
from unittest import mock

from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from io import StringIO
from rest_framework.test import APIClient
from twilio.base.exceptions import TwilioRestException

from .models import PushSubscription, Student, StudentSession, hash_session_token
from .phones import InvalidPhoneNumber, normalize_otp_phone
from .push import send_push_to_students
from .push_endpoints import is_allowed_push_endpoint

REQUEST_OTP = "/api/auth/request-otp/"
VERIFY_OTP = "/api/auth/verify-otp/"
LOGOUT = "/api/auth/logout/"
PROFILE = "/api/students/me/"
SUBSCRIBE = "/api/push/subscribe/"

CANONICAL = "+4915123456789"
# Five formatting variants of one German mobile number — the exact bypass
# the audit used against the old raw-string throttle key.
VARIANTS = ["+4915123456789", "+49 151 23456789", "0151 23456789", "0049 151 2345 6789", "+49 (151) 2345-6789"]


def de_mobile(n):
    return f"+49151{n:08d}"


class CacheClearingTestCase(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()


class PhoneNormalizationTests(TestCase):
    def test_variants_normalize_to_one_e164(self):
        self.assertEqual({normalize_otp_phone(v) for v in VARIANTS}, {CANONICAL})

    def test_rejects_garbage_foreign_premium_and_landline(self):
        for bad in (
            "not a phone",
            "",
            "+88239000001",  # international networks range, the audit's pumping target
            "+447911123456",  # UK mobile — valid, but not in the DE allowlist
            "+499001234567",  # German premium-rate (0900)
            "+4930123456",  # Berlin landline — can't receive SMS
            "+4915123456789" + "1" * 30,  # absurdly long
        ):
            with self.assertRaises(InvalidPhoneNumber, msg=bad):
                normalize_otp_phone(bad)

    @override_settings(OTP_ALLOWED_COUNTRY_CODES=["DE", "GB"])
    def test_allowlist_is_configurable(self):
        self.assertEqual(normalize_otp_phone("+44 7400 123456"), "+447400123456")

    @override_settings(OTP_ALLOWED_COUNTRY_CODES=[])
    def test_empty_allowlist_fails_closed(self):
        with self.assertRaises(InvalidPhoneNumber):
            normalize_otp_phone(CANONICAL)


@mock.patch("apps.students.views.otp_client.send_verification", return_value="pending")
class RequestOtpSmsPumpingTests(CacheClearingTestCase):
    """Audit H2."""

    def post(self, phone, ip="10.0.0.1", **extra):
        return self.client.post(REQUEST_OTP, {"phone_number": phone}, format="json", REMOTE_ADDR=ip, **extra)

    def test_format_variants_share_one_throttle_bucket(self, send):
        # Different IPs so only the per-phone limit (3/hour) is in play.
        statuses = [self.post(v, ip=f"10.0.1.{i}").status_code for i, v in enumerate(VARIANTS)]
        self.assertEqual(statuses, [200, 200, 200, 429, 429])
        # Twilio only ever sees the canonical form.
        self.assertEqual({call.args[0] for call in send.call_args_list}, {CANONICAL})

    def test_invalid_and_non_allowlisted_numbers_rejected_before_twilio(self, send):
        for bad in ("not a phone", "+88239000001", "+447911123456", "+499001234567"):
            response = self.post(bad, ip="10.0.2.1")
            self.assertEqual(response.status_code, 400, bad)
            self.assertIn("phone_number", response.data)
        send.assert_not_called()

    def test_eleventh_request_from_one_ip_is_throttled(self, send):
        statuses = [self.post(de_mobile(i)).status_code for i in range(11)]
        self.assertEqual(statuses, [200] * 10 + [429])
        self.assertEqual(send.call_count, 10)

    def test_spoofed_x_forwarded_for_does_not_reset_ip_bucket(self, send):
        statuses = [
            self.post(de_mobile(i), HTTP_X_FORWARDED_FOR=f"203.0.113.{i}").status_code for i in range(11)
        ]
        self.assertEqual(statuses[-1], 429)

    @override_settings(OTP_DAILY_GLOBAL_CAP=3)
    def test_global_daily_cap_fails_closed(self, send):
        with self.assertLogs("apps.students.throttling", level="ERROR"):
            statuses = [self.post(de_mobile(i), ip=f"10.0.3.{i}").status_code for i in range(5)]
        self.assertEqual(statuses, [200, 200, 200, 503, 503])
        self.assertEqual(send.call_count, 3)
        with self.assertLogs("apps.students.throttling", level="ERROR"):
            response = self.post(de_mobile(99), ip="10.0.3.99")
        self.assertIn("temporarily unavailable", response.data["detail"])

    @override_settings(OTP_DAILY_GLOBAL_CAP=3)
    def test_rejected_input_does_not_burn_global_budget(self, send):
        for i in range(5):
            self.post("+88239000001", ip=f"10.0.4.{i}")
        self.assertEqual(self.post(de_mobile(1), ip="10.0.4.50").status_code, 200)

    def test_global_cap_fails_closed_when_cache_down(self, send):
        with mock.patch("apps.students.throttling.cache.incr", side_effect=ConnectionError("redis down")):
            with self.assertLogs("apps.students.throttling", level="ERROR"):
                response = self.post(CANONICAL)
        self.assertEqual(response.status_code, 503)
        send.assert_not_called()


@mock.patch("apps.students.views.otp_client.check_verification", return_value=True)
class VerifyOtpNormalizationTests(CacheClearingTestCase):
    """Audit H2 (duplicate Students) — verify must normalize before get_or_create."""

    def test_format_variants_log_into_one_student(self, check):
        for i, variant in enumerate(VARIANTS):
            response = self.client.post(VERIFY_OTP, {"phone_number": variant, "code": "123456"}, format="json", REMOTE_ADDR=f"10.1.0.{i}")
            self.assertEqual(response.status_code, 201, response.data)
            self.assertEqual(response.data["phone_number"], CANONICAL)
        self.assertEqual(Student.objects.count(), 1)
        self.assertEqual(Student.objects.get().phone_number, CANONICAL)
        self.assertEqual(StudentSession.objects.count(), len(VARIANTS))

    def test_invalid_number_rejected_before_twilio(self, check):
        response = self.client.post(VERIFY_OTP, {"phone_number": "not a phone", "code": "1"}, format="json")
        self.assertEqual(response.status_code, 400)
        check.assert_not_called()


@mock.patch("apps.students.views.otp_client.check_verification", return_value=False)
class VerifyOtpThrottleTests(CacheClearingTestCase):
    """Audit L1."""

    def verify(self, phone, ip):
        return self.client.post(VERIFY_OTP, {"phone_number": phone, "code": "000000"}, format="json", REMOTE_ADDR=ip)

    def test_per_phone_limit(self, check):
        statuses = [self.verify(VARIANTS[i % len(VARIANTS)], ip=f"10.2.0.{i}").status_code for i in range(11)]
        self.assertEqual(statuses, [400] * 10 + [429])
        self.assertEqual(check.call_count, 10)

    def test_per_ip_limit(self, check):
        statuses = [self.verify(de_mobile(i), ip="10.2.1.1").status_code for i in range(11)]
        self.assertEqual(statuses, [400] * 10 + [429])


class OtpErrorLeakageTests(CacheClearingTestCase):
    """Audit M9 — Twilio's exception text never reaches the client."""

    TWILIO_DETAIL = "https://verify.twilio.com/v2/Services/VA0123456789abcdef0123456789abcdef/Verifications"

    def twilio_failing_service(self, status=500):
        exc = TwilioRestException(status=status, uri=self.TWILIO_DETAIL, msg=f"Unable to create record: {self.TWILIO_DETAIL}")
        service = mock.Mock()
        service.verifications.create.side_effect = exc
        service.verification_checks.create.side_effect = exc
        return service

    def assert_generic(self, response):
        self.assertEqual(response.status_code, 502)
        body = str(response.data)
        self.assertNotIn("twilio", body.lower())
        self.assertNotIn("VA0123", body)

    def test_request_otp_returns_generic_message(self):
        with mock.patch("apps.students.otp_client._verify_service", return_value=self.twilio_failing_service()):
            with self.assertLogs("apps.students.views", level="ERROR") as logs:
                response = self.client.post(REQUEST_OTP, {"phone_number": CANONICAL}, format="json")
        self.assert_generic(response)
        self.assertIn("VA0123", "\n".join(logs.output))  # still logged server-side

    def test_verify_otp_returns_generic_message(self):
        with mock.patch("apps.students.otp_client._verify_service", return_value=self.twilio_failing_service()):
            with self.assertLogs("apps.students.views", level="ERROR"):
                response = self.client.post(VERIFY_OTP, {"phone_number": CANONICAL, "code": "123456"}, format="json")
        self.assert_generic(response)

    def test_verify_otp_twilio_404_is_invalid_code(self):
        with mock.patch("apps.students.otp_client._verify_service", return_value=self.twilio_failing_service(status=404)):
            response = self.client.post(VERIFY_OTP, {"phone_number": CANONICAL, "code": "123456"}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["detail"], "Invalid or expired code")


class StudentSessionTests(CacheClearingTestCase):
    """Audit H4."""

    def setUp(self):
        super().setUp()
        self.student = Student.objects.create(phone_number=CANONICAL)
        self.session = StudentSession.objects.create(student=self.student)
        self.token = str(self.session.token)

    def get_profile(self, token=None):
        return self.client.get(PROFILE, HTTP_AUTHORIZATION=f"Bearer {token or self.token}")

    def test_only_hash_is_stored(self):
        row = StudentSession.objects.get(pk=self.session.pk)
        self.assertEqual(row.token_hash, hash_session_token(self.token))
        self.assertNotEqual(row.token_hash, self.token)
        self.assertFalse(hasattr(row, "token"))  # raw token isn't recoverable from the DB
        self.assertFalse(StudentSession.objects.filter(token_hash__icontains=self.token.replace("-", "")[:12]).exists())

    def test_verify_otp_token_authenticates(self):
        with mock.patch("apps.students.views.otp_client.check_verification", return_value=True):
            response = self.client.post(VERIFY_OTP, {"phone_number": CANONICAL, "code": "1"}, format="json")
        self.assertEqual(self.get_profile(response.data["token"]).status_code, 200)

    def test_uppercase_token_still_matches(self):
        self.assertEqual(self.get_profile(self.token.upper()).status_code, 200)

    def test_bad_token_is_401(self):
        self.assertEqual(self.get_profile("not-a-uuid").status_code, 401)
        self.assertEqual(self.get_profile("00000000-0000-0000-0000-000000000000").status_code, 401)

    def test_expired_session_is_401_and_deleted(self):
        StudentSession.objects.filter(pk=self.session.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.get_profile().status_code, 401)
        self.assertFalse(StudentSession.objects.filter(pk=self.session.pk).exists())

    def test_new_session_expires_after_ttl(self):
        with override_settings(STUDENT_SESSION_TTL_DAYS=30):
            session = StudentSession.objects.create(student=self.student)
        self.assertAlmostEqual(
            (session.expires_at - timezone.now()).total_seconds(), timedelta(days=30).total_seconds(), delta=60
        )

    def test_sliding_expiry_writes_at_most_once_per_interval(self):
        long_ago = timezone.now() - timedelta(hours=2)
        StudentSession.objects.filter(pk=self.session.pk).update(last_used_at=long_ago, expires_at=long_ago + timedelta(days=1))
        self.assertEqual(self.get_profile().status_code, 200)
        self.session.refresh_from_db()
        self.assertGreater(self.session.last_used_at, long_ago)
        self.assertGreater(self.session.expires_at, timezone.now() + timedelta(days=29))
        touched = self.session.last_used_at

        # A second request within the interval doesn't write again.
        self.assertEqual(self.get_profile().status_code, 200)
        self.session.refresh_from_db()
        self.assertEqual(self.session.last_used_at, touched)

    def test_logout_ends_this_session_only(self):
        other = StudentSession.objects.create(student=self.student)
        response = self.client.post(LOGOUT, HTTP_AUTHORIZATION=f"Bearer {self.token}")
        self.assertEqual(response.status_code, 204)
        self.assertEqual(self.get_profile().status_code, 401)
        self.assertEqual(self.client.post(LOGOUT, HTTP_AUTHORIZATION=f"Bearer {self.token}").status_code, 401)
        self.assertEqual(self.get_profile(str(other.token)).status_code, 200)

    def test_logout_requires_token(self):
        self.assertEqual(self.client.post(LOGOUT).status_code, 401)

    def test_get_active_used_by_group_websocket(self):
        # apps/groups/consumers.py authenticates the WS via get_active() —
        # same hash lookup + expiry rule as HTTP.
        self.assertEqual(StudentSession.get_active(self.token).pk, self.session.pk)
        self.assertIsNone(StudentSession.get_active("garbage"))
        StudentSession.objects.filter(pk=self.session.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertIsNone(StudentSession.get_active(self.token))


class PushEndpointAllowlistTests(TestCase):
    """Audit H1."""

    REAL_FCM = "https://fcm.googleapis.com/fcm/send/dQw4w9WgXcQ:APA91bHPRgkF3JUikC4ENAHEeMrd41Zxv3hVZjC9KtT8OvPVGJ"

    def test_accepts_real_push_services(self):
        for url in (
            self.REAL_FCM,
            "https://updates.push.services.mozilla.com/wpush/v2/gAAAAABk",
            "https://wns2-par02p.notify.windows.com/w/?token=BQYAAA",
            "https://web.push.apple.com/QGuQyavXutnMH_abc",
            "https://fcm.googleapis.com:443/fcm/send/abc",
        ):
            self.assertTrue(is_allowed_push_endpoint(url), url)

    def test_rejects_ssrf_targets(self):
        for url in (
            "http://127.0.0.1:9977/x",
            "https://127.0.0.1/x",
            "https://169.254.169.254/latest/meta-data/",
            "https://[::1]/x",
            "https://2130706433/x",
            "http://fcm.googleapis.com/fcm/send/abc",  # not https
            "https://fcm.googleapis.com.evil.com/fcm/send/abc",
            "https://evilfcm.googleapis.com/x",
            "https://fcm.googleapis.com@evil.com/x",
            "https://user:pass@fcm.googleapis.com/x",
            "https://fcm.googleapis.com:8443/x",
            "https://fcm.googleapis.com\\@evil.com/x",
            "https://push.apple.com.evil.com/x",
            "https://localhost/x",
            "ftp://fcm.googleapis.com/x",
            "https://fcm.googleapis.com./x",
            "",
        ):
            self.assertFalse(is_allowed_push_endpoint(url), url)


class PushSubscribeTests(CacheClearingTestCase):
    def setUp(self):
        super().setUp()
        self.student = Student.objects.create(phone_number=CANONICAL)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {StudentSession.objects.create(student=self.student).token}")

    def subscribe(self, endpoint):
        return self.client.post(SUBSCRIBE, {"endpoint": endpoint, "keys": {"p256dh": "pk", "auth": "ak"}}, format="json")

    def test_rejects_non_push_service_endpoints(self):
        for url in ("http://127.0.0.1:9977/x", "https://169.254.169.254/x", "https://fcm.googleapis.com.evil.com/x"):
            response = self.subscribe(url)
            self.assertEqual(response.status_code, 400, url)
            self.assertIn("endpoint", response.data)
        self.assertFalse(PushSubscription.objects.exists())

    def test_accepts_real_fcm(self):
        self.assertEqual(self.subscribe(PushEndpointAllowlistTests.REAL_FCM).status_code, 201)
        self.assertEqual(PushSubscription.objects.get().student, self.student)

    @override_settings(PUSH_MAX_SUBSCRIPTIONS_PER_STUDENT=5)
    def test_sixth_subscription_evicts_oldest(self):
        for i in range(6):
            self.assertEqual(self.subscribe(f"https://fcm.googleapis.com/fcm/send/device{i}").status_code, 201)
        endpoints = set(PushSubscription.objects.filter(student=self.student).values_list("endpoint", flat=True))
        self.assertEqual(len(endpoints), 5)
        self.assertNotIn("https://fcm.googleapis.com/fcm/send/device0", endpoints)
        self.assertIn("https://fcm.googleapis.com/fcm/send/device5", endpoints)

    @override_settings(PUSH_MAX_SUBSCRIPTIONS_PER_STUDENT=5)
    def test_resubscribing_existing_endpoint_does_not_evict(self):
        for i in range(5):
            self.subscribe(f"https://fcm.googleapis.com/fcm/send/device{i}")
        self.subscribe("https://fcm.googleapis.com/fcm/send/device0")
        self.assertEqual(PushSubscription.objects.filter(student=self.student).count(), 5)


@override_settings(VAPID_PRIVATE_KEY="test-key")
class PushSendDefenseInDepthTests(TestCase):
    def test_stored_non_conforming_rows_are_deleted_not_contacted(self):
        student = Student.objects.create(phone_number=CANONICAL)
        bad = PushSubscription.objects.create(student=student, endpoint="http://127.0.0.1:9977/x", p256dh="p", auth="a")
        good = PushSubscription.objects.create(student=student, endpoint="https://fcm.googleapis.com/fcm/send/ok", p256dh="p", auth="a")
        with mock.patch("apps.students.push.webpush") as webpush, self.assertLogs("apps.students.push", level="WARNING"):
            sent = send_push_to_students(Student.objects.all(), "t", "b")
        self.assertEqual(sent, 1)
        self.assertEqual([c.kwargs["subscription_info"]["endpoint"] for c in webpush.call_args_list], [good.endpoint])
        self.assertIn("timeout", webpush.call_args.kwargs)
        self.assertFalse(PushSubscription.objects.filter(pk=bad.pk).exists())


class DuplicateStudentReportTests(TestCase):
    def test_reports_duplicates_without_merging(self):
        Student.objects.create(phone_number="+4915123456789")
        Student.objects.create(phone_number="+49 151 23456789")
        Student.objects.create(phone_number="+88239000001")
        out = StringIO()
        call_command("report_duplicate_students", stdout=out)
        text = out.getvalue()
        self.assertIn("Duplicate groups (same person, several Student rows): 1", text)
        self.assertIn("+4915123456789:", text)
        self.assertIn("no longer pass OTP validation (cannot log in): 1", text)
        self.assertEqual(Student.objects.count(), 3)  # report only
