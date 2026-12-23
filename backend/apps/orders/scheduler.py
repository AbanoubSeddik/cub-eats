"""Order-expiry background sweep — the project's first background task
system. Deliberately NOT Celery + Celery Beat.

Why not Celery: the actual workload is one idempotent periodic query
("find placed orders older than N minutes, expire each") — Celery + Beat
would mean two new long-lived processes (worker, beat scheduler), a new
dependency, and its own operational surface (queues, retries, monitoring)
for a job that touches nothing Celery is actually good at (no fan-out, no
long-running tasks, no need for a distributed queue across multiple
workers). That's exactly the kind of infrastructure this project has
consistently deferred elsewhere (Stripe Connect, driver dispatch, a real
admin panel) in favor of the simplest thing that actually works at MVP
scale.

Why a daemon thread instead of just documenting a cron entry: this project
already runs as a single long-lived `manage.py runserver` process (Daphne,
per CLAUDE.md) — a thread started alongside it needs zero new
infrastructure, zero new deployment steps, and works identically in local
dev and in the current docker-compose setup with no changes to it. The
underlying sweep is also exposed as a standalone management command
(expire_stale_orders) below, so a real production deployment that runs
Daphne directly (bypassing manage.py runserver, where this thread's start
guard doesn't fire — see start_expiry_sweep_thread) can instead invoke that
command from cron/a Kubernetes CronJob without any code changes; the two
paths share the exact same expire_stale_orders() service function.
"""

import logging
import os
import sys
import threading
import time

from django.conf import settings
from django.db import close_old_connections

logger = logging.getLogger(__name__)


def run_sweeps_once():
    """One pass of every periodic order job, each isolated from the other:
    missed-order escalation SMS first (see services.escalate_unaccepted_
    orders — it only acts on still-`placed` orders, so running it before
    expiry means an order crossing both thresholds in the same tick still
    gets its SMS before it expires), then expiry. A failure in one is logged
    and never skips the other — e.g. a Twilio-side exception can never stop
    stale orders from expiring (and refunding)."""
    from . import services

    try:
        sms_count = services.escalate_unaccepted_orders()
        if sms_count:
            logger.info("Escalation sweep: sent %s SMS alert(s)", sms_count)
    except Exception:
        logger.exception("Escalation sweep failed")

    try:
        expired_count = services.expire_stale_orders()
        if expired_count:
            logger.info("Order-expiry sweep: expired %s order(s)", expired_count)
    except Exception:
        # A single bad sweep (e.g. a transient DB hiccup) must never
        # kill the loop — there's no supervisor to restart a dead
        # thread inside a running process.
        logger.exception("Order-expiry sweep failed")

    # Idle group orders (apps.groups) ride on the same thread rather than a
    # second one — same "one idempotent periodic query" workload. Separate
    # try so a failure in one sweep never skips the others. Local import:
    # apps.groups depends on this app, not the other way round.
    try:
        from apps.groups.services import expire_idle_groups

        expired_groups = expire_idle_groups()
        if expired_groups:
            logger.info("Group-order sweep: expired %s idle group(s)", expired_groups)
    except Exception:
        logger.exception("Group-order idle sweep failed")

    _run_payment_sweep()


def _run_payment_sweep():
    # Abandoned Stripe authorizations (authorized, never became an order).
    # Separate try, same isolation rule as the sweeps above.
    try:
        from apps.payments.checkout import release_abandoned_authorizations

        released = release_abandoned_authorizations()
        if released:
            logger.info("Payment sweep: released %s abandoned authorization(s)", released)
    except Exception:
        logger.exception("Abandoned-authorization sweep failed")


def _sweep_loop():
    while True:
        time.sleep(settings.ORDER_EXPIRY_SWEEP_INTERVAL_SECONDS)
        try:
            run_sweeps_once()
        finally:
            # This thread holds its DB connection open indefinitely
            # otherwise (Django's per-thread connection model assumes a
            # request/response cycle closes it) — close it between
            # iterations so a long-idle connection can't go stale.
            close_old_connections()


def start_expiry_sweep_thread():
    """Starts the sweep loop exactly once, only in the process that's
    actually serving requests.

    Two guards, both needed:
    - "runserver" in sys.argv: AppConfig.ready() fires for *every*
      manage.py invocation (migrate, makemigrations, seed_locations, shell,
      tests, ...) — without this, every one of those would also spin up a
      sweep thread that then just sits there.
    - RUN_MAIN == "true" (or --noreload): runserver's autoreloader runs
      Django app loading in two processes — a watcher parent and the
      actual reloaded child that serves requests. Django sets RUN_MAIN on
      the child only. Without this, dev would start two sweep threads,
      one in a process that never serves anything.

    Known gap, not silently swallowed: a production deployment that runs
    Daphne directly (`daphne config.asgi:application`, bypassing
    manage.py runserver) won't have "runserver" in sys.argv, so this won't
    start there. That's the scenario the standalone management command
    above exists for — a cron/CronJob entry calling it instead.
    """
    is_runserver = "runserver" in sys.argv
    is_real_process = os.environ.get("RUN_MAIN") == "true" or "--noreload" in sys.argv
    if not (is_runserver and is_real_process):
        return

    thread = threading.Thread(target=_sweep_loop, name="order-expiry-sweep", daemon=True)
    thread.start()
    logger.info(
        "Order-expiry sweep thread started (every %ss, expiring placed orders older than %sm)",
        settings.ORDER_EXPIRY_SWEEP_INTERVAL_SECONDS, settings.ORDER_EXPIRY_MINUTES,
    )
