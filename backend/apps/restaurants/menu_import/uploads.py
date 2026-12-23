"""Validation + normalization of the uploaded menu photos / PDF.

Everything here treats the upload as hostile: the client's filename and
Content-Type are ignored, the real format is sniffed from the bytes
(Pillow for images, the `%PDF-` header + pypdf for PDFs), and the limits
are enforced server-side whatever the dashboard pre-checked.

Images are re-encoded before they're sent to Claude:
  * EXIF orientation is applied (phone photos of a menu are very often
    stored sideways with a rotate flag; Claude sees raw pixels),
  * all metadata (EXIF/GPS) is dropped — it's not needed and not ours,
  * the image is scaled down to the largest size Claude would actually
    process (2576 px long edge / ~4784 visual tokens for Claude Opus 5.5's
    high-resolution vision tier, see the claude-api skill's
    vision-coordinates doc) — Claude downscales anything bigger itself, so
    this loses no fidelity, and it keeps 5 × 5 MB uploads well under the
    API's 32 MB request limit once base64-encoded.
"""

from __future__ import annotations

import io
import math
from dataclasses import dataclass

from django.conf import settings
from PIL import Image, ImageOps, UnidentifiedImageError

# Pillow format name -> media type Claude accepts. Exactly the three the
# feature promises; GIF/HEIC/etc. are rejected rather than converted.
ALLOWED_IMAGE_FORMATS = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}

MB = 1024 * 1024

# Claude Opus 5.5's high-resolution vision limits (claude-api skill,
# shared/vision-coordinates.md). A little headroom under the token cap.
MAX_LONG_EDGE_PX = 2576
MAX_VISUAL_TOKENS = 4700
# Refuse absurd pixel counts before decoding (decompression bombs). 60 MP
# is far beyond any phone camera.
MAX_SOURCE_PIXELS = 60_000_000


class UploadRejected(Exception):
    """`code` is a stable machine code the dashboard localizes."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass
class PreparedSource:
    kind: str  # "images" | "pdf"
    # [(media_type, raw bytes)] — images already normalized; one PDF.
    parts: list[tuple[str, bytes]]
    page_count: int


def limits() -> dict:
    return {
        "max_images": settings.MENU_IMPORT_MAX_IMAGES,
        "max_image_mb": settings.MENU_IMPORT_MAX_IMAGE_MB,
        "max_pdf_mb": settings.MENU_IMPORT_MAX_PDF_MB,
        "max_pdf_pages": settings.MENU_IMPORT_MAX_PDF_PAGES,
    }


def _read(upload) -> bytes:
    upload.seek(0)
    return upload.read()


def _fit_for_claude(width: int, height: int) -> tuple[int, int]:
    scale = min(1.0, MAX_LONG_EDGE_PX / max(width, height))
    # ceil(w/28) * ceil(h/28) visual tokens; solve for the area scale.
    tokens = math.ceil(width * scale / 28) * math.ceil(height * scale / 28)
    if tokens > MAX_VISUAL_TOKENS:
        scale *= math.sqrt(MAX_VISUAL_TOKENS / tokens) * 0.99
    return max(1, int(width * scale)), max(1, int(height * scale))


def normalize_image(data: bytes) -> tuple[str, bytes]:
    """Sniff, verify, orient, strip metadata, downscale. Returns
    (media_type, bytes) — always JPEG out (smallest for photos of paper;
    PNG/WebP in are re-encoded too so no metadata chunk survives)."""
    try:
        with Image.open(io.BytesIO(data)) as probe:
            fmt = probe.format
            width, height = probe.size
            probe.verify()
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError, SyntaxError):
        raise UploadRejected("invalid_file")
    if fmt not in ALLOWED_IMAGE_FORMATS:
        raise UploadRejected("unsupported_type")
    if width * height > MAX_SOURCE_PIXELS:
        raise UploadRejected("image_too_large")
    try:
        with Image.open(io.BytesIO(data)) as image:
            image = ImageOps.exif_transpose(image)
            if image.mode not in ("RGB", "L"):
                # Flatten transparency onto white (a transparent PNG would
                # otherwise turn black in JPEG).
                background = Image.new("RGB", image.size, (255, 255, 255))
                rgba = image.convert("RGBA")
                background.paste(rgba, mask=rgba.split()[-1])
                image = background
            target = _fit_for_claude(*image.size)
            if target != image.size:
                image = image.resize(target, Image.Resampling.LANCZOS)
            out = io.BytesIO()
            # No exif=/icc_profile= passed -> no metadata written.
            image.convert("RGB").save(out, format="JPEG", quality=88, optimize=True)
    except (OSError, ValueError, Image.DecompressionBombError):
        raise UploadRejected("invalid_file")
    return "image/jpeg", out.getvalue()


def count_pdf_pages(data: bytes) -> int:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise UploadRejected("pdf_encrypted")
        return len(reader.pages)
    except UploadRejected:
        raise
    except (PdfReadError, ValueError, KeyError, TypeError, OSError, RecursionError, AttributeError):
        raise UploadRejected("invalid_file")


def prepare_uploads(files) -> PreparedSource:
    """`files` = the request's uploaded files under the `files` key."""
    files = list(files)
    if not files:
        raise UploadRejected("no_files")

    max_images = settings.MENU_IMPORT_MAX_IMAGES
    max_image_bytes = settings.MENU_IMPORT_MAX_IMAGE_MB * MB
    max_pdf_bytes = settings.MENU_IMPORT_MAX_PDF_MB * MB

    # Reject oversize files before reading them into memory at all.
    raws = []
    for upload in files:
        if upload.size > max(max_image_bytes, max_pdf_bytes):
            raise UploadRejected("file_too_large")
        raws.append(_read(upload))

    is_pdf = [raw[:5] == b"%PDF-" for raw in raws]
    if any(is_pdf):
        if len(raws) != 1:
            # One PDF on its own, never mixed with photos or a second PDF.
            raise UploadRejected("pdf_must_be_alone")
        raw = raws[0]
        if len(raw) > max_pdf_bytes:
            raise UploadRejected("file_too_large")
        pages = count_pdf_pages(raw)
        if pages < 1:
            raise UploadRejected("invalid_file")
        if pages > settings.MENU_IMPORT_MAX_PDF_PAGES:
            raise UploadRejected("pdf_too_many_pages")
        return PreparedSource(kind="pdf", parts=[("application/pdf", raw)], page_count=pages)

    if len(raws) > max_images:
        raise UploadRejected("too_many_files")
    parts = []
    for raw in raws:
        if len(raw) > max_image_bytes:
            raise UploadRejected("file_too_large")
        parts.append(normalize_image(raw))
    return PreparedSource(kind="images", parts=parts, page_count=len(parts))
