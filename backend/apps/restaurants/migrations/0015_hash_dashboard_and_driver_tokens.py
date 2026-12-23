"""Store only SHA-256 hashes of restaurant dashboard and driver tokens.

Existing links keep working: each existing UUID token is hashed in place
(`apps.restaurants.tokens.hash_token`, which normalises the UUID spelling
exactly as authentication does), then the plaintext column is dropped.

Irreversible by design — the plaintext tokens no longer exist after this
runs, so there is nothing to restore. Reversing creates fresh random tokens
(every old link stops working), which is the safe direction for a rollback.
"""

import uuid

from django.db import migrations, models


def hash_existing_tokens(apps, schema_editor):
    from apps.restaurants.tokens import hash_token

    Restaurant = apps.get_model("restaurants", "Restaurant")
    Driver = apps.get_model("restaurants", "Driver")
    for restaurant in Restaurant.objects.all().only("pk", "dashboard_token"):
        restaurant.dashboard_token_hash = hash_token(str(restaurant.dashboard_token))
        restaurant.save(update_fields=["dashboard_token_hash"])
    for driver in Driver.objects.all().only("pk", "token"):
        driver.token_hash = hash_token(str(driver.token))
        driver.save(update_fields=["token_hash"])


def unhash_to_fresh_tokens(apps, schema_editor):
    # The originals are gone; issue new random ones so the reversed schema's
    # unique UUID columns are valid. Old links will not work after a rollback.
    Restaurant = apps.get_model("restaurants", "Restaurant")
    Driver = apps.get_model("restaurants", "Driver")
    for restaurant in Restaurant.objects.all():
        restaurant.dashboard_token = uuid.uuid4()
        restaurant.save(update_fields=["dashboard_token"])
    for driver in Driver.objects.all():
        driver.token = uuid.uuid4()
        driver.save(update_fields=["token"])


class Migration(migrations.Migration):

    dependencies = [
        ("restaurants", "0014_restaurant_stripe_account_id_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="restaurant",
            name="dashboard_token_hash",
            field=models.CharField(editable=False, max_length=64, null=True),
        ),
        migrations.AddField(
            model_name="driver",
            name="token_hash",
            field=models.CharField(editable=False, max_length=64, null=True),
        ),
        # Reverse of RemoveField re-adds the column with its default (a
        # fresh uuid4 per row via the callable is NOT applied per-row by
        # AddField), so allow null first and fill it in the reverse RunPython.
        migrations.AlterField(
            model_name="restaurant",
            name="dashboard_token",
            field=models.UUIDField(default=uuid.uuid4, editable=False, null=True),
        ),
        migrations.AlterField(
            model_name="driver",
            name="token",
            field=models.UUIDField(default=uuid.uuid4, editable=False, null=True),
        ),
        migrations.RunPython(hash_existing_tokens, unhash_to_fresh_tokens),
        migrations.RemoveField(model_name="restaurant", name="dashboard_token"),
        migrations.RemoveField(model_name="driver", name="token"),
        migrations.AlterField(
            model_name="restaurant",
            name="dashboard_token_hash",
            field=models.CharField(editable=False, max_length=64, unique=True),
        ),
        migrations.AlterField(
            model_name="driver",
            name="token_hash",
            field=models.CharField(editable=False, max_length=64, unique=True),
        ),
    ]
