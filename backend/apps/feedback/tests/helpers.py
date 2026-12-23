import io
import shutil
import tempfile
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone
from PIL import Image
from rest_framework.test import APIClient

from apps.orders.models import Order, OrderItem, OrderStatus, PaymentMethod, PaymentStatus
from apps.orders.tests.helpers import LOCMEM_CACHES, make_drop_point, make_restaurant, make_student

IN_MEMORY_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}


def make_order(student, restaurant, drop_point, *, status=OrderStatus.DELIVERED, delivered_ago=timedelta(hours=1),
               out_ago=None, method=PaymentMethod.CASH, lines=(("Falafel Wrap", "6.50", 2), ("Fries", "3.00", 1)),
               **fields):
    now = timezone.now()
    order = Order.objects.create(
        student=student, restaurant=restaurant, drop_point=drop_point, payment_method=method,
        service_fee_amount=Decimal("0.75"), status=status, **fields,
    )
    stamps = {}
    if status == OrderStatus.DELIVERED:
        stamps["delivered_at"] = now - delivered_ago
        stamps["out_for_delivery_at"] = now - delivered_ago - timedelta(minutes=10)
    if status == OrderStatus.OUT_FOR_DELIVERY:
        stamps["out_for_delivery_at"] = now - (out_ago or timedelta(minutes=5))
    if stamps:
        Order.objects.filter(pk=order.pk).update(**stamps)
        order.refresh_from_db()
    for name, price, qty in lines:
        OrderItem.objects.create(order=order, name=name, price=Decimal(price), quantity=qty)
    return order


def make_pay_now_order(student, restaurant, drop_point, *, online_amount="16.75", payment_status=PaymentStatus.CAPTURED, **kwargs):
    return make_order(
        student, restaurant, drop_point, method=PaymentMethod.ONLINE, payment_status=payment_status,
        stripe_payment_reference=f"pi_fake_{Order.objects.count() + 1}", online_amount=Decimal(online_amount),
        application_fee_amount=Decimal("0.75"), stripe_connected_account_id="acct_rest", **kwargs,
    )


def image_bytes(fmt="JPEG", size=(64, 48), exif=True, color=(200, 30, 30)):
    image = Image.new("RGB", size, color)
    out = io.BytesIO()
    kwargs = {}
    if exif and fmt in ("JPEG", "WEBP", "PNG"):
        ex = Image.Exif()
        ex[0x010F] = "SpyCam"  # Make
        ex[0x0132] = "2026:12:24 12:00:00"
        gps = {1: "N", 2: (53.0, 10.0, 0.0), 3: "E", 4: (8.0, 39.0, 0.0)}
        ex[0x8825] = gps
        kwargs["exif"] = ex.tobytes()
    image.save(out, format=fmt, **kwargs)
    return out.getvalue()


@override_settings(CACHES=LOCMEM_CACHES, CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class FeedbackTestBase(TestCase):
    def setUp(self):
        cache.clear()
        self.media_dir = tempfile.mkdtemp(prefix="cubeats-feedback-tests-")
        self.addCleanup(shutil.rmtree, self.media_dir, ignore_errors=True)
        media = override_settings(FEEDBACK_PRIVATE_MEDIA_ROOT=self.media_dir)
        media.enable()
        self.addCleanup(media.disable)
        # Product limits are tested explicitly; keep the abuse throttles
        # out of the way of tests that post many times.
        from ..throttling import ProblemReportThrottle, RatingThrottle

        for throttle, scope in ((ProblemReportThrottle, "feedback_report"), (RatingThrottle, "feedback_rating")):
            patcher = mock.patch.object(throttle, "THROTTLE_RATES", {scope: "1000/hour"})
            patcher.start()
            self.addCleanup(patcher.stop)
        self.client = APIClient()
        self.restaurant = make_restaurant()
        self.other_restaurant = make_restaurant(name="Other Pizza")
        self.drop_point = make_drop_point()
        self.student, self.token = make_student("Alex")
        self.other, self.other_token = make_student("Mallory")
        self.dash = {"HTTP_AUTHORIZATION": f"Bearer {self.restaurant.dashboard_token}"}

    def order(self, **kwargs):
        return make_order(self.student, kwargs.pop("restaurant", self.restaurant), self.drop_point, **kwargs)
