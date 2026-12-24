from django.contrib import admin

from .models import PaymentAttempt, ProcessedStripeEvent


@admin.register(PaymentAttempt)
class PaymentAttemptAdmin(admin.ModelAdmin):
    list_display = ("payment_intent_id", "kind", "student", "restaurant", "amount_cents", "outcome", "created_at")
    list_filter = ("outcome", "kind", "restaurant")
    search_fields = ("payment_intent_id",)
    readonly_fields = [f.name for f in PaymentAttempt._meta.fields]


@admin.register(ProcessedStripeEvent)
class ProcessedStripeEventAdmin(admin.ModelAdmin):
    list_display = ("event_id", "event_type", "received_at")
    search_fields = ("event_id",)
    list_filter = ("event_type",)
