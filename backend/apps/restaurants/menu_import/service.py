"""Menu import business logic: rate limit, job lifecycle, sanitizing
Claude's output, duplicate detection and the confirm step.

Nothing reaches the menu without the restaurant's explicit confirm, and
the confirm path creates items through `DashboardMenuItemWriteSerializer`
— the same serializer the normal "Add item" form uses — so every current
and future menu-item validator (e.g. price > 0) applies to imported items
too.
"""

from __future__ import annotations

import logging
import re
import threading
import unicodedata
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.conf import settings
from django.db import close_old_connections, connection, transaction
from django.utils import timezone

from . import claude_client
from .claude_client import ExtractionFailed
from .models import MenuImportJob
from .schema import ALLOWED_FLAGS

logger = logging.getLogger(__name__)

# Every code the dashboard has a localized message for.
ERROR_CODES = {
    "not_configured", "timeout", "service_unavailable", "busy", "refused", "too_long",
    "unreadable", "not_a_menu", "no_items", "interrupted", "internal",
}

NAME_MAX = 150  # MenuItem.name max_length
DESCRIPTION_MAX = 500
CATEGORY_MAX = 80
OPTIONS_MAX = 300
MAX_PRICE = Decimal("9999.99")  # MenuItem.price: max_digits=6, decimal_places=2
CONFIDENCES = ("high", "medium", "low")

# Bounded worker pool: a handful of restaurants importing at once must not
# open unbounded concurrent Claude calls from one process.
_WORKER_SLOTS = threading.BoundedSemaphore(max(1, getattr(settings, "MENU_IMPORT_MAX_CONCURRENT", 3)))


class MenuImportRejected(Exception):
    """Request-level refusal (HTTP status + machine code)."""

    def __init__(self, code: str, status: int):
        super().__init__(code)
        self.code = code
        self.status = status


# --------------------------------------------------------------------------
# Rate limit / concurrency
# --------------------------------------------------------------------------

# Failures where Claude never processed the upload (nothing billed) don't
# use up one of the restaurant's daily imports.
UNBILLED_FAILURE_CODES = ("busy", "service_unavailable", "not_configured")


def imports_used_today(restaurant) -> int:
    """Rolling 24 h, counted from the job table (so it survives restarts
    and is exact across workers) — this is the API-cost cap."""
    since = timezone.now() - timedelta(hours=24)
    return (
        MenuImportJob.objects.filter(restaurant=restaurant, created_at__gte=since)
        .exclude(status=MenuImportJob.Status.FAILED, error_code__in=UNBILLED_FAILURE_CODES)
        .count()
    )


def imports_left_today(restaurant) -> int:
    return max(0, settings.MENU_IMPORT_DAILY_LIMIT - imports_used_today(restaurant))


def expire_stale_jobs(restaurant=None) -> int:
    """A job still `processing` long after its call could have finished
    lost its worker (process restart/deploy). Fail it, so the restaurant
    isn't stuck behind it. Called lazily on every read."""
    cutoff = timezone.now() - timedelta(minutes=settings.MENU_IMPORT_STALE_MINUTES)
    qs = MenuImportJob.objects.filter(status=MenuImportJob.Status.PROCESSING, created_at__lt=cutoff)
    if restaurant is not None:
        qs = qs.filter(restaurant=restaurant)
    return qs.update(status=MenuImportJob.Status.FAILED, error_code="interrupted", finished_at=timezone.now())


# --------------------------------------------------------------------------
# Job lifecycle
# --------------------------------------------------------------------------

def start_import(restaurant, source) -> MenuImportJob:
    """Create the job (claiming one of today's imports) and hand the
    already-validated `source` to a worker."""
    if not claude_client.is_configured():
        raise MenuImportRejected("not_configured", 503)
    expire_stale_jobs(restaurant)
    with transaction.atomic():
        # Row lock on the restaurant serializes concurrent uploads from two
        # tabs, so neither the daily cap nor the one-at-a-time rule can be
        # raced past.
        type(restaurant).objects.select_for_update().get(pk=restaurant.pk)
        if MenuImportJob.objects.filter(restaurant=restaurant, status=MenuImportJob.Status.PROCESSING).exists():
            raise MenuImportRejected("already_running", 409)
        if imports_used_today(restaurant) >= settings.MENU_IMPORT_DAILY_LIMIT:
            raise MenuImportRejected("daily_limit", 429)
        job = MenuImportJob.objects.create(
            restaurant=restaurant,
            source_kind=source.kind,
            file_count=len(source.parts),
            page_count=source.page_count,
        )
    _dispatch(job.pk, source)
    return job


def _dispatch(job_id: int, source) -> None:
    if settings.MENU_IMPORT_RUN_INLINE:
        run_job(job_id, source)
        return
    thread = threading.Thread(target=_run_in_thread, args=(job_id, source), name=f"menu-import-{job_id}", daemon=True)
    thread.start()


def _run_in_thread(job_id: int, source) -> None:
    close_old_connections()
    try:
        with _WORKER_SLOTS:
            run_job(job_id, source)
    finally:
        connection.close()


def run_job(job_id: int, source) -> None:
    """Never raises: every outcome ends as READY or FAILED with a code."""
    job = MenuImportJob.objects.select_related("restaurant").get(pk=job_id)
    log_context = f"job={job.pk} restaurant={job.restaurant_id} kind={job.source_kind} files={job.file_count} pages={job.page_count}"
    updates: dict = {"finished_at": timezone.now()}
    try:
        outcome = claude_client.extract_menu(source, log_context=log_context)
        usage = outcome.usage
        result = sanitize_extraction(outcome.extraction)
        if not outcome.extraction.is_menu:
            updates.update(status=MenuImportJob.Status.FAILED, error_code="not_a_menu")
        elif not result["items"]:
            updates.update(status=MenuImportJob.Status.FAILED, error_code="no_items")
        else:
            updates.update(status=MenuImportJob.Status.READY, result=result, error_code="")
    except ExtractionFailed as exc:
        usage = exc.usage
        updates.update(status=MenuImportJob.Status.FAILED, error_code=exc.code if exc.code in ERROR_CODES else "internal")
    except Exception:  # noqa: BLE001 — a worker must always settle its job
        logger.exception("menu_import %s: unexpected error", log_context)
        usage = {}
        updates.update(status=MenuImportJob.Status.FAILED, error_code="internal")
    finally:
        # Drop our only reference to the upload bytes as early as possible.
        source.parts = []

    updates.update(
        model_used=(usage.get("model") or "")[:80],
        input_tokens=usage.get("input_tokens", 0),
        output_tokens=usage.get("output_tokens", 0),
        request_id=(usage.get("request_id") or "")[:120],
    )
    # Conditional: a job the restaurant discarded meanwhile stays discarded.
    MenuImportJob.objects.filter(pk=job.pk, status=MenuImportJob.Status.PROCESSING).update(**updates)
    logger.info("menu_import %s: finished status=%s code=%s", log_context, updates["status"], updates.get("error_code", ""))


# --------------------------------------------------------------------------
# Sanitizing model output (never trusted)
# --------------------------------------------------------------------------

_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069]")
_WHITESPACE = re.compile(r"\s+")
_PRICE_CHARS = re.compile(r"[^\d.,\-]")


def clean_text(value, max_length: int) -> str | None:
    if value is None:
        return None
    text = _CONTROL_CHARS.sub("", str(value))
    text = _WHITESPACE.sub(" ", text).strip()
    if not text:
        return None
    return text[:max_length].rstrip()


def parse_price(value) -> Decimal | None:
    """'8,50 €' / '8.5' / 'EUR 8.50' -> Decimal('8.50'). None for anything
    unreadable, non-positive or beyond MenuItem.price's range."""
    if value is None:
        return None
    raw = _PRICE_CHARS.sub("", str(value)).strip()
    if not raw or raw.count("-") > 0:
        return None
    if "," in raw and "." in raw:
        # "1.250,00" (German thousands) vs "1,250.00".
        if raw.rfind(",") > raw.rfind("."):
            raw = raw.replace(".", "").replace(",", ".")
        else:
            raw = raw.replace(",", "")
    else:
        raw = raw.replace(",", ".")
    if raw.count(".") > 1:
        return None
    try:
        price = Decimal(raw)
    except InvalidOperation:
        return None
    if not price.is_finite():
        return None
    price = price.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if price <= 0 or price > MAX_PRICE:
        return None
    return price


def sanitize_extraction(extraction) -> dict:
    items = []
    max_items = settings.MENU_IMPORT_MAX_ITEMS
    truncated = False
    for raw in extraction.items:
        if len(items) >= max_items:
            truncated = True
            break
        name = clean_text(raw.name, NAME_MAX)
        if not name:
            continue
        flags = sorted({flag for flag in (raw.flags or []) if flag in ALLOWED_FLAGS})
        price = parse_price(raw.price)
        if price is None and "price_unreadable" not in flags:
            flags.append("price_unreadable")
        confidence = raw.confidence if raw.confidence in CONFIDENCES else "low"
        if price is None:
            confidence = "low"
        items.append({
            "name": name,
            "price": f"{price:.2f}" if price is not None else None,
            "description": clean_text(raw.description, DESCRIPTION_MAX),
            "category": clean_text(raw.category, CATEGORY_MAX),
            "options": clean_text(raw.options, OPTIONS_MAX),
            "confidence": confidence,
            "flags": sorted(flags),
        })
    currency = clean_text(extraction.currency, 8)
    return {"items": items, "truncated": truncated, "currency": currency.upper() if currency else None}


# --------------------------------------------------------------------------
# Duplicates
# --------------------------------------------------------------------------

def normalize_name(name: str) -> str:
    """Casefold, strip accents (ä -> a, but ß -> ss via casefold), drop
    punctuation, collapse spaces. Mirrors normalizeName() in the
    dashboard's lib/menuImport.ts — keep the two in sync."""
    text = unicodedata.normalize("NFKD", (name or "").casefold())
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = re.sub(r"[^\w\s]", " ", text)
    text = text.replace("_", " ")
    return _WHITESPACE.sub(" ", text).strip()


def annotate_duplicates(items: list[dict], restaurant) -> list[dict]:
    existing = {}
    for menu_item in restaurant.menu_items.all().only("id", "name"):
        existing.setdefault(normalize_name(menu_item.name), {"id": menu_item.id, "name": menu_item.name})
    annotated = []
    for item in items:
        annotated.append({**item, "duplicate_of": existing.get(normalize_name(item["name"]))})
    return annotated


# --------------------------------------------------------------------------
# Confirm
# --------------------------------------------------------------------------

def confirm_import(job: MenuImportJob, rows: list[dict], *, make_available: bool, request=None):
    """All-or-nothing: either every reviewed row becomes a MenuItem, or
    none does and the per-row errors come back. Returns (created, errors)."""
    from apps.restaurants.serializers import DashboardMenuItemWriteSerializer

    errors = []
    validated = []
    for index, row in enumerate(rows):
        data = {"name": row.get("name", ""), "price": row.get("price", ""), "is_available": make_available}
        serializer = DashboardMenuItemWriteSerializer(data=data)
        row_errors = {}
        if not serializer.is_valid():
            row_errors = {field: [str(e) for e in errs] for field, errs in serializer.errors.items()}
        else:
            # Defense in depth: price must be > 0 even if the shared
            # serializer doesn't (yet) enforce it.
            if serializer.validated_data["price"] <= 0:
                row_errors["price"] = ["Ensure this value is greater than 0."]
        if row_errors:
            errors.append({"index": index, "errors": row_errors})
        else:
            validated.append(serializer)
    if errors:
        return [], errors

    with transaction.atomic():
        locked = MenuImportJob.objects.select_for_update().get(pk=job.pk)
        if locked.status != MenuImportJob.Status.READY:
            raise MenuImportRejected("not_ready", 409)
        created = [serializer.save(restaurant=job.restaurant) for serializer in validated]
        locked.status = MenuImportJob.Status.CONFIRMED
        locked.confirmed_at = timezone.now()
        locked.created_items_count = len(created)
        locked.save(update_fields=["status", "confirmed_at", "created_items_count"])
    logger.info("menu_import job=%s restaurant=%s: confirmed, created %d items", job.pk, job.restaurant_id, len(created))
    return created, []
