"""Report Student rows whose phone numbers normalize to the same E.164
number (security audit H2).

Before server-side normalization, "+4915123456789" and "+49 151 23456789"
were different `Student.phone_number` values, so one human could end up
with several accounts (dodging per-student limits, farming referral
rewards). This command only REPORTS them — it never merges or deletes:
merging means deciding which row keeps orders/referrals/credits/sessions,
which is a judgment call for the founder per case, not something to do
silently in a migration. Also lists rows that don't normalize at all
(invalid, foreign or non-mobile numbers) — those students can no longer
log in with that exact string, since the OTP endpoints now reject it.

After merging duplicates by hand, the surviving row's phone_number should
be updated to its canonical E.164 form (printed below), or that student's
next login will create yet another row.

Exit code is 0 either way; use --fail-on-findings in CI/cron to get 1.
"""

from collections import defaultdict

from django.core.management.base import BaseCommand, CommandError

from apps.students.models import Student
from apps.students.phones import InvalidPhoneNumber, normalize_otp_phone


class Command(BaseCommand):
    help = "Report students whose phone numbers normalize to the same E.164 number (report only, never merges)."

    def add_arguments(self, parser):
        parser.add_argument("--fail-on-findings", action="store_true", help="Exit non-zero if anything is reported.")

    def handle(self, *args, **options):
        groups = defaultdict(list)
        unnormalizable = []
        non_canonical = []
        for student in Student.objects.order_by("created_at", "pk").iterator():
            try:
                canonical = normalize_otp_phone(student.phone_number)
            except InvalidPhoneNumber as exc:
                unnormalizable.append((student, str(exc)))
                continue
            groups[canonical].append(student)
            if canonical != student.phone_number:
                non_canonical.append((student, canonical))

        duplicates = {number: rows for number, rows in groups.items() if len(rows) > 1}

        self.stdout.write(f"Duplicate groups (same person, several Student rows): {len(duplicates)}")
        for number, rows in sorted(duplicates.items()):
            self.stdout.write(f"  {number}:")
            for student in rows:
                self.stdout.write(
                    f"    id={student.pk} stored={student.phone_number!r} name={student.name!r} "
                    f"created={student.created_at:%Y-%m-%d} orders={student.orders.count()} "
                    f"credits={student.free_service_fee_credits}"
                )

        self.stdout.write(f"Rows not stored in canonical E.164 form: {len(non_canonical)}")
        for student, canonical in non_canonical:
            self.stdout.write(f"  id={student.pk} stored={student.phone_number!r} canonical={canonical}")

        self.stdout.write(f"Rows that no longer pass OTP validation (cannot log in): {len(unnormalizable)}")
        for student, reason in unnormalizable:
            self.stdout.write(f"  id={student.pk} stored={student.phone_number!r} reason={reason}")

        if options["fail_on_findings"] and (duplicates or non_canonical or unnormalizable):
            raise CommandError("Findings reported above.")
