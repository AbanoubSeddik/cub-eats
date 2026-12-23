"""Menu import from photo/PDF — the Claude client is ALWAYS mocked
(`claude_client.make_client` is patched; settings also point the SDK at an
unroutable base URL under `manage.py test`, so an unmocked call can't
reach the real API)."""

import io
import json
import logging
from datetime import timedelta
from types import SimpleNamespace
from unittest import mock

import anthropic
import httpx2
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone
from PIL import Image
from pypdf import PdfWriter
from rest_framework.test import APIClient

from apps.restaurants.models import Driver, MenuItem, Restaurant
from apps.restaurants.menu_import import claude_client
from apps.restaurants.menu_import.models import MenuImportJob
from apps.restaurants.menu_import.service import normalize_name, parse_price
from apps.restaurants.menu_import.uploads import normalize_image

BASE = "/api/dashboard/menu-import/"
CONFIG = BASE + "config/"
SECRET_PROVIDER_TEXT = "INTERNAL-PROVIDER-DETAIL-sk-ant-leak"
CONFIGURED = dict(ANTHROPIC_API_KEY="sk-ant-api03-test-not-real", MENU_IMPORT_RUN_INLINE=True)


def jpeg_bytes(size=(800, 600), color=(200, 30, 30), exif=None):
    buf = io.BytesIO()
    image = Image.new("RGB", size, color)
    kwargs = {"exif": exif} if exif is not None else {}
    image.save(buf, format="JPEG", **kwargs)
    return buf.getvalue()


def png_bytes(size=(400, 300)):
    buf = io.BytesIO()
    Image.new("RGBA", size, (0, 0, 255, 128)).save(buf, format="PNG")
    return buf.getvalue()


def pdf_bytes(pages=2, encrypt=False):
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=595, height=842)
    if encrypt:
        writer.encrypt("secret")
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def upload(name, data, content_type="application/octet-stream"):
    return SimpleUploadedFile(name, data, content_type=content_type)


def item(name, price, confidence="high", flags=None, **extra):
    return {"name": name, "price": price, "description": extra.get("description"), "category": extra.get("category"),
            "options": extra.get("options"), "confidence": confidence, "flags": flags or []}


def fake_response(payload=None, *, stop_reason="end_turn", text=None, model="claude-opus-5-5", iterations=None):
    if text is None:
        text = json.dumps(payload) if payload is not None else ""
    content = [SimpleNamespace(type="text", text=text)] if text else []
    response = SimpleNamespace(
        stop_reason=stop_reason,
        stop_details=SimpleNamespace(category="cyber", explanation=SECRET_PROVIDER_TEXT) if stop_reason == "refusal" else None,
        content=content,
        model=model,
        usage=SimpleNamespace(input_tokens=5123, output_tokens=2048, cache_read_input_tokens=0,
                              cache_creation_input_tokens=0, iterations=iterations),
    )
    response._request_id = "req_test_123"
    return response


MENU = {
    "is_menu": True,
    "currency": "EUR",
    "items": [
        item("Döner Kebab", "6,50 €", category="Döner"),
        item("Pizza Margherita (26 cm)", "8.5", category="Pizza", description="Tomato, mozzarella"),
        item("Pizza Margherita (32 cm)", "10.50", category="Pizza"),
        item("Ayran", None, confidence="medium", flags=["price_unreadable"]),
        item("Lahmacun", "4.00", confidence="low", flags=["name_unclear", "made_up_flag"]),
        item("   ", "3.00"),  # empty name -> dropped
    ],
}


def _request():
    return httpx2.Request("POST", "https://api.anthropic.com/v1/messages")


def status_error(cls, code):
    return cls(SECRET_PROVIDER_TEXT, response=httpx2.Response(code, request=_request()), body={"error": {"message": SECRET_PROVIDER_TEXT}})


class FakeClient:
    def __init__(self, result):
        self.calls = []
        self._result = result
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        if isinstance(self._result, BaseException):
            raise self._result
        return self._result


@override_settings(**CONFIGURED)
class MenuImportTestBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.restaurant = Restaurant.objects.create(name="Campus Kebab")
        cls.other = Restaurant.objects.create(name="Other Pizza")
        MenuItem.objects.create(restaurant=cls.restaurant, name="Doner  kebab!", price="6.00")

    def setUp(self):
        cache.clear()  # upload throttle state

    def client_for(self, restaurant):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {restaurant.dashboard_token}")
        return client

    def run_import(self, result, files=None, restaurant=None):
        fake = FakeClient(result)
        files = files if files is not None else [upload("menu.jpg", jpeg_bytes())]
        with mock.patch.object(claude_client, "make_client", return_value=fake):
            response = self.client_for(restaurant or self.restaurant).post(BASE, {"files": files}, format="multipart")
        return response, fake


class HappyPathTests(MenuImportTestBase):
    def test_images_extracted_sanitized_and_annotated(self):
        response, fake = self.run_import(fake_response(MENU), files=[upload("a.jpg", jpeg_bytes()), upload("b.png", png_bytes())])
        self.assertEqual(response.status_code, 202, response.content)
        self.assertEqual(response.data["status"], "ready")
        items = response.data["items"]
        self.assertEqual([i["name"] for i in items], ["Döner Kebab", "Pizza Margherita (26 cm)", "Pizza Margherita (32 cm)", "Ayran", "Lahmacun"])
        self.assertEqual([i["price"] for i in items], ["6.50", "8.50", "10.50", None, "4.00"])
        # duplicate of the existing "Doner  kebab!" by normalized name
        self.assertEqual(items[0]["duplicate_of"]["name"], "Doner  kebab!")
        self.assertIsNone(items[1]["duplicate_of"])
        # low-confidence + flags pass through; unknown flags dropped; no price -> low
        self.assertEqual(items[3]["confidence"], "low")
        self.assertEqual(items[3]["flags"], ["price_unreadable"])
        self.assertEqual(items[4]["confidence"], "low")
        self.assertEqual(items[4]["flags"], ["name_unclear"])
        self.assertEqual(items[1]["description"], "Tomato, mozzarella")
        self.assertEqual(items[1]["category"], "Pizza")

        job = MenuImportJob.objects.get(pk=response.data["id"])
        self.assertEqual((job.input_tokens, job.output_tokens, job.request_id), (5123, 2048, "req_test_123"))
        self.assertEqual(MenuItem.objects.filter(restaurant=self.restaurant).count(), 1)  # nothing saved yet

    def test_request_shape_follows_api_requirements(self):
        _, fake = self.run_import(fake_response(MENU), files=[upload("a.jpg", jpeg_bytes()), upload("b.webp", png_bytes())])
        call = fake.calls[0]
        self.assertEqual(call["model"], "claude-opus-5-5")
        self.assertEqual(call["betas"], ["server-side-fallback-2026-07-01"])
        self.assertEqual(call["fallbacks"], "default")
        self.assertEqual(call["output_config"]["effort"], "medium")
        self.assertEqual(call["output_config"]["format"]["type"], "json_schema")
        self.assertFalse(call["output_config"]["format"]["schema"]["additionalProperties"])
        self.assertNotIn("thinking", call)
        self.assertIn("strictly as data", call["system"])
        content = call["messages"][0]["content"]
        self.assertEqual([b["type"] for b in content], ["image", "image", "text"])
        self.assertEqual(content[0]["source"]["type"], "base64")
        self.assertEqual(content[0]["source"]["media_type"], "image/jpeg")

    @override_settings(MENU_IMPORT_MODEL="claude-sonnet-5-5", MENU_IMPORT_EFFORT="low")
    def test_model_and_effort_configurable(self):
        _, fake = self.run_import(fake_response(MENU))
        self.assertEqual(fake.calls[0]["model"], "claude-sonnet-5-5")
        self.assertEqual(fake.calls[0]["output_config"]["effort"], "low")

    def test_pdf_document_block_before_text(self):
        response, fake = self.run_import(fake_response(MENU), files=[upload("menu.pdf", pdf_bytes(3))])
        self.assertEqual(response.status_code, 202)
        content = fake.calls[0]["messages"][0]["content"]
        self.assertEqual([b["type"] for b in content], ["document", "text"])
        self.assertEqual(content[0]["source"]["media_type"], "application/pdf")
        self.assertEqual(response.data["page_count"], 3)
        self.assertEqual(response.data["source_kind"], "pdf")

    def test_confirm_creates_items_through_menu_item_validation(self):
        response, _ = self.run_import(fake_response(MENU))
        job_id = response.data["id"]
        rows = [{"name": "Pizza Margherita (32 cm)", "price": "10.50"}, {"name": "Ayran", "price": "2.00"}]
        confirm = self.client_for(self.restaurant).post(f"{BASE}{job_id}/confirm/", {"items": rows, "make_available": False}, format="json")
        self.assertEqual(confirm.status_code, 201, confirm.content)
        self.assertEqual([c["name"] for c in confirm.data["created"]], ["Pizza Margherita (32 cm)", "Ayran"])
        created = MenuItem.objects.filter(restaurant=self.restaurant, name="Ayran").get()
        self.assertEqual(str(created.price), "2.00")
        self.assertFalse(created.is_available)
        job = MenuImportJob.objects.get(pk=job_id)
        self.assertEqual(job.status, "confirmed")
        self.assertEqual(job.created_items_count, 2)
        # Only once.
        again = self.client_for(self.restaurant).post(f"{BASE}{job_id}/confirm/", {"items": rows}, format="json")
        self.assertEqual(again.status_code, 409)
        self.assertEqual(MenuItem.objects.filter(restaurant=self.restaurant, name="Ayran").count(), 1)

    def test_confirm_uses_the_shared_write_serializer(self):
        response, _ = self.run_import(fake_response(MENU))
        from apps.restaurants import serializers as restaurant_serializers

        with mock.patch.object(restaurant_serializers, "DashboardMenuItemWriteSerializer",
                               wraps=restaurant_serializers.DashboardMenuItemWriteSerializer) as spy:
            self.client_for(self.restaurant).post(f"{BASE}{response.data['id']}/confirm/",
                                                  {"items": [{"name": "X", "price": "1.00"}]}, format="json")
        self.assertEqual(spy.call_count, 1)

    def test_confirm_defaults_available(self):
        response, _ = self.run_import(fake_response(MENU))
        self.client_for(self.restaurant).post(f"{BASE}{response.data['id']}/confirm/", {"items": [{"name": "Tea", "price": "1.50"}]}, format="json")
        self.assertTrue(MenuItem.objects.get(restaurant=self.restaurant, name="Tea").is_available)

    def test_invalid_prices_rejected_at_confirm_nothing_created(self):
        response, _ = self.run_import(fake_response(MENU))
        job_id = response.data["id"]
        rows = [
            {"name": "Good", "price": "5.00"},
            {"name": "Negative", "price": "-3.00"},
            {"name": "Zero", "price": "0"},
            {"name": "Words", "price": "abc"},
            {"name": "", "price": "2.00"},
            {"name": "Huge", "price": "123456.00"},
        ]
        confirm = self.client_for(self.restaurant).post(f"{BASE}{job_id}/confirm/", {"items": rows}, format="json")
        self.assertEqual(confirm.status_code, 400)
        self.assertEqual(confirm.data["code"], "invalid_rows")
        bad = {row["index"]: row["errors"] for row in confirm.data["rows"]}
        self.assertEqual(sorted(bad), [1, 2, 3, 4, 5])
        self.assertIn("price", bad[1])
        self.assertIn("price", bad[2])
        self.assertIn("name", bad[4])
        self.assertFalse(MenuItem.objects.filter(restaurant=self.restaurant, name="Good").exists())
        self.assertEqual(MenuImportJob.objects.get(pk=job_id).status, "ready")  # can fix and retry

    def test_confirm_item_cap_and_empty(self):
        response, _ = self.run_import(fake_response(MENU))
        url = f"{BASE}{response.data['id']}/confirm/"
        with override_settings(MENU_IMPORT_MAX_ITEMS=2):
            too_many = self.client_for(self.restaurant).post(url, {"items": [{"name": f"I{n}", "price": "1.00"} for n in range(3)]}, format="json")
        self.assertEqual(too_many.status_code, 400)
        empty = self.client_for(self.restaurant).post(url, {"items": []}, format="json")
        self.assertEqual(empty.status_code, 400)

    def test_discard(self):
        response, _ = self.run_import(fake_response(MENU))
        job_id = response.data["id"]
        self.assertEqual(self.client_for(self.restaurant).delete(f"{BASE}{job_id}/").status_code, 204)
        job = MenuImportJob.objects.get(pk=job_id)
        self.assertEqual(job.status, "discarded")
        self.assertIsNone(job.result)
        confirm = self.client_for(self.restaurant).post(f"{BASE}{job_id}/confirm/", {"items": [{"name": "A", "price": "1.00"}]}, format="json")
        self.assertEqual(confirm.status_code, 409)

    def test_item_cap_truncates(self):
        many = {"is_menu": True, "currency": "EUR", "items": [item(f"Item {n}", "1.00") for n in range(12)]}
        with override_settings(MENU_IMPORT_MAX_ITEMS=10):
            response, _ = self.run_import(fake_response(many))
        self.assertEqual(len(response.data["items"]), 10)
        self.assertTrue(response.data["truncated"])

    def test_fallback_usage_logged_and_served_model_recorded(self):
        iterations = [SimpleNamespace(type="message"), SimpleNamespace(type="fallback_message")]
        with self.assertLogs("apps.restaurants.menu_import", level=logging.INFO) as logs:
            response, _ = self.run_import(fake_response(MENU, model="claude-opus-4-8", iterations=iterations))
        self.assertEqual(response.data["status"], "ready")
        self.assertEqual(MenuImportJob.objects.get(pk=response.data["id"]).model_used, "claude-opus-4-8")
        joined = "\n".join(logs.output)
        self.assertIn("input_tokens=5123", joined)
        self.assertIn("fallback=True", joined)
        # No image data in logs.
        self.assertLess(max(len(line) for line in logs.output), 600)


class FailureTests(MenuImportTestBase):
    def assert_failed(self, response, code):
        self.assertEqual(response.status_code, 202, response.content)
        self.assertEqual(response.data["status"], "failed")
        self.assertEqual(response.data["error_code"], code)
        self.assertIsNone(response.data["items"])
        self.assertNotIn(SECRET_PROVIDER_TEXT, response.content.decode())
        # And the poll endpoint says the same.
        poll = self.client_for(self.restaurant).get(f"{BASE}{response.data['id']}/")
        self.assertEqual(poll.data["error_code"], code)
        self.assertNotIn(SECRET_PROVIDER_TEXT, poll.content.decode())

    def test_refusal(self):
        response, _ = self.run_import(fake_response(stop_reason="refusal", text=""))
        self.assert_failed(response, "refused")

    def test_max_tokens(self):
        response, _ = self.run_import(fake_response(stop_reason="max_tokens", text='{"is_menu": true, "items": [{"na'))
        self.assert_failed(response, "too_long")

    def test_invalid_json(self):
        response, _ = self.run_import(fake_response(text="not json at all"))
        self.assert_failed(response, "unreadable")

    def test_not_a_menu(self):
        response, _ = self.run_import(fake_response({"is_menu": False, "currency": None, "items": []}))
        self.assert_failed(response, "not_a_menu")

    def test_no_items(self):
        response, _ = self.run_import(fake_response({"is_menu": True, "currency": "EUR", "items": [item(" ", "1.00")]}))
        self.assert_failed(response, "no_items")

    def test_api_errors_mapped_to_friendly_codes(self):
        cases = [
            (anthropic.APITimeoutError(request=_request()), "timeout"),
            (anthropic.APIConnectionError(message=SECRET_PROVIDER_TEXT, request=_request()), "service_unavailable"),
            (status_error(anthropic.AuthenticationError, 401), "service_unavailable"),
            (status_error(anthropic.RateLimitError, 429), "busy"),
            (status_error(anthropic.OverloadedError, 529), "busy"),
            (status_error(anthropic.InternalServerError, 500), "service_unavailable"),
            (status_error(anthropic.BadRequestError, 400), "unreadable"),
        ]
        for exc, code in cases:
            with self.subTest(exc=type(exc).__name__):
                MenuImportJob.objects.all().delete()
                with self.assertLogs("apps.restaurants.menu_import", level=logging.INFO):
                    response, _ = self.run_import(exc)
                self.assert_failed(response, code)

    def test_unexpected_exception_is_internal(self):
        with self.assertLogs("apps.restaurants.menu_import", level=logging.ERROR):
            response, _ = self.run_import(RuntimeError(SECRET_PROVIDER_TEXT))
        self.assert_failed(response, "internal")

    def test_stale_processing_job_becomes_interrupted(self):
        job = MenuImportJob.objects.create(restaurant=self.restaurant, source_kind="images", file_count=1)
        MenuImportJob.objects.filter(pk=job.pk).update(created_at=timezone.now() - timedelta(minutes=30))
        poll = self.client_for(self.restaurant).get(f"{BASE}{job.pk}/")
        self.assertEqual((poll.data["status"], poll.data["error_code"]), ("failed", "interrupted"))

    def test_job_discarded_while_processing_stays_discarded(self):
        from apps.restaurants.menu_import import service
        from apps.restaurants.menu_import.uploads import PreparedSource

        job = MenuImportJob.objects.create(restaurant=self.restaurant, source_kind="images", file_count=1)
        MenuImportJob.objects.filter(pk=job.pk).update(status="discarded")
        with mock.patch.object(claude_client, "make_client", return_value=FakeClient(fake_response(MENU))):
            service.run_job(job.pk, PreparedSource(kind="images", parts=[("image/jpeg", jpeg_bytes())], page_count=1))
        self.assertEqual(MenuImportJob.objects.get(pk=job.pk).status, "discarded")


class UploadLimitTests(MenuImportTestBase):
    def assert_rejected(self, files, code):
        fake = FakeClient(fake_response(MENU))
        with mock.patch.object(claude_client, "make_client", return_value=fake):
            response = self.client_for(self.restaurant).post(BASE, {"files": files}, format="multipart")
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(response.data["code"], code)
        self.assertEqual(fake.calls, [])
        self.assertFalse(MenuImportJob.objects.exists())

    def test_no_files(self):
        self.assert_rejected([], "no_files")

    def test_too_many_images(self):
        self.assert_rejected([upload(f"{n}.jpg", jpeg_bytes()) for n in range(6)], "too_many_files")

    def test_five_images_ok(self):
        response, fake = self.run_import(fake_response(MENU), files=[upload(f"{n}.jpg", jpeg_bytes()) for n in range(5)])
        self.assertEqual(response.status_code, 202)
        self.assertEqual(len(fake.calls[0]["messages"][0]["content"]), 6)

    def test_unsupported_image_type(self):
        buf = io.BytesIO()
        Image.new("RGB", (50, 50)).save(buf, format="GIF")
        self.assert_rejected([upload("menu.jpg", buf.getvalue(), "image/jpeg")], "unsupported_type")

    def test_not_an_image_despite_extension(self):
        self.assert_rejected([upload("menu.jpg", b"hello, definitely not a jpeg" * 10, "image/jpeg")], "invalid_file")

    def test_image_over_5mb(self):
        big = jpeg_bytes() + b"\0" * (5 * 1024 * 1024)
        self.assert_rejected([upload("big.jpg", big, "image/jpeg")], "file_too_large")

    def test_pdf_over_10mb(self):
        big = pdf_bytes(1) + b"%" * (10 * 1024 * 1024)
        self.assert_rejected([upload("big.pdf", big, "application/pdf")], "file_too_large")

    def test_pdf_too_many_pages(self):
        self.assert_rejected([upload("menu.pdf", pdf_bytes(21))], "pdf_too_many_pages")

    def test_pdf_twenty_pages_ok(self):
        response, _ = self.run_import(fake_response(MENU), files=[upload("menu.pdf", pdf_bytes(20))])
        self.assertEqual(response.status_code, 202)

    def test_pdf_with_images_or_two_pdfs(self):
        self.assert_rejected([upload("menu.pdf", pdf_bytes(1)), upload("a.jpg", jpeg_bytes())], "pdf_must_be_alone")
        self.assert_rejected([upload("a.pdf", pdf_bytes(1)), upload("b.pdf", pdf_bytes(1))], "pdf_must_be_alone")

    def test_encrypted_pdf(self):
        self.assert_rejected([upload("menu.pdf", pdf_bytes(1, encrypt=True))], "pdf_encrypted")

    def test_corrupt_pdf(self):
        self.assert_rejected([upload("menu.pdf", b"%PDF-1.7\n garbage garbage")], "invalid_file")

    def test_exif_stripped_and_orientation_applied(self):
        exif = Image.Exif()
        exif[0x0112] = 6  # rotate 90° CW on display
        exif[0x010F] = "SecretCam"
        media_type, out = normalize_image(jpeg_bytes(size=(400, 200), exif=exif))
        self.assertEqual(media_type, "image/jpeg")
        with Image.open(io.BytesIO(out)) as result:
            self.assertEqual(result.size, (200, 400))
            self.assertEqual(len(result.getexif()), 0)
        self.assertNotIn(b"SecretCam", out)

    def test_large_image_downscaled_to_claude_limits(self):
        _, out = normalize_image(jpeg_bytes(size=(4000, 3000)))
        with Image.open(io.BytesIO(out)) as result:
            w, h = result.size
        self.assertLessEqual(max(w, h), 2576)
        self.assertLessEqual(-(-w // 28) * -(-h // 28), 4784)


class RateLimitTests(MenuImportTestBase):
    @override_settings(MENU_IMPORT_DAILY_LIMIT=2)
    def test_daily_limit_per_restaurant(self):
        for _ in range(2):
            response, _ = self.run_import(fake_response(MENU))
            self.assertEqual(response.status_code, 202)
        response, fake = self.run_import(fake_response(MENU))
        self.assertEqual(response.status_code, 429)
        self.assertEqual(response.data["code"], "daily_limit")
        self.assertEqual(fake.calls, [])
        config = self.client_for(self.restaurant).get(CONFIG)
        self.assertEqual(config.data["imports_left_today"], 0)
        # Another restaurant has its own budget.
        response, _ = self.run_import(fake_response(MENU), restaurant=self.other)
        self.assertEqual(response.status_code, 202)

    @override_settings(MENU_IMPORT_DAILY_LIMIT=1)
    def test_old_jobs_and_unbilled_failures_dont_count(self):
        old = MenuImportJob.objects.create(restaurant=self.restaurant, source_kind="images", status="confirmed")
        MenuImportJob.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(hours=25))
        with self.assertLogs("apps.restaurants.menu_import", level=logging.WARNING):
            busy, _ = self.run_import(status_error(anthropic.OverloadedError, 529))
        self.assertEqual(busy.data["error_code"], "busy")
        ok, _ = self.run_import(fake_response(MENU))
        self.assertEqual(ok.status_code, 202)
        self.assertEqual(ok.data["status"], "ready")

    def test_one_running_import_at_a_time(self):
        MenuImportJob.objects.create(restaurant=self.restaurant, source_kind="images")
        response, fake = self.run_import(fake_response(MENU))
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data["code"], "already_running")
        self.assertEqual(fake.calls, [])


class IsolationAndAuthTests(MenuImportTestBase):
    def test_other_restaurants_job_is_404(self):
        response, _ = self.run_import(fake_response(MENU), restaurant=self.other)
        job_id = response.data["id"]
        mine = self.client_for(self.restaurant)
        self.assertEqual(mine.get(f"{BASE}{job_id}/").status_code, 404)
        self.assertEqual(mine.post(f"{BASE}{job_id}/confirm/", {"items": [{"name": "A", "price": "1.00"}]}, format="json").status_code, 404)
        self.assertEqual(mine.delete(f"{BASE}{job_id}/").status_code, 404)
        self.assertEqual(MenuImportJob.objects.get(pk=job_id).status, "ready")
        self.assertFalse(MenuItem.objects.filter(name="A").exists())

    def test_duplicates_only_against_own_menu(self):
        MenuItem.objects.create(restaurant=self.other, name="Ayran", price="2.00")
        response, _ = self.run_import(fake_response(MENU))
        ayran = next(i for i in response.data["items"] if i["name"] == "Ayran")
        self.assertIsNone(ayran["duplicate_of"])

    def test_requires_restaurant_token(self):
        anon = APIClient()
        for method, url in (("get", CONFIG), ("post", BASE), ("get", f"{BASE}1/"), ("post", f"{BASE}1/confirm/")):
            self.assertIn(getattr(anon, method)(url).status_code, (401, 403), url)
        driver = Driver.objects.create(restaurant=self.restaurant, name="Dana")
        as_driver = APIClient()
        as_driver.credentials(HTTP_AUTHORIZATION=f"Bearer {driver.token}")
        self.assertIn(as_driver.get(CONFIG).status_code, (401, 403))


class NotConfiguredTests(MenuImportTestBase):
    def test_disabled_without_key(self):
        for key in ("", "sk-ant-placeholder", "  "):
            with self.subTest(key=key), override_settings(ANTHROPIC_API_KEY=key):
                config = self.client_for(self.restaurant).get(CONFIG)
                self.assertEqual(config.status_code, 200)
                self.assertFalse(config.data["enabled"])
                with mock.patch.object(claude_client, "make_client") as make:
                    response = self.client_for(self.restaurant).post(BASE, {"files": [upload("a.jpg", jpeg_bytes())]}, format="multipart")
                self.assertEqual(response.status_code, 503)
                self.assertEqual(response.data["code"], "not_configured")
                make.assert_not_called()
        self.assertFalse(MenuImportJob.objects.exists())

    def test_enabled_config_reports_limits(self):
        config = self.client_for(self.restaurant).get(CONFIG)
        self.assertTrue(config.data["enabled"])
        self.assertEqual(config.data["max_images"], 5)
        self.assertEqual(config.data["max_pdf_pages"], 20)
        self.assertEqual(config.data["imports_left_today"], 10)
        self.assertIsNone(config.data["active_job_id"])


class HelperTests(TestCase):
    def test_parse_price(self):
        cases = {"8,50 €": "8.50", "8.5": "8.50", "EUR 12": "12.00", "1.250,00": "1250.00", "1,250.00": "1250.00",
                 "0": None, "-2.00": None, "abc": None, None: None, "10000.00": None, "1.2.3": None, "NaN": None}
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                result = parse_price(raw)
                self.assertEqual(None if result is None else str(result), expected)

    def test_normalize_name(self):
        self.assertEqual(normalize_name("  Döner-Kebab!! "), "doner kebab")
        self.assertEqual(normalize_name("Straße"), "strasse")
        self.assertEqual(normalize_name("Pizza  (32 cm)"), "pizza 32 cm")
