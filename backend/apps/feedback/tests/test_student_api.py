"""Student-facing rating + problem-report API: authz, windows, one-per-order,
validation bounds, photo sanitising, throttles."""

import io
import json
from datetime import timedelta
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from apps.groups.models import GroupOrder
from apps.orders.models import OrderStatus
from apps.orders.tests.helpers import auth, make_student

from ..throttling import ProblemReportThrottle, RatingThrottle
from ..models import OrderRating, ProblemReport, ProblemStatus
from .helpers import FeedbackTestBase, image_bytes


class RatingTests(FeedbackTestBase):
    def rate(self, order, token=None, **body):
        body.setdefault("value", "up")
        headers = auth(token) if token else {}
        return self.client.put(reverse("order-rating", args=[order.id]), body, format="json", **headers)

    def test_owner_rates_delivered_order(self):
        order = self.order()
        response = self.rate(order, self.token, value="up", tags=["fast", "tasty", "fast"], comment="  great  ")
        self.assertEqual(response.status_code, 201, response.data)
        rating = OrderRating.objects.get()
        self.assertEqual((rating.value, rating.tags, rating.comment), ("up", ["fast", "tasty"], "great"))

    def test_unauthenticated_401_and_bad_token_401(self):
        order = self.order()
        self.assertEqual(self.rate(order).status_code, 401)
        self.assertEqual(self.rate(order, "not-a-token").status_code, 401)
        self.assertEqual(self.client.get(reverse("order-feedback", args=[order.id])).status_code, 401)

    def test_other_student_gets_404(self):
        order = self.order()
        self.assertEqual(self.rate(order, self.other_token).status_code, 404)
        self.assertEqual(self.client.get(reverse("order-feedback", args=[order.id]), **auth(self.other_token)).status_code, 404)
        self.assertEqual(self.client.put(reverse("order-rating", args=[999999]), {"value": "up"}, format="json", **auth(self.token)).status_code, 404)

    def test_restaurant_token_is_not_a_student(self):
        order = self.order()
        response = self.client.put(reverse("order-rating", args=[order.id]), {"value": "up"}, format="json", **self.dash)
        self.assertEqual(response.status_code, 401)

    def test_group_member_may_rate_separately(self):
        order = self.order()
        member, member_token = make_student("Sam")
        group = GroupOrder.objects.create(host=self.student, restaurant=self.restaurant, drop_point=self.drop_point, order=order)
        group.members.create(student=self.student, position=1)
        group.members.create(student=member, position=2)
        self.assertEqual(self.rate(order, member_token, value="down", tags=["cold"]).status_code, 201)
        self.assertEqual(self.rate(order, self.token, value="up").status_code, 201)
        self.assertEqual(OrderRating.objects.filter(order=order).count(), 2)
        self.assertEqual(self.rate(order, self.other_token).status_code, 404)

    def test_not_delivered_conflict(self):
        for status in (OrderStatus.PLACED, OrderStatus.CONFIRMED, OrderStatus.OUT_FOR_DELIVERY, OrderStatus.REFUSED):
            order = self.order(status=status)
            response = self.rate(order, self.token)
            self.assertEqual(response.status_code, 409)
            self.assertEqual(response.data["code"], "not_delivered")

    def test_one_rating_per_order_editable_24h_then_locked(self):
        order = self.order()
        self.assertEqual(self.rate(order, self.token, value="up").status_code, 201)
        edit = self.rate(order, self.token, value="down", tags=["late"], comment="actually late")
        self.assertEqual(edit.status_code, 200)
        self.assertEqual(OrderRating.objects.count(), 1)
        OrderRating.objects.update(created_at=timezone.now() - timedelta(hours=25))
        locked = self.rate(order, self.token, value="up")
        self.assertEqual(locked.status_code, 409)
        self.assertEqual(locked.data["code"], "rating_locked")
        self.assertEqual(OrderRating.objects.get().value, "down")

    def test_rating_window_after_delivery(self):
        old = self.order(delivered_ago=timedelta(days=8))
        response = self.rate(old, self.token)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data["code"], "rating_window_closed")

    def test_validation_bounds(self):
        order = self.order()
        self.assertEqual(self.rate(order, self.token, value="meh").status_code, 400)
        self.assertEqual(self.rate(order, self.token, value="up", tags=["cold"]).status_code, 400)  # 👎 tag on 👍
        self.assertEqual(self.rate(order, self.token, value="down", tags=["tasty"]).status_code, 400)
        self.assertEqual(self.rate(order, self.token, comment="x" * 301).status_code, 400)
        self.assertEqual(self.rate(order, self.token, tags=["fast"] * 9).status_code, 400)
        self.assertEqual(self.rate(order, self.token, comment="x" * 300).status_code, 201)

    def test_rating_throttle(self):
        order = self.order()
        with mock.patch.object(RatingThrottle, "THROTTLE_RATES", {"feedback_rating": "3/hour"}):
            codes = [self.rate(order, self.token).status_code for _ in range(4)]
        self.assertEqual(codes, [201, 200, 200, 429])


class FeedbackStateTests(FeedbackTestBase):
    def test_state_endpoint(self):
        order = self.order()
        data = self.client.get(reverse("order-feedback", args=[order.id]), **auth(self.token)).data
        self.assertTrue(data["can_rate"])
        self.assertTrue(data["report"]["can_report"])
        self.assertEqual(len(data["report"]["allowed_categories"]), 6)
        self.assertEqual([line["name"] for line in data["lines"]], ["Falafel Wrap", "Fries"])
        self.assertIn("fast", [t["key"] for t in data["tags"]["up"]])

    def test_mine_lists_only_own(self):
        order = self.order()
        OrderRating.objects.create(order=order, student=self.student, value="up")
        other_order = self.order()
        OrderRating.objects.create(order=other_order, student=self.other, value="down")
        data = self.client.get(reverse("feedback-mine"), **auth(self.token)).data
        self.assertEqual(list(data.keys()), [str(order.id)])
        self.assertEqual(self.client.get(reverse("feedback-mine")).status_code, 401)


class ProblemReportTests(FeedbackTestBase):
    def report(self, order, token=None, multipart=False, **body):
        body.setdefault("category", "cold_damaged")
        headers = auth(token) if token else {}
        if multipart:
            if "items" in body:
                body["items"] = json.dumps(body["items"])
            return self.client.post(reverse("order-problem-report", args=[order.id]), body, format="multipart", **headers)
        return self.client.post(reverse("order-problem-report", args=[order.id]), body, format="json", **headers)

    def test_authz(self):
        order = self.order()
        self.assertEqual(self.report(order).status_code, 401)
        self.assertEqual(self.report(order, self.other_token).status_code, 404)
        self.assertEqual(self.report(order, self.token).status_code, 201)

    def test_window_48h_after_delivery(self):
        self.assertEqual(self.report(self.order(delivered_ago=timedelta(hours=47)), self.token).status_code, 201)
        late = self.report(self.order(delivered_ago=timedelta(hours=49)), self.token)
        self.assertEqual(late.status_code, 409)
        self.assertEqual(late.data["code"], "report_window_closed")

    @override_settings(FEEDBACK_REPORT_WINDOW_HOURS=2)
    def test_window_configurable(self):
        self.assertEqual(self.report(self.order(delivered_ago=timedelta(hours=3)), self.token).status_code, 409)

    def test_never_arrived_on_out_for_delivery(self):
        fresh = self.order(status=OrderStatus.OUT_FOR_DELIVERY, out_ago=timedelta(minutes=10))
        self.assertEqual(self.report(fresh, self.token, category="never_arrived").status_code, 409)
        stale = self.order(status=OrderStatus.OUT_FOR_DELIVERY, out_ago=timedelta(minutes=50))
        wrong = self.report(stale, self.token, category="cold_damaged")
        self.assertEqual(wrong.status_code, 400)
        self.assertEqual(wrong.data["code"], "category_not_allowed")
        self.assertEqual(self.report(stale, self.token, category="never_arrived").status_code, 201)

    def test_placed_or_refused_cannot_report(self):
        for status in (OrderStatus.PLACED, OrderStatus.CONFIRMED, OrderStatus.REFUSED, OrderStatus.CANCELLED):
            self.assertEqual(self.report(self.order(status=status), self.token).status_code, 409)

    def test_one_open_report_per_order_and_total_cap(self):
        order = self.order()
        self.assertEqual(self.report(order, self.token).status_code, 201)
        again = self.report(order, self.token)
        self.assertEqual(again.status_code, 409)
        self.assertEqual(again.data["code"], "report_already_open")
        ProblemReport.objects.update(status=ProblemStatus.REJECTED)
        self.assertEqual(self.report(order, self.token).status_code, 201)  # 2nd after closure
        ProblemReport.objects.update(status=ProblemStatus.REJECTED)
        self.assertEqual(self.report(order, self.token).data["code"], "report_limit_order")

    def test_open_reports_per_student_limit(self):
        self.assertEqual(self.report(self.order(), self.token).status_code, 201)
        self.assertEqual(self.report(self.order(), self.token).status_code, 201)
        third = self.report(self.order(), self.token)
        self.assertEqual(third.status_code, 429)
        self.assertEqual(third.data["code"], "report_limit_student")

    def test_missing_items_lines(self):
        order = self.order()
        wrap, fries = order.items.order_by("id")
        self.assertEqual(self.report(order, self.token, category="missing_items").data["code"], "items_required")
        too_many = self.report(order, self.token, category="missing_items", items=[{"order_item_id": wrap.id, "quantity": 3}])
        self.assertEqual(too_many.data["code"], "invalid_quantity")
        other_order = self.order()
        foreign = self.report(order, self.token, category="missing_items",
                              items=[{"order_item_id": other_order.items.first().id, "quantity": 1}])
        self.assertEqual(foreign.data["code"], "invalid_item")
        dup = self.report(order, self.token, category="missing_items",
                          items=[{"order_item_id": wrap.id, "quantity": 1}, {"order_item_id": wrap.id, "quantity": 1}])
        self.assertEqual(dup.data["code"], "invalid_item")
        not_allowed = self.report(order, self.token, category="other", items=[{"order_item_id": wrap.id, "quantity": 1}])
        self.assertEqual(not_allowed.data["code"], "items_not_allowed")
        ok = self.report(order, self.token, multipart=True, category="missing_items",
                         items=[{"order_item_id": wrap.id, "quantity": 2}, {"order_item_id": fries.id, "quantity": 1}])
        self.assertEqual(ok.status_code, 201, ok.data)
        self.assertEqual([(i["name"], i["quantity"]) for i in ok.data["items"]], [("Falafel Wrap", 2), ("Fries", 1)])

    def test_description_bound(self):
        order = self.order()
        self.assertEqual(self.report(order, self.token, description="x" * 1001).status_code, 400)
        self.assertEqual(self.report(order, self.token, category="bogus").status_code, 400)
        self.assertEqual(self.report(order, self.token, description="x" * 1000).status_code, 201)

    def test_group_member_can_report_and_sees_others_open(self):
        order = self.order()
        member, member_token = make_student("Sam")
        group = GroupOrder.objects.create(host=self.student, restaurant=self.restaurant, drop_point=self.drop_point, order=order)
        group.members.create(student=self.student, position=1)
        group.members.create(student=member, position=2)
        self.assertEqual(self.report(order, member_token, description="my falafel was missing").status_code, 201)
        state = self.client.get(reverse("order-feedback", args=[order.id]), **auth(self.token)).data
        self.assertTrue(state["report"]["other_member_report_open"])
        self.assertEqual(state["reports"], [])  # the member's description isn't shown to the host
        self.assertFalse(state["report"]["can_report"])


    def test_report_throttle(self):
        orders = [self.order() for _ in range(3)]
        with mock.patch.object(ProblemReportThrottle, "THROTTLE_RATES", {"feedback_report": "2/hour"}):
            codes = [self.report(o, self.token, category="bogus").status_code for o in orders]
        self.assertEqual(codes, [400, 400, 429])


class PhotoTests(FeedbackTestBase):
    def post_photo(self, data, name="photo.jpg", content_type="image/jpeg"):
        order = self.order()
        upload = SimpleUploadedFile(name, data, content_type=content_type)
        return self.client.post(
            reverse("order-problem-report", args=[order.id]), {"category": "cold_damaged", "photo": upload},
            format="multipart", **auth(self.token),
        )

    def stored_image(self):
        report = ProblemReport.objects.get()
        with report.photo.open("rb") as f:
            return report, Image.open(io.BytesIO(f.read()))

    def test_jpeg_exif_stripped_and_stored_privately(self):
        original = image_bytes("JPEG")
        self.assertIn(b"SpyCam", original)
        response = self.post_photo(original, name="../../etc/evil.jpg")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertTrue(response.data["has_photo"])
        report, image = self.stored_image()
        self.assertEqual(image.format, "JPEG")
        self.assertEqual(len(image.getexif()), 0)
        with report.photo.open("rb") as f:
            self.assertNotIn(b"SpyCam", f.read())
        self.assertTrue(report.photo.path.startswith(self.media_dir))
        self.assertNotIn("evil", report.photo.name)
        with self.assertRaises(ValueError):
            report.photo.url  # no public URL

    def test_png_and_webp_accepted(self):
        self.assertEqual(self.post_photo(image_bytes("PNG"), "p.png", "image/png").status_code, 201)
        ProblemReport.objects.all().delete()
        response = self.post_photo(image_bytes("WEBP"), "p.webp", "image/webp")
        self.assertEqual(response.status_code, 201)
        _report, image = self.stored_image()
        self.assertEqual(image.format, "WEBP")
        self.assertEqual(len(image.getexif()), 0)

    def test_rejects_non_images_and_other_formats(self):
        gif = io.BytesIO()
        Image.new("RGB", (10, 10)).save(gif, format="GIF")
        for data, name in [(b"<svg onload=alert(1)>", "x.jpg"), (b"GIF89a" + b"0" * 100, "x.jpg"), (gif.getvalue(), "x.png"),
                           (image_bytes("JPEG")[:60], "truncated.jpg")]:
            response = self.post_photo(data, name)
            self.assertEqual(response.status_code, 400, name)
            self.assertIn("photo", response.data)
        self.assertEqual(ProblemReport.objects.count(), 0)

    @override_settings(FEEDBACK_PHOTO_MAX_BYTES=1000)
    def test_size_cap(self):
        response = self.post_photo(image_bytes("PNG", size=(400, 400), color=(1, 2, 3)) + b"\0" * 2000, "p.png")
        self.assertIn(response.status_code, (400, 413))
        self.assertEqual(ProblemReport.objects.count(), 0)

    def test_oversized_body_rejected_before_parsing(self):
        from rest_framework.test import APIRequestFactory

        from ..views import ProblemReportCreateView

        order = self.order()
        request = APIRequestFactory().post("/x", {"category": "other"}, format="json", **auth(self.token))
        request.META["CONTENT_LENGTH"] = str(6 * 1024 * 1024)
        with mock.patch("apps.feedback.views.ReportInputSerializer") as serializer:
            response = ProblemReportCreateView.as_view()(request, order_id=order.id)
        self.assertEqual(response.status_code, 413)
        serializer.assert_not_called()

    @override_settings(FEEDBACK_PHOTO_MAX_PIXELS=100)
    def test_pixel_cap(self):
        self.assertEqual(self.post_photo(image_bytes("JPEG", size=(20, 20))).status_code, 400)

    def test_downscaled(self):
        with override_settings(FEEDBACK_PHOTO_MAX_EDGE=32):
            self.assertEqual(self.post_photo(image_bytes("JPEG", size=(128, 64))).status_code, 201)
        _report, image = self.stored_image()
        self.assertEqual(image.size, (32, 16))
