from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models


class Audience(models.TextChoices):
    ALL = "all", "Everyone"
    STUDENTS = "students", "Students (student app)"
    RESTAURANTS = "restaurants", "Restaurants (dashboard)"
    DRIVERS = "drivers", "Drivers (driver app)"


FLAG_KEY_VALIDATOR = RegexValidator(
    r"^[a-z0-9][a-z0-9_.-]{0,63}$",
    "Lower-case letters, digits, '_', '.', '-' only (e.g. 'group-orders.v2').",
)


class FeatureFlag(models.Model):
    """A server-driven on/off switch for a UI feature.

    Flags are **not** a security mechanism: GET /api/features/ is public and
    a client can ignore what it says. Anything that must be enforced is
    checked server-side (use services.flag_enabled() in the view as well,
    if the backend needs to honour the flag too).
    """

    key = models.CharField(max_length=64, unique=True, validators=[FLAG_KEY_VALIDATOR])
    enabled = models.BooleanField(
        default=False, help_text="Master switch. Off = off for everyone, whatever the rollout says."
    )
    rollout_percentage = models.PositiveSmallIntegerField(
        default=100,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
        help_text=(
            "Share of signed-in users who get it (stable per user: hash of user id + key). "
            "Signed-out callers only see a flag when this is 100."
        ),
    )
    audience = models.CharField(max_length=16, choices=Audience.choices, default=Audience.ALL)
    description = models.TextField(blank=True, help_text="What it turns on, and when it can be deleted.")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["key"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(rollout_percentage__gte=0, rollout_percentage__lte=100),
                name="feature_flag_rollout_0_100",
            ),
        ]

    def __str__(self):
        return self.key
