import uuid

from django.db import models


class Restaurant(models.Model):
    name = models.CharField(max_length=150, unique=True)
    is_active = models.BooleanField(default=True, help_text="Whether the restaurant is currently accepting orders")
    # Real upload support (see CLAUDE.md: no AI-generated/stock photography —
    # real photos or nothing). When neither this nor the legacy image_url
    # below is set, the frontend renders a typographic identity treatment
    # instead.
    image = models.ImageField(upload_to="restaurants/", null=True, blank=True)
    # Legacy — predates real upload support. Kept, not backfilled/migrated,
    # so any restaurant seeded with a URL before uploads existed keeps
    # working; `image` above takes priority when both are set (see
    # serializers.resolve_image_url).
    image_url = models.URLField(max_length=500, null=True, blank=True, help_text="Legacy — use the Image upload field instead.")

    # Minimal dashboard access per CLAUDE.md Auth section (token link, no
    # account system). Used both as the WebSocket URL token (browsers can't
    # set custom headers on a WS handshake) and, for HTTP endpoints, as an
    # Authorization header value — never put in a URL there, to keep it out
    # of access logs. Regenerable via the admin if it leaks.
    dashboard_token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)

    created_at = models.DateTimeField(auto_now_add=True)

    # Not built on AbstractBaseUser (dashboard access is a bare token, no
    # account system — see CLAUDE.md's Auth section), so this doesn't come
    # for free. Needed for DRF's stock UserRateThrottle (see
    # apps/restaurants/throttling.py's RushHourAlertThrottle), which checks
    # request.user.is_authenticated to decide whether to key on the user's
    # pk vs. the request's IP — same reasoning/precedent as
    # Student.is_authenticated. DashboardTokenAuthentication only ever
    # returns a real Restaurant here, so this is always true in practice.
    is_authenticated = True

    def __str__(self):
        return self.name

    def regenerate_dashboard_token(self):
        self.dashboard_token = uuid.uuid4()
        self.save(update_fields=["dashboard_token"])


class MenuItem(models.Model):
    restaurant = models.ForeignKey(Restaurant, on_delete=models.CASCADE, related_name="menu_items")
    name = models.CharField(max_length=150)
    price = models.DecimalField(max_digits=6, decimal_places=2)
    is_available = models.BooleanField(default=True)
    image = models.ImageField(upload_to="menu_items/", null=True, blank=True)
    # Legacy — same reasoning as Restaurant.image_url above.
    image_url = models.URLField(max_length=500, null=True, blank=True, help_text="Legacy — use the Image upload field instead.")

    def __str__(self):
        return f"{self.name} ({self.restaurant.name})"
