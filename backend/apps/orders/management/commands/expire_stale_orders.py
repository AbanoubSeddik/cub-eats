from django.core.management.base import BaseCommand

from apps.orders.services import expire_stale_orders


class Command(BaseCommand):
    help = (
        "One-shot sweep: expires every order still 'placed' past "
        "ORDER_EXPIRY_MINUTES. Runs automatically via a background thread "
        "in the server process (see apps/orders/scheduler.py) — this "
        "command exists for manual testing and as the entry point a "
        "cron/CronJob-based deployment would call instead."
    )

    def handle(self, *args, **options):
        expired_count = expire_stale_orders()
        self.stdout.write(self.style.SUCCESS(f"Expired {expired_count} order(s)."))
