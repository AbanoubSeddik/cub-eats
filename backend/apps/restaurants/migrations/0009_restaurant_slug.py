from django.db import migrations, models


class Migration(migrations.Migration):
    """Step 1 of 3 for Restaurant.slug — same explicit add-nullable →
    backfill → tighten-to-unique split as students/0003–0005's
    referral_code (see the comment there for the UniqueViolation a
    one-step AddField with a default hits on a table with existing rows)."""

    dependencies = [
        ('restaurants', '0008_bundle_ends_at_bundle_starts_at'),
    ]

    operations = [
        migrations.AddField(
            model_name='restaurant',
            name='slug',
            field=models.SlugField(max_length=60, null=True, blank=True),
        ),
    ]
