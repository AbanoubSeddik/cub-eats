import uuid

from django.db import models


class Student(models.Model):
    """Authenticated via phone number + SMS OTP (Twilio Verify — see otp_client.py)."""

    phone_number = models.CharField(max_length=20, unique=True, help_text="E.164 format, e.g. +4915123456789")
    created_at = models.DateTimeField(auto_now_add=True)

    # Not built on AbstractBaseUser (no password/username — auth is purely
    # OTP-issued session tokens, see StudentTokenAuthentication), so this
    # doesn't come for free. Needed for DRF's stock UserRateThrottle
    # (see apps/orders/throttling.py), which checks request.user.is_authenticated
    # to decide whether to key on the user's pk vs. the request's IP —
    # StudentTokenAuthentication only ever returns a real Student here, so
    # this is always true in practice, not conditional per-instance.
    is_authenticated = True

    def __str__(self):
        return self.phone_number


class StudentSession(models.Model):
    """Issued after a successful OTP verification. Bearer token, one row per
    logged-in device — unlike Restaurant's single dashboard_token, a student
    can be logged in on several devices at once, so sessions are their own
    rows rather than a single field on Student."""

    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name="sessions")
    token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Session for {self.student.phone_number}"
