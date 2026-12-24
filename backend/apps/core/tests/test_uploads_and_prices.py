"""M4 — image uploads (size/format/EXIF, the >2.5 MB TemporaryUploadedFile
500), and M2 — non-positive prices rejected at serializer + DB level."""

import io
import json
import os
import random
import shutil
import tempfile
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from PIL import Image
from rest_framework.test import APIClient

from apps.orders.tests.helpers import LOCMEM_CACHES, make_menu_item, make_restaurant
from apps.restaurants.models import Bundle, Deal, MenuItem

MEDIA = tempfile.mkdtemp(prefix="cubeats-test-media-")
GPS_IFD = 0x8825


def noise_jpeg(target_bytes, quality=97, with_gps=False):
    """A real JPEG of roughly target_bytes (random noise barely compresses),
    optionally carrying EXIF with a GPS position, like a phone photo."""
    rnd = random.Random(42)
    side = int((target_bytes / 1.6) ** 0.5)
    while True:
        img = Image.frombytes("RGB", (side, side), rnd.randbytes(side * side * 3))
        buf = io.BytesIO()
        kwargs = {}
        if with_gps:
            exif = Image.Exif()
            exif[0x010F] = "PhoneMaker"  # Make
            exif[0x0112] = 1  # Orientation
            exif.get_ifd(GPS_IFD).update({1: "N", 2: (53.0, 10.0, 2.0), 3: "E", 4: (8.0, 39.0, 17.0)})
            kwargs["exif"] = exif.tobytes()
        img.save(buf, format="JPEG", quality=quality, **kwargs)
        data = buf.getvalue()
        if len(data) >= target_bytes * 0.85 or side > 4000:
            return data
        side = int(side * 1.1)


def small_png():
    buf = io.BytesIO()
    Image.new("RGBA", (40, 30), (10, 200, 30, 128)).save(buf, format="PNG")
    return buf.getvalue()


@override_settings(MEDIA_ROOT=MEDIA, CACHES=LOCMEM_CACHES, MAX_IMAGE_UPLOAD_BYTES=5 * 1024 * 1024)
class ImageUploadTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        self.restaurant = make_restaurant()
        self.client = APIClient()
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.restaurant.dashboard_token}")

    def create_item(self, content, name="photo.jpg", content_type="image/jpeg"):
        upload = SimpleUploadedFile(name, content, content_type=content_type)
        return self.client.post("/api/dashboard/menu-items/", {"name": "Doner", "price": "7.50", "image": upload}, format="multipart")

    def test_4mb_phone_photo_is_accepted_and_exif_stripped(self):
        data = noise_jpeg(4 * 1024 * 1024, with_gps=True)
        self.assertGreater(len(data), int(2.5 * 1024 * 1024))  # exercises the TemporaryUploadedFile path (was a 500)
        self.assertLess(len(data), 5 * 1024 * 1024)
        with Image.open(io.BytesIO(data)) as original:
            self.assertTrue(original.getexif().get_ifd(GPS_IFD))  # the fixture really has GPS

        response = self.create_item(data)
        self.assertEqual(response.status_code, 201, response.content)
        item = MenuItem.objects.get(pk=response.data["id"])
        self.assertTrue(item.is_available)  # the multipart checkbox default still holds
        self.assertTrue(item.image.name.endswith(".jpg"))
        self.assertNotIn("photo", item.image.name)  # random server-side name
        with Image.open(item.image.path) as stored:
            self.assertEqual(stored.format, "JPEG")
            exif = stored.getexif()
            self.assertEqual(len(exif), 0)
            self.assertFalse(exif.get_ifd(GPS_IFD))
            self.assertNotIn("exif", stored.info)

    def test_10mb_upload_rejected(self):
        data = noise_jpeg(1024 * 1024) + os.urandom(9 * 1024 * 1024)  # valid JPEG header, 10 MB total
        response = self.create_item(data)
        self.assertEqual(response.status_code, 400)
        self.assertIn("image", response.data)
        self.assertFalse(MenuItem.objects.exists())

    def test_svg_and_html_rejected(self):
        svg = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
        html = b"<html><body><script>alert(document.cookie)</script></body></html>"
        for content, name, ctype in ((svg, "x.svg", "image/svg+xml"), (html, "x.html", "text/html"), (html, "x.jpg", "image/jpeg")):
            response = self.create_item(content, name=name, content_type=ctype)
            self.assertEqual(response.status_code, 400, name)
        self.assertFalse(MenuItem.objects.exists())

    def test_disallowed_real_image_format_rejected(self):
        buf = io.BytesIO()
        Image.new("RGB", (10, 10)).save(buf, format="GIF")
        self.assertEqual(self.create_item(buf.getvalue(), name="x.gif", content_type="image/gif").status_code, 400)

    def test_no_source_metadata_survives_in_any_format(self):
        # Regression: Pillow's PNG encoder falls back to image.info for
        # icc_profile/exif, so metadata used to be copied through for PNG.
        from PIL import PngImagePlugin

        from apps.core.images import sanitize_image_upload

        exif = Image.Exif()
        exif[0x010F] = "CamMaker"
        for fmt in ("PNG", "JPEG", "WEBP"):
            buf = io.BytesIO()
            kwargs = {"icc_profile": b"FAKEICC" * 20, "exif": exif.tobytes()}
            if fmt == "PNG":
                info = PngImagePlugin.PngInfo()
                info.add_text("Comment", "secret-location")
                kwargs["pnginfo"] = info
            Image.new("RGB", (40, 40), "red").save(buf, format=fmt, **kwargs)
            out = Image.open(io.BytesIO(sanitize_image_upload(SimpleUploadedFile("x", buf.getvalue())).read()))
            with self.subTest(fmt=fmt):
                self.assertNotIn("icc_profile", out.info)
                self.assertNotIn("exif", out.info)
                self.assertNotIn("Comment", out.info)
                self.assertEqual(len(out.getexif()), 0)

    def test_png_kept_as_png_with_transparency(self):
        response = self.create_item(small_png(), name="logo.png", content_type="image/png")
        self.assertEqual(response.status_code, 201, response.content)
        item = MenuItem.objects.get(pk=response.data["id"])
        with Image.open(item.image.path) as stored:
            self.assertEqual(stored.format, "PNG")
            self.assertIn("A", stored.mode)

    def test_patch_with_large_photo(self):
        item = make_menu_item(self.restaurant)
        upload = SimpleUploadedFile("p.jpg", noise_jpeg(3 * 1024 * 1024), content_type="image/jpeg")
        response = self.client.patch(f"/api/dashboard/menu-items/{item.pk}/", {"image": upload}, format="multipart")
        self.assertEqual(response.status_code, 200, response.content)

    def test_bundle_create_with_large_photo(self):
        fries = make_menu_item(self.restaurant, name="Fries", price="3.00")
        upload = SimpleUploadedFile("b.jpg", noise_jpeg(3 * 1024 * 1024), content_type="image/jpeg")
        response = self.client.post(
            "/api/dashboard/bundles/",
            {"name": "Combo", "price": "8.00", "items": json.dumps([{"menu_item_id": fries.pk, "quantity": 2}]), "image": upload},
            format="multipart",
        )
        self.assertEqual(response.status_code, 201, response.content)
        bundle = Bundle.objects.get(pk=response.data["id"])
        self.assertEqual(bundle.bundle_items.get().quantity, 2)
        self.assertTrue(bundle.is_available)


@override_settings(CACHES=LOCMEM_CACHES)
class PositivePriceTests(TestCase):
    def setUp(self):
        self.restaurant = make_restaurant()
        self.client = APIClient()
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.restaurant.dashboard_token}")

    def test_menu_item_non_positive_price_rejected(self):
        for price in ("-50.00", "0", "0.00"):
            response = self.client.post("/api/dashboard/menu-items/", {"name": "Bad", "price": price}, format="json")
            self.assertEqual(response.status_code, 400, price)
            self.assertIn("price", response.data)
        item = make_menu_item(self.restaurant)
        response = self.client.patch(f"/api/dashboard/menu-items/{item.pk}/", {"price": "-1"}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.client.post("/api/dashboard/menu-items/", {"name": "Ok", "price": "0.01"}, format="json").status_code, 201)

    def test_bundle_non_positive_price_rejected(self):
        fries = make_menu_item(self.restaurant, name="Fries", price="3.00")
        response = self.client.post(
            "/api/dashboard/bundles/",
            {"name": "Bad", "price": "-5", "items": [{"menu_item_id": fries.pk, "quantity": 1}]},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("price", response.data)

    def test_db_constraints(self):
        item = make_menu_item(self.restaurant)
        with self.assertRaises(IntegrityError), transaction.atomic():
            MenuItem.objects.filter(pk=item.pk).update(price=Decimal("-50.00"))
        with self.assertRaises(IntegrityError), transaction.atomic():
            Bundle.objects.create(restaurant=self.restaurant, name="B", price=Decimal("0"))
        from django.utils import timezone

        now = timezone.now()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Deal.objects.create(restaurant=self.restaurant, title="D", discount_type="flat", discount_value=Decimal("-1"), starts_at=now, ends_at=now)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Deal.objects.create(restaurant=self.restaurant, title="D", discount_type="percentage", discount_value=Decimal("150"), starts_at=now, ends_at=now)
        # A flat deal above 100 EUR-cents-wise is fine (only percentages are capped).
        Deal.objects.create(restaurant=self.restaurant, title="D", discount_type="flat", discount_value=Decimal("150"), starts_at=now, ends_at=now)

    def test_deal_serializer_rules(self):
        from datetime import timedelta

        from django.utils import timezone

        start = timezone.now() + timedelta(days=1)
        base = {"title": "HH", "starts_at": start.isoformat(), "ends_at": (start + timedelta(hours=2)).isoformat()}
        for discount_type, value in (("flat", "0"), ("flat", "-3"), ("percentage", "101")):
            response = self.client.post("/api/dashboard/deals/", {**base, "discount_type": discount_type, "discount_value": value}, format="json")
            self.assertEqual(response.status_code, 400, (discount_type, value))
