from django.db import migrations

from apps.students.models import generate_referral_code


def backfill_referral_codes(apps, schema_editor):
    Student = apps.get_model("students", "Student")
    existing_codes = set(Student.objects.exclude(referral_code=None).values_list("referral_code", flat=True))
    for student in Student.objects.filter(referral_code=None):
        code = generate_referral_code()
        while code in existing_codes:
            code = generate_referral_code()
        existing_codes.add(code)
        student.referral_code = code
        student.save(update_fields=["referral_code"])


def noop_reverse(apps, schema_editor):
    pass  # nothing to undo — referral_code is dropped by 0003's reverse anyway


class Migration(migrations.Migration):

    dependencies = [
        ('students', '0003_referral_and_credits'),
    ]

    operations = [
        migrations.RunPython(backfill_referral_codes, noop_reverse),
    ]
