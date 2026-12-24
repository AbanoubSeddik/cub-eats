"""Long-running sweeper for deployments that serve with Daphne directly.

Under `manage.py runserver` the sweeps run on a background thread (see
apps/orders/scheduler.py). Daphne never starts that thread, so production
runs this command as its own container instead:

- every ORDER_EXPIRY_SWEEP_INTERVAL_SECONDS: `run_sweeps_once()` (escalation
  SMS, order expiry, idle groups, abandoned payment authorizations);
- once every 24 h (and once at start): `purge_old_personal_data`.

Every job is already idempotent and race-safe (row locks / conditional
updates), so a restart or a second copy running briefly during a deploy is
harmless. SIGTERM (docker stop) ends the loop between passes.
"""

import logging
import signal
import time

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import close_old_connections

from apps.orders.scheduler import run_sweeps_once

logger = logging.getLogger(__name__)

PURGE_INTERVAL_SECONDS = 24 * 60 * 60


class Command(BaseCommand):
    help = "Run the periodic order/payment/group sweeps forever (production sweeper process)."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="Run one pass of everything and exit.")

    def handle(self, *args, **options):
        stopping = False

        def stop(signum, frame):
            nonlocal stopping
            stopping = True

        signal.signal(signal.SIGTERM, stop)
        signal.signal(signal.SIGINT, stop)

        interval = settings.ORDER_EXPIRY_SWEEP_INTERVAL_SECONDS
        last_purge = None
        logger.info("Sweeper started (interval %ss)", interval)
        while not stopping:
            try:
                run_sweeps_once()
                if last_purge is None or time.monotonic() - last_purge >= PURGE_INTERVAL_SECONDS:
                    try:
                        call_command("purge_old_personal_data")
                    except Exception:
                        logger.exception("Personal-data purge failed")
                    last_purge = time.monotonic()
            finally:
                close_old_connections()
            if options["once"]:
                return
            # Sleep in short steps so SIGTERM stops us within a second.
            deadline = time.monotonic() + interval
            while not stopping and time.monotonic() < deadline:
                time.sleep(1)
        logger.info("Sweeper stopped")
