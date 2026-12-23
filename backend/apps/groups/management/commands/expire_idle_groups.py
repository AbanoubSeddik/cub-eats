from django.core.management.base import BaseCommand

from apps.groups.services import expire_idle_groups


class Command(BaseCommand):
    help = (
        "One-shot sweep: expires open/locked group orders idle for longer than "
        "GROUP_IDLE_EXPIRY_MINUTES. Also runs in the order-expiry background "
        "thread (apps/orders/scheduler.py); this is the cron entry point."
    )

    def handle(self, *args, **options):
        self.stdout.write(self.style.SUCCESS(f"Expired {expire_idle_groups()} group order(s)."))
