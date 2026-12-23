"""H5 — Django admin brute-force protection (django-axes)."""

from axes.models import AccessAttempt
from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse


@override_settings(AXES_FAILURE_LIMIT=5)
class AdminLockoutTests(TestCase):
    def setUp(self):
        get_user_model().objects.create_superuser("founder", "f@example.org", "correct-horse-battery")
        self.login_url = reverse("admin:login")

    def attempt(self, password, ip="203.0.113.7"):
        return self.client.post(
            self.login_url, {"username": "founder", "password": password, "next": f"/{settings.ADMIN_URL}"},
            REMOTE_ADDR=ip,
        )

    def test_correct_password_logs_in(self):
        response = self.attempt("correct-horse-battery")
        self.assertEqual(response.status_code, 302)

    def test_lockout_after_repeated_failures(self):
        for _ in range(4):
            self.assertEqual(self.attempt("wrong").status_code, 200)  # form re-rendered with an error
        self.assertEqual(self.attempt("wrong").status_code, 429)  # 5th failure trips the lock
        # Even the right password is refused while locked out.
        self.assertEqual(self.attempt("correct-horse-battery").status_code, 429)
        self.assertTrue(AccessAttempt.objects.filter(username="founder").exists())

    def test_lock_is_per_username_and_ip(self):
        for _ in range(5):
            self.attempt("wrong", ip="203.0.113.7")
        # Someone else hammering the founder's username from another IP
        # can't lock the founder out of their own network.
        self.assertEqual(self.attempt("correct-horse-battery", ip="198.51.100.20").status_code, 302)

    def test_success_resets_failure_count(self):
        for _ in range(4):
            self.attempt("wrong")
        self.assertEqual(self.attempt("correct-horse-battery").status_code, 302)
        self.client.logout()
        for _ in range(4):
            self.assertEqual(self.attempt("wrong").status_code, 200)
