import uuid
from decimal import Decimal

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
    # for free. General DRF/Django compatibility attribute — e.g. any future
    # DRF UserRateThrottle scoped to a Restaurant would need
    # request.user.is_authenticated to decide whether to key on the user's
    # pk vs. the request's IP, same reasoning/precedent as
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


class DiscountType(models.TextChoices):
    PERCENTAGE = "percentage", "Percentage"
    FLAT = "flat", "Flat amount"


class Deal(models.Model):
    """Restaurant-created discount on the whole order's *food* subtotal —
    not per-item, not the platform's service fee, not menu-item bundling
    (see CLAUDE.md's Rush hour alerts + Deals/Offers section: v1 is flat
    %/amount discounts only, real bundling is explicitly deferred to a
    separate later stage). Auto-applied at checkout by
    apps/orders/services.place_order() for whichever deal is active
    (starts_at <= now <= ends_at) at order time — no code entry needed.

    This model is also the entire implementation of "Happy Hour" (see
    apps/restaurants/views.py's DashboardDealsView) — the founder's actual
    original request, which the earlier "rush hour alert" (retired) had
    misread as an immediate no-discount nudge instead of a scheduled
    discount window. No separate Happy Hour model exists or is needed:
    starts_at/ends_at + discount_type/value + the announce-on-create push
    is exactly Happy Hour's shape already.

    Only one deal may be active at a restaurant at a time (see
    DashboardDealWriteSerializer's overlap validation) — a deliberate,
    flagged v1 choice: a second overlapping deal is *rejected at creation*
    rather than the two somehow being combined or the "better" one picked.
    Simpler and fully predictable for both the restaurant creating deals
    and place_order()'s lookup (which can then just take the one match
    instead of needing tie-break logic)."""

    restaurant = models.ForeignKey(Restaurant, on_delete=models.CASCADE, related_name="deals")
    title = models.CharField(max_length=150, help_text="Shown to students, e.g. \"Happy Hour\" or \"20% off lunch\".")
    discount_type = models.CharField(max_length=10, choices=DiscountType.choices)
    discount_value = models.DecimalField(
        max_digits=6, decimal_places=2,
        help_text="Percentage (0-100) or flat EUR amount, depending on discount_type.",
    )
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-starts_at"]

    def __str__(self):
        return f"{self.title} ({self.restaurant.name})"

    def compute_discount(self, subtotal: Decimal) -> Decimal:
        """EUR amount to knock off `subtotal` (the food subtotal — sum of
        OrderItem price*quantity — never the service fee). Capped at the
        subtotal itself so a flat discount larger than the order can never
        produce a negative total."""
        if self.discount_type == DiscountType.PERCENTAGE:
            raw = subtotal * self.discount_value / Decimal("100")
        else:
            raw = self.discount_value
        return min(raw, subtotal).quantize(Decimal("0.01"))


class Bundle(models.Model):
    """A fixed-price combo of the restaurant's own menu items (e.g. "Burger +
    Fries + Drink — €8") — un-defers the bundling/combo-pricing feature
    explicitly scoped out of the earlier Deals/Offers work (see CLAUDE.md:
    a Deal discounts whatever's in the cart, a Bundle is its own sellable
    unit at a fixed combined price — architecturally separate, as flagged
    back then).

    A Bundle is one sellable unit, not a detection layer over individually-
    added items: adding "2x" a bundle means 2 full bundles, not 2 of each
    constituent. See BundleItem for what's inside, and
    apps/orders/models.OrderItem's bundle/is_bundle/bundle_items_snapshot
    fields for how a bundle is snapshotted onto a past order — same
    audit-trail principle already used for MenuItem and Deal.

    starts_at/ends_at mirror Deal's own field shape exactly (same names,
    same semantics — a window is active when starts_at <= now <= ends_at),
    just optional as a *pair*: unlike Deal, which is inherently a
    scheduled thing and always requires both, most bundles never need a
    time limit at all. When a window is set, both sides are required
    together (see DashboardBundleWriteSerializer.validate) — no
    open-ended-on-one-side case to invent, same both-or-neither shape Deal
    already has. A one-time manual window, not automatic daily recurrence
    (confirmed explicitly) — once a window ends, the bundle simply
    disappears from the public menu until a restaurant edits it again (see
    get_bundles' time-window filter below); nothing resets or reactivates
    it on its own. Enforced both on the public menu endpoint (visibility)
    and again at order-placement time
    (apps/orders/serializers.OrderCreateSerializer.validate_items) — same
    "server re-verifies, never trusts the client" posture used throughout
    this codebase (Stripe amounts, the custom-location geofence, etc.)."""

    restaurant = models.ForeignKey(Restaurant, on_delete=models.CASCADE, related_name="bundles")
    name = models.CharField(max_length=150)
    price = models.DecimalField(max_digits=6, decimal_places=2)
    is_available = models.BooleanField(default=True)
    starts_at = models.DateTimeField(null=True, blank=True, help_text="Optional visibility window — set together with ends_at, or left null.")
    ends_at = models.DateTimeField(null=True, blank=True, help_text="Optional visibility window — set together with starts_at, or left null.")
    image = models.ImageField(upload_to="bundles/", null=True, blank=True)
    # Legacy — same reasoning as Restaurant.image_url/MenuItem.image_url above.
    image_url = models.URLField(max_length=500, null=True, blank=True, help_text="Legacy — use the Image upload field instead.")

    def __str__(self):
        return f"{self.name} ({self.restaurant.name})"


class BundleItem(models.Model):
    """One constituent line of a Bundle — "2x Fries", say. on_delete=CASCADE
    on menu_item (not SET_NULL/PROTECT): this is a *live product
    definition*, not order history — if a restaurant deletes a menu item
    that's part of a bundle, that bundle simply loses that constituent
    (dashboard staff can then edit the bundle), the same way deleting a
    menu item elsewhere in this app is always allowed and non-destructive
    to anything except itself. Contrast with OrderItem.bundle below, which
    IS historical data and stays SET_NULL + snapshotted."""

    bundle = models.ForeignKey(Bundle, on_delete=models.CASCADE, related_name="bundle_items")
    menu_item = models.ForeignKey(MenuItem, on_delete=models.CASCADE, related_name="bundle_items")
    quantity = models.PositiveIntegerField(default=1)

    def __str__(self):
        return f"{self.quantity}x {self.menu_item.name}"


class Driver(models.Model):
    """Restaurant-scoped driver identity — same magic-link token pattern as
    Restaurant.dashboard_token (see CLAUDE.md's Auth section): no account
    system, no OTP, just a bearer token a restaurant hands to their driver.

    Deliberately NOT `DriverAssignment`, the join-model CLAUDE.md originally
    sketched for this: in this v1 an order can only ever be "with" one
    driver at a time (no multi-driver handoff, no assignment history), so a
    single nullable `Order.driver` FK is sufficient and simpler — flagged
    as a scope decision, not an oversight."""

    restaurant = models.ForeignKey(Restaurant, on_delete=models.CASCADE, related_name="drivers")
    name = models.CharField(max_length=150)
    token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    is_active = models.BooleanField(default=True, help_text="An inactive driver can't authenticate — use this to remove a driver without losing their delivery history.")
    created_at = models.DateTimeField(auto_now_add=True)

    # Live GPS position (Driver flow Stage 4) — latest-known only, no
    # history log, same precision as DropPoint.lat/lng. Deliberately fields
    # on Driver itself rather than a separate model: v1 only ever needs
    # "where is this driver right now," never a movement history, so a
    # second model/table would just be overhead with nothing to query it
    # for. Only meaningful while the driver has an active out_for_delivery
    # order — see apps.orders.services.update_driver_location, the only
    # place these are ever written; a stale value here after their last
    # delivery doesn't mean they're currently trackable, callers must not
    # assume so from these fields alone.
    last_lat = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    last_lng = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    last_location_at = models.DateTimeField(null=True, blank=True)

    # Same reasoning as Restaurant.is_authenticated above — needed for any
    # future DRF UserRateThrottle keyed on request.user, and
    # DriverTokenAuthentication only ever returns a real Driver here.
    is_authenticated = True

    def __str__(self):
        return f"{self.name} ({self.restaurant.name})"

    def regenerate_token(self):
        self.token = uuid.uuid4()
        self.save(update_fields=["token"])


class DeliverySlot(models.Model):
    """A recurring daily batched delivery time a restaurant offers (e.g.
    12:30, 19:00, 22:00) — the restaurant cooks and dispatches every order
    scheduled for that slot together, instead of one-by-one ASAP. ASAP
    ordering stays the default and is unaffected; a slot is purely an
    opt-in alternative a student can pick at checkout.

    `time` is a wall-clock time in settings.TIME_ZONE (Europe/Berlin), not
    a UTC instant — "19:00" means 19:00 local on whatever day, across DST
    changes. Occurrences are materialized into real aware datetimes only
    by apps.restaurants.slots.upcoming_slot_occurrences(), the single
    place that math lives (offering, validating, and the order-time
    snapshot all go through it, so they can never disagree).

    `cutoff_minutes`: orders for an occurrence close this many minutes
    before it (kitchen prep lead time). Past the cutoff that occurrence
    simply isn't offered any more, and a crafted request for it is
    rejected server-side at order placement.

    Live product definition, not history: an Order snapshots the chosen
    occurrence's datetime into Order.scheduled_for at placement time, so
    editing/deactivating/deleting a slot later never rewrites what a past
    (or already-placed upcoming) order says (Order.delivery_slot is a
    reference-only SET_NULL FK, same pattern as Order.deal)."""

    restaurant = models.ForeignKey(Restaurant, on_delete=models.CASCADE, related_name="delivery_slots")
    time = models.TimeField(help_text="Local (Europe/Berlin) wall-clock delivery time, e.g. 19:00.")
    cutoff_minutes = models.PositiveSmallIntegerField(
        default=30, help_text="Orders for this slot close this many minutes before it.",
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["time"]
        constraints = [
            models.UniqueConstraint(fields=["restaurant", "time"], name="unique_delivery_slot_time_per_restaurant"),
        ]

    def __str__(self):
        return f"{self.time.strftime('%H:%M')} ({self.restaurant.name})"
