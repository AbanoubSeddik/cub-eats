"""Security audit H4: store only a SHA-256 hash of each student session
token, and give sessions a sliding expiry.

Hashes existing tokens *in place* so every currently logged-in device keeps
working (the client still holds the same raw UUID; the server now compares
hashes). Existing sessions get a fresh full TTL from migration time rather
than created_at + TTL — otherwise every pilot tester would be logged out the
moment this deploys, which is exactly the "current sessions keep working"
requirement.

Steps: add nullable columns → backfill → drop the raw `token` column →
tighten to NOT NULL/unique. Irreversible by nature (a hash can't be turned
back into the token), so the backwards path is a no-op data step: rolling
back leaves sessions without raw tokens, i.e. everyone must log in again.
"""

import hashlib
import uuid
from datetime import timedelta

import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


def hash_existing_tokens(apps, schema_editor):
    StudentSession = apps.get_model("students", "StudentSession")
    now = django.utils.timezone.now()
    expires_at = now + timedelta(days=getattr(settings, "STUDENT_SESSION_TTL_DAYS", 30))
    for session in StudentSession.objects.all().only("pk", "token").iterator():
        canonical = str(uuid.UUID(str(session.token)))
        StudentSession.objects.filter(pk=session.pk).update(
            token_hash=hashlib.sha256(canonical.encode("ascii")).hexdigest(),
            last_used_at=now,
            expires_at=expires_at,
        )


class Migration(migrations.Migration):

    dependencies = [
        ("students", "0008_student_name"),
    ]

    operations = [
        migrations.AddField(
            model_name="studentsession",
            name="token_hash",
            field=models.CharField(max_length=64, null=True, editable=False),
        ),
        migrations.AddField(
            model_name="studentsession",
            name="last_used_at",
            field=models.DateTimeField(null=True),
        ),
        migrations.AddField(
            model_name="studentsession",
            name="expires_at",
            field=models.DateTimeField(null=True),
        ),
        migrations.RunPython(hash_existing_tokens, migrations.RunPython.noop),
        migrations.RemoveField(
            model_name="studentsession",
            name="token",
        ),
        migrations.AlterField(
            model_name="studentsession",
            name="token_hash",
            field=models.CharField(max_length=64, unique=True, editable=False),
        ),
        migrations.AlterField(
            model_name="studentsession",
            name="last_used_at",
            field=models.DateTimeField(default=django.utils.timezone.now),
        ),
        migrations.AlterField(
            model_name="studentsession",
            name="expires_at",
            field=models.DateTimeField(),
        ),
    ]
