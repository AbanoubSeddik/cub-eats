"""Retention sweep for free-text / location personal data (M8).

Run daily from cron (see HANDOFF §9):

    python manage.py purge_old_personal_data            # apply
    python manage.py purge_old_personal_data --dry-run  # just count

What it wipes on orders placed more than PERSONAL_DATA_RETENTION_MONTHS
ago (default 6, approximated as 30-day months):
- Order.custom_address / custom_lat / custom_lng (a student's own address
  or dropped pin — the fixed college drop points are not personal data and
  stay, so history still says "Krupp — Block A")
- Order.decline_message and OrderStatusEvent.reason (restaurant free text
  that can mention the student)
- OrderItem.notes ("no onions, it's for my roommate Sam in C3 room 112")
- the same address/coordinate fields + cart-line notes on group orders
  created before the cutoff

What it keeps: the order rows themselves, items/prices/totals, statuses
and timestamps (needed for the restaurant's accounting / end-of-day
reports and for tax retention — see PRIVACY_NOTES.md), and the student
account (phone, name), which lives as long as the account does.

Also deletes every StudentSession already past its (sliding) `expires_at`
— those can never authenticate again; get_active() only drops them lazily
when the dead token is presented — and, if STUDENT_SESSION_MAX_AGE_DAYS is
set (> 0; default 0 = off), sessions created longer ago than that even if
still in use (an optional absolute cap on top of the sliding TTL). A
student whose session is purged just logs in again.

Idempotent and safe to re-run; prints what it changed.
"""

from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Q
from django.utils import timezone


class Command(BaseCommand):
    help = "Wipe custom addresses, notes and decline messages from old orders; delete expired student sessions."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="Count what would change without writing.")
        parser.add_argument("--months", type=int, default=None, help="Override PERSONAL_DATA_RETENTION_MONTHS.")

    def handle(self, *args, dry_run=False, months=None, **options):
        from apps.groups.models import GroupCartItem, GroupOrder
        from apps.orders.models import Order, OrderItem, OrderStatusEvent
        from apps.students.models import StudentSession

        now = timezone.now()
        months = settings.PERSONAL_DATA_RETENTION_MONTHS if months is None else months
        cutoff = now - timedelta(days=30 * months)
        max_age_days = settings.STUDENT_SESSION_MAX_AGE_DAYS

        old_orders = Order.objects.filter(placed_at__lt=cutoff)
        old_groups = GroupOrder.objects.filter(created_at__lt=cutoff)

        plan = {
            "order custom locations": (
                old_orders.exclude(custom_address="", custom_lat__isnull=True, custom_lng__isnull=True),
                {"custom_address": "", "custom_lat": None, "custom_lng": None},
            ),
            "order decline messages": (old_orders.exclude(decline_message=""), {"decline_message": ""}),
            "status-event reasons": (
                OrderStatusEvent.objects.filter(order__placed_at__lt=cutoff).exclude(reason=""),
                {"reason": ""},
            ),
            "order item notes": (
                OrderItem.objects.filter(order__placed_at__lt=cutoff, notes__isnull=False).exclude(notes=""),
                {"notes": None},
            ),
            "group custom locations": (
                old_groups.exclude(custom_address="", custom_lat__isnull=True, custom_lng__isnull=True),
                {"custom_address": "", "custom_lat": None, "custom_lng": None},
            ),
            "group cart notes": (
                GroupCartItem.objects.filter(group__created_at__lt=cutoff).exclude(notes=""),
                {"notes": ""},
            ),
        }

        stale_filter = Q(expires_at__lte=now)
        if max_age_days > 0:
            stale_filter |= Q(created_at__lt=now - timedelta(days=max_age_days))
        stale_sessions = StudentSession.objects.filter(stale_filter)

        with transaction.atomic():
            for label, (queryset, values) in plan.items():
                count = queryset.count() if dry_run else queryset.update(**values)
                self.stdout.write(f"{'would wipe' if dry_run else 'wiped'} {count} {label}")
            if dry_run:
                session_count = stale_sessions.count()
            else:
                session_count, _ = stale_sessions.delete()
            self.stdout.write(f"{'would delete' if dry_run else 'deleted'} {session_count} expired student session(s)")

        self.stdout.write(self.style.SUCCESS(
            f"Retention cutoff: orders before {cutoff:%Y-%m-%d} ({months} months); "
            "sessions: expired" + (f" or created more than {max_age_days} days ago." if max_age_days > 0 else ".")
        ))
