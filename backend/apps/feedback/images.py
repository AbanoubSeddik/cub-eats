"""Problem-report photos: the shared sanitizer (apps/core/images.py —
real JPEG/PNG/WebP only, size and pixel caps, re-encoded so EXIF/GPS and
all other metadata are dropped) with the FEEDBACK_PHOTO_* limits.
"""

from django.conf import settings
from django.core.exceptions import ValidationError

from apps.core.images import ALLOWED_FORMATS, sanitize_image_upload

CONTENT_TYPES = {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp"}
assert set(CONTENT_TYPES) == set(ALLOWED_FORMATS.values())


class PhotoValidationError(ValueError):
    pass


def sanitize_photo(upload):
    """Returns a ContentFile with the re-encoded photo (random name), or
    raises PhotoValidationError with a user-facing message."""
    try:
        return sanitize_image_upload(
            upload,
            max_bytes=settings.FEEDBACK_PHOTO_MAX_BYTES,
            max_pixels=settings.FEEDBACK_PHOTO_MAX_PIXELS,
            max_edge=settings.FEEDBACK_PHOTO_MAX_EDGE,
        )
    except ValidationError as exc:
        raise PhotoValidationError(exc.messages[0]) from None
