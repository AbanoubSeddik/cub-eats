from django.db import models

from apps.restaurants.models import Restaurant


class MenuImportJob(models.Model):
    """One "read this paper menu" request.

    A job, not a synchronous request: a 60-item menu at the configured
    effort takes Claude one to a few minutes to transcribe, which is longer
    than a request cycle should be held open (proxy/browser timeouts, a
    tablet going to sleep mid-request). The view stores the job, a
    background thread does the Claude call, the dashboard polls.

    The uploaded photos/PDF are deliberately NOT stored — they're handed
    to the worker thread in memory and dropped afterwards. Only the
    extracted draft (`result`) and metadata survive. Nothing in `result`
    is a menu item yet: items are only created by the explicit confirm
    step, through the normal menu-item write serializer.
    """

    class Status(models.TextChoices):
        PROCESSING = "processing", "Processing"
        READY = "ready", "Ready for review"
        FAILED = "failed", "Failed"
        CONFIRMED = "confirmed", "Confirmed"
        DISCARDED = "discarded", "Discarded"

    class SourceKind(models.TextChoices):
        IMAGES = "images", "Images"
        PDF = "pdf", "PDF"

    restaurant = models.ForeignKey(Restaurant, on_delete=models.CASCADE, related_name="menu_import_jobs")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PROCESSING)
    source_kind = models.CharField(max_length=10, choices=SourceKind.choices)
    file_count = models.PositiveSmallIntegerField(default=0)
    page_count = models.PositiveSmallIntegerField(default=0)
    # A short machine code (see service.ERROR_CODES), never provider error
    # text — the dashboard maps it to a localized, friendly message.
    error_code = models.CharField(max_length=40, blank=True, default="")
    # Sanitized draft: {"items": [...], "truncated": bool, "currency": ...}.
    result = models.JSONField(null=True, blank=True)
    # Cost visibility (no image data, no prompt text).
    model_used = models.CharField(max_length=80, blank=True, default="")
    input_tokens = models.PositiveIntegerField(default=0)
    output_tokens = models.PositiveIntegerField(default=0)
    request_id = models.CharField(max_length=120, blank=True, default="")
    created_items_count = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["restaurant", "created_at"])]

    def __str__(self):
        return f"Menu import #{self.pk} ({self.restaurant.name}, {self.status})"
