from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from django.db.models import Q

from apps.core.images import validate_image_upload

from .slugs import SLUG_MAX_LENGTH, unique_slug
from .tokens import new_token

# E.164: a leading "+", a non-zero country-code digit, then up to 14 more
# digits (15 max total), no spaces/dashes. Twilio's Messages API rejects
# anything else, so validating at write time (dashboard PATCH + Django
# admin both run model/serializer validation) turns a would-be silent
# send-time failure into an immediate, visible form error.
E164_PHONE_VALIDATOR = RegexValidator(
    regex=r"^\+[1-9]\d{6,14}$",
    message="Enter the number in international E.164 format, e.g. +4915123456789 (no spaces).",
)


# Prep time on accept (see CLAUDE.md "Prep time & estimated arrival"): the
# accept endpoint and the restaurant's own default are both bounded to this
# range. Fixed in code, not settings — the dashboard's one-tap buttons
# (10/15/20/30/45/60) and the validation must agree.
PREP_MINUTES_MIN = 5
PREP_MINUTES_MAX = 120
DEFAULT_PREP_MINUTES = 20

MENU_CATEGORY_MAX_LENGTH = 60
MENU_DESCRIPTION_MAX_LENGTH = 500


class Restaurant(models.Model):
    name = models.CharField(max_length=150, unique=True)
    # Public, human-readable handle for the "Order on CUB Eats" share link
    # (<STUDENT_APP_BASE_URL>/r/<slug>) that restaurants post in their
    # WhatsApp groups — see CLAUDE.md's "Restaurant share link" section.
    # Auto-generated from `name` on first save when left blank (see save()),
    # editable in Django admin. Deliberately NOT regenerated when the name
    # changes: links already pasted into WhatsApp must keep working, so a
    # rename is an explicit admin decision, never a side effect. Unlike
    # dashboard_token this is not a secret — it only resolves to the same
    # public menu anyone can already browse.
    slug = models.SlugField(
        max_length=SLUG_MAX_LENGTH, unique=True, blank=True,
        help_text="Public link: /r/<slug>. Leave blank to auto-generate from the name. "
        "Changing it breaks links already shared in WhatsApp groups.",
    )
    is_active = models.BooleanField(default=True, help_text="Whether the restaurant is currently accepting orders")
    # Short public blurb ("Turkish grill, open late"), shown to students on
    # the menu. Collected by the self-service onboarding wizard (see
    # apps/onboarding and CLAUDE.md's "Restaurant self-service onboarding");
    # optional, blank for restaurants created before it existed.
    description = models.CharField(max_length=200, blank=True, default="")
    # Real upload support (see CLAUDE.md: no AI-generated/stock photography —
    # real photos or nothing). When neither this nor the legacy image_url
    # below is set, the frontend renders a typographic identity treatment
    # instead.
    image = models.ImageField(upload_to="restaurants/", null=True, blank=True, validators=[validate_image_upload])
    # Legacy — predates real upload support. Kept, not backfilled/migrated,
    # so any restaurant seeded with a URL before uploads existed keeps
    # working; `image` above takes priority when both are set (see
    # serializers.resolve_image_url).
    image_url = models.URLField(max_length=500, null=True, blank=True, help_text="Legacy — use the Image upload field instead.")

    # Minimal dashboard access per CLAUDE.md Auth section (token link, no
    # account system), sent only as `Authorization: Bearer` (WebSockets use
    # short-lived tickets minted from it — see apps/realtime/). Only the
    # SHA-256 of the token is stored (see apps/restaurants/tokens.py); the
    # raw token is shown once, at creation (Django admin) or when the
    # restaurant regenerates its own link (dashboard Manage tab /
    # POST /api/dashboard/regenerate-link/). See CLAUDE.md "Security
    # hardening: tokens & realtime".
    dashboard_token_hash = models.CharField(max_length=64, unique=True, editable=False)

    # Missed-order escalation (see CLAUDE.md's "Missed-order escalation"
    # section and apps/orders/services.escalate_unaccepted_orders): one SMS
    # goes here if an order sits unaccepted past ESCALATION_SMS_SECONDS.
    # Deliberately its own field rather than a general "contact phone" — it
    # is specifically "whose phone buzzes when an order is being missed"
    # (often the owner's personal mobile, not the shop landline), and it is
    # never shown to students. Blank = SMS escalation disabled for this
    # restaurant (the dashboard's audible alarm still works regardless).
    # Editable by the restaurant itself from the dashboard's Manage tab, and
    # in Django admin.
    alert_phone = models.CharField(
        max_length=20, blank=True, default="", validators=[E164_PHONE_VALIDATOR],
        help_text="E.164 mobile number for missed-order SMS alerts, e.g. +4915123456789. Leave blank to disable SMS alerts.",
    )

    # Stripe Connect (see CLAUDE.md's "Online payment (Stripe Connect)"
    # section). The restaurant's own Express connected account: "Pay now"
    # orders are destination charges with on_behalf_of=this account, so the
    # food money settles straight into the restaurant's Stripe balance and
    # is paid out to its bank on Stripe's default automatic schedule — the
    # platform never holds it. Blank = never started onboarding.
    #
    # The three flags are a *cache* of the account's state at Stripe,
    # refreshed by the `account.updated` webhook and by the dashboard's
    # "refresh status" call on return from onboarding. They're never the
    # last line of defence: a stale charges_enabled=True only means a
    # PaymentIntent creation attempt that Stripe itself then rejects.
    # charges_enabled is the one that gates "Pay now" at checkout.
    stripe_account_id = models.CharField(
        max_length=255, blank=True, default="",
        help_text="Stripe Connect Express account id (acct_…). Created from the dashboard's Manage tab.",
    )
    stripe_charges_enabled = models.BooleanField(default=False, help_text="Cached from Stripe — gates 'Pay now' at checkout.")
    stripe_payouts_enabled = models.BooleanField(default=False, help_text="Cached from Stripe.")
    stripe_details_submitted = models.BooleanField(default=False, help_text="Cached from Stripe.")
    stripe_status_updated_at = models.DateTimeField(null=True, blank=True)

    # Prep time & estimated arrival (see CLAUDE.md). The default the
    # dashboard's accept buttons pre-select (a device's own last choice wins
    # over it client-side) and what the accept endpoint uses when no
    # prep_minutes is sent. Editable in the dashboard's Manage tab.
    default_prep_minutes = models.PositiveSmallIntegerField(
        default=DEFAULT_PREP_MINUTES,
        validators=[MinValueValidator(PREP_MINUTES_MIN), MaxValueValidator(PREP_MINUTES_MAX)],
        help_text=f"Default kitchen prep time when accepting an order ({PREP_MINUTES_MIN}–{PREP_MINUTES_MAX} min).",
    )
    # Where drivers pick orders up — origin of the straight-line travel
    # estimate (apps/orders/eta.py). Optional: blank = a flat
    # ETA_DEFAULT_TRAVEL_MINUTES is assumed instead. Not public (never on a
    # student-facing restaurant serializer); set in Django admin.
    pickup_lat = models.DecimalField(
        max_digits=9, decimal_places=6, null=True, blank=True,
        validators=[MinValueValidator(-90), MaxValueValidator(90)],
        help_text="Pickup location latitude, for estimated arrival times. Set both or neither.",
    )
    pickup_lng = models.DecimalField(
        max_digits=9, decimal_places=6, null=True, blank=True,
        validators=[MinValueValidator(-180), MaxValueValidator(180)],
        help_text="Pickup location longitude.",
    )

    created_at = models.DateTimeField(auto_now_add=True)

    @property
    def accepts_online_payment(self):
        """Whether checkout may offer "Pay now" for this restaurant —
        re-checked server-side when the PaymentIntent is created and again
        when the order is placed, never trusted from the client."""
        return bool(self.stripe_account_id) and self.stripe_charges_enabled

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

    def clean(self):
        # Django admin path (ModelForm → full_clean → clean) for security
        # audit L3: the same phone normalization + country allowlist +
        # mobile-only rule as the dashboard serializer, so an admin can't
        # save a premium-rate/foreign escalation number either. Field
        # validators (the E.164 regex) run before this; we then canonicalize.
        super().clean()
        if self.alert_phone:
            from apps.students.phones import InvalidPhoneNumber, normalize_alert_phone

            try:
                self.alert_phone = normalize_alert_phone(self.alert_phone)
            except InvalidPhoneNumber as exc:
                raise ValidationError({"alert_phone": str(exc)})

    # The raw token of a freshly generated/regenerated link, held on the
    # instance only (never persisted) so the code path that created it can
    # show it exactly once. None on any instance loaded from the database.
    dashboard_token = None

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = unique_slug(self.name, _TakenSlugs(exclude_pk=self.pk))
        if not self.dashboard_token_hash:
            self.dashboard_token, self.dashboard_token_hash = new_token()
        super().save(*args, **kwargs)

    def regenerate_dashboard_token(self):
        """Issue a new dashboard link and invalidate the old one everywhere:
        HTTP auth fails immediately (hash no longer matches), and every open
        dashboard WebSocket is told to re-check and closes with 4401 after
        commit. Returns the new raw token — the only time it is available."""
        from apps.realtime.revocation import revoke_restaurant_sockets

        self.dashboard_token, self.dashboard_token_hash = new_token()
        self.save(update_fields=["dashboard_token_hash"])
        revoke_restaurant_sockets(self.pk)
        return self.dashboard_token


class _TakenSlugs:
    """`in`-check against the live table for unique_slug() — one cheap
    indexed EXISTS per candidate, only ever run on a blank-slug save.
    (A concurrent create racing for the same slug still hits the DB unique
    constraint and fails loudly rather than silently duplicating — fine for
    admin-only restaurant onboarding.)"""

    def __init__(self, exclude_pk=None):
        self.exclude_pk = exclude_pk

    def __contains__(self, candidate):
        return Restaurant.objects.filter(slug=candidate).exclude(pk=self.exclude_pk).exists()


class MenuItem(models.Model):
    restaurant = models.ForeignKey(Restaurant, on_delete=models.CASCADE, related_name="menu_items")
    name = models.CharField(max_length=150)
    # Strictly positive (M2): a negative price used to be accepted and
    # produced a negative order subtotal. Enforced at three layers — this
    # validator (admin/full_clean), the dashboard serializer's min_value,
    # and the DB CheckConstraint below (anything bypassing both).
    price = models.DecimalField(max_digits=6, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    is_available = models.BooleanField(default=True)
    image = models.ImageField(upload_to="menu_items/", null=True, blank=True, validators=[validate_image_upload])
    # Legacy — same reasoning as Restaurant.image_url above.
    image_url = models.URLField(max_length=500, null=True, blank=True, help_text="Legacy — use the Image upload field instead.")
    # Menu structure as printed on the restaurant's own menu (see CLAUDE.md
    # "Real menus"): a section heading ("Pizza", "Drinks"), the ingredients/
    # notes line under the dish name, and the position on the menu. All
    # optional; items created before these existed keep "", "" and 0.
    category = models.CharField(max_length=MENU_CATEGORY_MAX_LENGTH, blank=True, default="")
    description = models.TextField(blank=True, default="")
    sort_order = models.PositiveIntegerField(default=0, help_text="Position on the menu (lower first).")
    # Which menu fixture last wrote this item (`import_menus`, e.g.
    # "hafen-kebab"); blank = created by hand (dashboard, admin, photo
    # import). The importer only ever marks *its own* items unavailable
    # when they drop out of the file, never a restaurant's hand-made ones.
    import_source = models.CharField(max_length=60, blank=True, default="", editable=False)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(price__gt=0), name="menuitem_price_positive"),
        ]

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
        validators=[MinValueValidator(Decimal("0.01"))],
        help_text="Percentage (0-100) or flat EUR amount, depending on discount_type.",
    )
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-starts_at"]
        # Same rules DashboardDealWriteSerializer already validates, now
        # also guaranteed by the DB (M2): value > 0, and a percentage never
        # above 100.
        constraints = [
            models.CheckConstraint(condition=Q(discount_value__gt=0), name="deal_discount_value_positive"),
            models.CheckConstraint(
                condition=~Q(discount_type="percentage") | Q(discount_value__lte=100),
                name="deal_percentage_at_most_100",
            ),
        ]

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
    price = models.DecimalField(max_digits=6, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    is_available = models.BooleanField(default=True)
    starts_at = models.DateTimeField(null=True, blank=True, help_text="Optional visibility window — set together with ends_at, or left null.")
    ends_at = models.DateTimeField(null=True, blank=True, help_text="Optional visibility window — set together with starts_at, or left null.")
    image = models.ImageField(upload_to="bundles/", null=True, blank=True, validators=[validate_image_upload])
    # Legacy — same reasoning as Restaurant.image_url/MenuItem.image_url above.
    image_url = models.URLField(max_length=500, null=True, blank=True, help_text="Legacy — use the Image upload field instead.")

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(price__gt=0), name="bundle_price_positive"),
        ]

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
    # SHA-256 of the driver's magic-link token (same scheme as
    # Restaurant.dashboard_token_hash). The raw token is only returned when
    # the driver is created or their link is regenerated.
    token_hash = models.CharField(max_length=64, unique=True, editable=False)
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

    # Raw token of a freshly generated/regenerated link — instance-only,
    # never persisted (see Restaurant.dashboard_token).
    token = None

    def save(self, *args, **kwargs):
        if not self.token_hash:
            self.token, self.token_hash = new_token()
        super().save(*args, **kwargs)
        if not self.is_active and self.pk:
            # Deactivation must cut off an already-open driver app too, not
            # just future HTTP requests. Harmless if repeated: the consumer
            # re-checks validity before closing.
            from apps.realtime.revocation import revoke_driver_sockets

            revoke_driver_sockets(self.pk)

    def delete(self, *args, **kwargs):
        from apps.realtime.revocation import revoke_driver_sockets

        driver_id = self.pk
        result = super().delete(*args, **kwargs)
        revoke_driver_sockets(driver_id)
        return result

    def regenerate_token(self):
        """New link for this driver; the old one stops working for HTTP at
        once and open driver sockets close (4401) after commit. Returns the
        new raw token — the only time it is available."""
        from apps.realtime.revocation import revoke_driver_sockets

        self.token, self.token_hash = new_token()
        self.save(update_fields=["token_hash"])
        revoke_driver_sockets(self.pk)
        return self.token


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
