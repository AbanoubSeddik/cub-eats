import uuid

from django.db import models


class Restaurant(models.Model):
    name = models.CharField(max_length=150, unique=True)
    is_active = models.BooleanField(default=True, help_text="Whether the restaurant is currently accepting orders")
    # Forward-compatibility only — nothing populates this yet (see CLAUDE.md:
    # no AI-generated/stock photography, real photos or nothing). When null,
    # the frontend renders a typographic identity treatment instead.
    image_url = models.URLField(max_length=500, null=True, blank=True)

    # Minimal dashboard access per CLAUDE.md Auth section (token link, no
    # account system). Used both as the WebSocket URL token (browsers can't
    # set custom headers on a WS handshake) and, for HTTP endpoints, as an
    # Authorization header value — never put in a URL there, to keep it out
    # of access logs. Regenerable via the admin if it leaks.
    dashboard_token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)

    created_at = models.DateTimeField(auto_now_add=True)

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
    # Same forward-compatibility note as Restaurant.image_url above.
    image_url = models.URLField(max_length=500, null=True, blank=True)

    def __str__(self):
        return f"{self.name} ({self.restaurant.name})"
