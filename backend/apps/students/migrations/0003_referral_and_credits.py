import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('students', '0002_studentsession'),
    ]

    operations = [
        migrations.AddField(
            model_name='student',
            name='free_service_fee_credits',
            field=models.PositiveIntegerField(default=0),
        ),
        migrations.CreateModel(
            name='Referral',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('reward_granted', models.BooleanField(default=False)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('referee', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='referred_by', to='students.student')),
                ('referrer', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='referrals_made', to='students.student')),
            ],
        ),
        # Nullable/non-unique for now — the next migration backfills a real
        # unique code per existing row before 0005 tightens this to its
        # final unique+non-null state. A single-step AddField with a
        # callable default (Django's default codegen) evaluates the
        # callable once and reuses that one value for every existing row,
        # which would violate the unique constraint immediately for any
        # table with more than one existing row — confirmed the hard way
        # (a real UniqueViolation against this dev DB's 2 existing Student
        # rows) before writing this out as an explicit 3-step migration.
        migrations.AddField(
            model_name='student',
            name='referral_code',
            field=models.CharField(max_length=8, null=True, editable=False),
        ),
    ]
