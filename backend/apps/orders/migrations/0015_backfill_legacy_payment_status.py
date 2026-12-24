"""Orders placed before authorize-then-capture had their service fee
charged immediately at placement — mark those `captured`, so refusing/
cancelling/expiring one still refunds it (services._apply_transition only
refunds a captured payment) and nothing ever tries to capture it again.
Orders with no PaymentIntent (credit-covered) keep not_applicable."""

from django.db import migrations


def backfill(apps, schema_editor):
    Order = apps.get_model("orders", "Order")
    for order in Order.objects.exclude(stripe_payment_reference__isnull=True).exclude(stripe_payment_reference=""):
        order.payment_status = "captured"
        order.online_amount = order.service_fee_amount
        order.save(update_fields=["payment_status", "online_amount"])


class Migration(migrations.Migration):
    dependencies = [("orders", "0014_order_online_payment_fields")]
    operations = [migrations.RunPython(backfill, migrations.RunPython.noop)]
