from django.core.management.base import BaseCommand

from apps.orders.services import escalate_unaccepted_orders


class Command(BaseCommand):
    help = (
        "One-shot sweep: sends the single missed-order escalation SMS for "
        "every order still 'placed' past ESCALATION_SMS_SECONDS (restaurants "
        "with an alert_phone only). Runs automatically via the background "
        "sweep thread under runserver (see apps/orders/scheduler.py) — this "
        "command is the cron/CronJob entry point for deployments that run "
        "Daphne directly. Safe to run concurrently with the thread: each "
        "order is claimed with a conditional UPDATE, so it's SMS'd at most once."
    )

    def handle(self, *args, **options):
        sent_count = escalate_unaccepted_orders()
        self.stdout.write(self.style.SUCCESS(f"Sent {sent_count} escalation SMS."))
