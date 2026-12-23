"""Image upload validation + sanitizing (M4).

Every image a restaurant uploads through the dashboard (menu items,
bundles) goes through `sanitize_image_upload`:

1. Size cap (settings.MAX_IMAGE_UPLOAD_BYTES, default 5 MB) — checked on
   the uploaded file's own size before Pillow reads anything.
2. It must really be an image Pillow can decode, in an allowed format
   (JPEG / PNG / WebP) — decided from the decoded content, never from the
   filename or the client's Content-Type. SVG (scriptable XML), HTML, GIF,
   TIFF, … are rejected. Pillow's decompression-bomb guard is promoted to
   a hard error and dimensions are capped.
3. Re-encoded from pixels into a fresh file: EXIF (incl. GPS position —
   phone photos of a restaurant kitchen carry the owner's location),
   XMP/ICC/text chunks and any trailing bytes appended to the file (a
   classic polyglot trick) are all dropped. EXIF orientation is applied
   to the pixels first so photos don't come out sideways. Oversized
   photos are downscaled to MAX_IMAGE_DIMENSION on the long edge.
4. Stored under a random filename with the extension of the *output*
   format, so neither the client's filename nor its extension survives.

The model fields also carry `validate_image_upload` (size + format only) so
the Django admin path rejects bad files too; admin uploads are not
re-encoded (founder-only path — flagged in CLAUDE.md).
"""

import io
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from PIL import Image, ImageOps, UnidentifiedImageError

ALLOWED_FORMATS = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp"}
MAX_IMAGE_DIMENSION = 2048  # long edge after re-encoding (plenty for a menu photo)
MAX_SOURCE_PIXELS = 40_000_000  # ~ 8000x5000; anything larger is rejected outright


def _max_bytes():
    return settings.MAX_IMAGE_UPLOAD_BYTES


def _open_verified(uploaded_file):
    """Returns a freshly opened, fully loaded PIL image (format attribute
    intact) or raises ValidationError."""
    size = getattr(uploaded_file, "size", None)
    if size is None or size > _max_bytes():
        raise ValidationError(f"Image is too large — the maximum is {_max_bytes() // (1024 * 1024)} MB.")
    try:
        # Work on our own in-memory copy (size already capped above): some
        # Pillow decoders close the stream they're given (PNG verify()
        # does), and the upload object must stay usable for the rest of
        # the request (model validators run before validate_image).
        uploaded_file.seek(0)
        data = uploaded_file.read(_max_bytes() + 1)
        uploaded_file.seek(0)
        if len(data) > _max_bytes():
            raise ValidationError(f"Image is too large — the maximum is {_max_bytes() // (1024 * 1024)} MB.")
        with Image.open(io.BytesIO(data)) as probe:
            fmt = probe.format
            width, height = probe.size
            probe.verify()  # structural check (truncated/corrupt files)
        if fmt not in ALLOWED_FORMATS:
            raise ValidationError("Unsupported image format — upload a JPEG, PNG or WebP photo.")
        if width * height > MAX_SOURCE_PIXELS:
            raise ValidationError("Image dimensions are too large.")
        # verify() leaves the image unusable; reopen to actually decode.
        image = Image.open(io.BytesIO(data))
        image.load()
        return image, fmt
    except ValidationError:
        raise
    except (UnidentifiedImageError, Image.DecompressionBombError, Image.DecompressionBombWarning, OSError, SyntaxError, ValueError):
        raise ValidationError("Upload a valid image — the file is not a readable JPEG, PNG or WebP.")


def validate_image_upload(uploaded_file):
    """Model-field validator (size + real allowed format). Raises
    ValidationError; returns None."""
    image, _ = _open_verified(uploaded_file)
    image.close()


def sanitize_image_upload(uploaded_file):
    """Validate, then re-encode without metadata. Returns a ContentFile
    with a random name, ready to assign to an ImageField."""
    image, fmt = _open_verified(uploaded_file)
    try:
        image = ImageOps.exif_transpose(image)  # bake orientation in before EXIF is dropped
        if max(image.size) > MAX_IMAGE_DIMENSION:
            image.thumbnail((MAX_IMAGE_DIMENSION, MAX_IMAGE_DIMENSION))

        out = io.BytesIO()
        if fmt == "JPEG":
            if image.mode not in ("RGB", "L"):
                image = image.convert("RGB")
            image.save(out, format="JPEG", quality=85, optimize=True)
        elif fmt == "PNG":
            if image.mode not in ("RGB", "RGBA", "L", "LA", "P"):
                image = image.convert("RGBA")
            image.save(out, format="PNG", optimize=True)
        else:  # WEBP
            if image.mode not in ("RGB", "RGBA"):
                image = image.convert("RGBA" if "A" in image.mode else "RGB")
            image.save(out, format="WEBP", quality=85)
    finally:
        image.close()
    # Note: no exif=/pnginfo=/icc_profile= passed to save(), so Pillow
    # writes none of the source metadata.
    return ContentFile(out.getvalue(), name=f"{uuid.uuid4().hex}.{ALLOWED_FORMATS[fmt]}")
