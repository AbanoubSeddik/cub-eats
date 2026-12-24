from django.contrib import admin

from apps.orders.models import OrderStatus

from .models import PushSubscription, Referral, Student, StudentSession


class StudentSessionInline(admin.TabularInline):
    model = StudentSession
    extra = 0
    # Only the SHA-256 hash is stored (see StudentSession) — the raw token
    # is unrecoverable, by design. Revoke a device by deleting its row.
    fields = ("created_at", "last_used_at", "expires_at")
    readonly_fields = ("created_at", "last_used_at", "expires_at")
    can_delete = True


@admin.register(Student)
class StudentAdmin(admin.ModelAdmin):
    # Visibility, not auto-blocking, per CLAUDE.md's abuse/fraud guardrails
    # section — a simple derived count (computed per-row, not a stored/
    # denormalized field or scoring system) so a pattern like "cancelling
    # repeatedly after payment" is noticeable at a glance in the changelist,
    # for a human to manually review and decide on. Kept as two separate
    # columns rather than one merged number: a restaurant refusing an order
    # is a different signal from a student cancelling one, and combining
    # them would make the exact pattern this exists to surface harder to
    # read, not easier. Two extra queries per row — an annotate()-based
    # version would be more efficient, but this is pilot-scale (a few dozen
    # students, viewed occasionally) and the simpler version is easier to
    # verify is correct; revisit if the student list ever gets large.
    list_display = (
        "phone_number",
        "created_at",
        "referral_code",
        "free_service_fee_credits",
        "order_status_notifications",
        "promotional_notifications",
        "cancelled_orders_count",
        "refused_orders_count",
    )
    list_filter = ("order_status_notifications", "promotional_notifications")
    readonly_fields = ("referral_code",)
    inlines = [StudentSessionInline]

    @admin.display(description="Cancelled")
    def cancelled_orders_count(self, obj):
        return obj.orders.filter(status=OrderStatus.CANCELLED).count()

    @admin.display(description="Refused")
    def refused_orders_count(self, obj):
        return obj.orders.filter(status=OrderStatus.REFUSED).count()


@admin.register(StudentSession)
class StudentSessionAdmin(admin.ModelAdmin):
    list_display = ("student", "created_at", "last_used_at", "expires_at")
    readonly_fields = ("token_hash", "created_at", "last_used_at")


@admin.register(Referral)
class ReferralAdmin(admin.ModelAdmin):
    list_display = ("referrer", "referee", "reward_granted", "created_at")
    list_filter = ("reward_granted",)


@admin.register(PushSubscription)
class PushSubscriptionAdmin(admin.ModelAdmin):
    list_display = ("student", "endpoint", "created_at")
    readonly_fields = ("endpoint", "p256dh", "auth")
