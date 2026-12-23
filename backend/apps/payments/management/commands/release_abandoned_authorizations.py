from django.core.management.base import BaseCommand

from apps.payments.checkout import release_abandoned_authorizations


class Command(BaseCommand):
    help = "Release Stripe authorizations that never became an order (for cron when not running under runserver)."

    def handle(self, *args, **options):
        released = release_abandoned_authorizations()
        self.stdout.write(f"Released {released} abandoned authorization(s).")
