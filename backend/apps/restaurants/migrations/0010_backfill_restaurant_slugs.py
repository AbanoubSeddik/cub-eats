from django.db import migrations
from django.db.models import Q

from apps.restaurants.slugs import unique_slug


def backfill_restaurant_slugs(apps, schema_editor):
    # Ordered by pk so the oldest restaurant keeps the un-suffixed slug if
    # two names ever slugify identically (e.g. "Pizza Co." / "Pizza Co!").
    Restaurant = apps.get_model("restaurants", "Restaurant")
    taken = set(Restaurant.objects.exclude(slug=None).exclude(slug="").values_list("slug", flat=True))
    for restaurant in Restaurant.objects.filter(Q(slug__isnull=True) | Q(slug="")).order_by("pk"):
        slug = unique_slug(restaurant.name, taken)
        taken.add(slug)
        restaurant.slug = slug
        restaurant.save(update_fields=["slug"])


def noop_reverse(apps, schema_editor):
    pass  # nothing to undo — the column itself is dropped by 0009's reverse


class Migration(migrations.Migration):

    dependencies = [
        ('restaurants', '0009_restaurant_slug'),
    ]

    operations = [
        migrations.RunPython(backfill_restaurant_slugs, noop_reverse),
    ]
