import apps.students.models
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('students', '0004_backfill_referral_codes'),
    ]

    operations = [
        migrations.AlterField(
            model_name='student',
            name='referral_code',
            field=models.CharField(default=apps.students.models.generate_referral_code, editable=False, max_length=8, unique=True),
        ),
    ]
