"""Validation + sanitising of problem-report photos.

The codebase had no reusable upload validator (menu/bundle/restaurant
images are plain ImageFields uploaded by restaurants/admins), so this is
the first one. Rules:

- at most FEEDBACK_PHOTO_MAX_BYTES (default 5 MB), checked before decoding;
- must actually decode as JPEG, PNG or WebP — the client's filename and
  Content-Type are ignored, Pillow sniffs the bytes;
- bounded pixel count (decompression bombs) — FEEDBACK_PHOTO_MAX_PIXELS;
- re-encoded from pixels: EXIF (GPS location of a student's room!), XMP,
  ICC, comments and any trailing payload are dropped. Orientation is
  applied first so the stripped image still shows upright. Downscaled to
  FEEDBACK_PHOTO_MAX_EDGE px on the long edge.
"""

import io

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image, ImageOps, UnidentifiedImageError

ALLOWED_FORMATS = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp"}
CONTENT_TYPES = {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp"}


class PhotoValidationError(ValueError):
    pass


def sanitize_photo(upload):
    """Returns a new in-memory upload with the re-encoded image, or raises
    PhotoValidationError with a user-facing message."""
    max_bytes = settings.FEEDBACK_PHOTO_MAX_BYTES
    if upload.size is None or upload.size > max_bytes:
        raise PhotoValidationError(f"The photo is too large (max {max_bytes // (1024 * 1024)} MB).")

    data = upload.read()
    if len(data) > max_bytes:  # size can lie for streamed uploads
        raise PhotoValidationError(f"The photo is too large (max {max_bytes // (1024 * 1024)} MB).")

    try:
        probe = Image.open(io.BytesIO(data))
        fmt = probe.format
        if fmt not in ALLOWED_FORMATS:
            raise PhotoValidationError("Please upload a JPEG, PNG or WebP photo.")
        width, height = probe.size
        if width * height > settings.FEEDBACK_PHOTO_MAX_PIXELS:
            raise PhotoValidationError("The photo's resolution is too high.")
        probe.verify()  # structural check; the object is unusable afterwards

        image = Image.open(io.BytesIO(data))
        image.load()
    except PhotoValidationError:
        raise
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        raise PhotoValidationError("That file isn't a readable image.")

    image = ImageOps.exif_transpose(image)
    image.thumbnail((settings.FEEDBACK_PHOTO_MAX_EDGE, settings.FEEDBACK_PHOTO_MAX_EDGE))

    if image.mode == "P":
        image = image.convert("RGBA")  # keeps palette transparency before info is dropped
    # Pillow's encoders read some metadata (icc_profile, exif, …) from
    # image.info as well as from save() kwargs — drop all of it.
    image.info = {}

    ext = ALLOWED_FORMATS[fmt]
    out = io.BytesIO()
    if fmt == "JPEG":
        if image.mode not in ("RGB", "L"):
            image = image.convert("RGB")
        image.save(out, format="JPEG", quality=85, optimize=True)
    elif fmt == "PNG":
        if image.mode not in ("RGB", "RGBA", "L", "LA"):
            image = image.convert("RGBA")
        image.save(out, format="PNG", optimize=True)
    else:
        if image.mode not in ("RGB", "RGBA"):
            image = image.convert("RGBA")
        image.save(out, format="WEBP", quality=85)
    return SimpleUploadedFile(f"photo.{ext}", out.getvalue(), content_type=CONTENT_TYPES[ext])
