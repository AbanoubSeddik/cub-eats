from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('restaurants', '0011_backfill_restaurant_slugs'),
    ]

    operations = [
        migrations.AlterField(
            model_name='restaurant',
            name='slug',
            field=models.SlugField(blank=True, help_text='Public link: /r/<slug>. Leave blank to auto-generate from the name. Changing it breaks links already shared in WhatsApp groups.', max_length=60, unique=True),
        ),
    ]
