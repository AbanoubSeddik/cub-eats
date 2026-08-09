from django.db import models


class Student(models.Model):
    """Authenticated via phone number + SMS OTP (OTP flow not built yet)."""

    phone_number = models.CharField(max_length=20, unique=True, help_text="E.164 format, e.g. +4915123456789")
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.phone_number
