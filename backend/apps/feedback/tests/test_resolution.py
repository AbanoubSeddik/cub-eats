"""Founder resolution: refunds via the Stripe pipeline (fake SDK), credits,
reject, permissions, push on resolution, admin pages."""

from decimal import Decimal
from unittest import mock

from django.contrib.auth.models import Permission, User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse

from apps.orders.models import PaymentStatus, RefundStatus
from apps.payments.tests.fake_stripe import FakeStripe

from .. import services
from ..images import sanitize_photo
from ..models import ProblemRefund, ProblemReport, ProblemStatus, RefundAttemptStatus, Resolution
from .helpers import FeedbackTestBase, image_bytes, make_pay_now_order


@override_settings(STRIPE_SECRET_KEY="sk_test_fake_for_tests")
class ResolutionTestBase(FeedbackTestBase):
    def setUp(self):
        super().setUp()
        self.fake = FakeStripe()
        patcher = self.fake.patch()
        patcher.__enter__()
        self.addCleanup(patcher.__exit__, None, None, None)
        self.root = User.objects.create_superuser("root", password="pw")
        self.editor = User.objects.create_user("editor", password="pw", is_staff=True)
        self.editor.user_permissions.add(*Permission.objects.filter(
            content_type__app_label="feedback", codename__in=["view_problemreport", "change_problemreport"],
        ))
        self.viewer = User.objects.create_user("viewer", password="pw", is_staff=True)
        self.viewer.user_permissions.add(Permission.objects.get(codename="view_problemreport"))
        self.push = mock.patch("apps.feedback.services.send_push_to_students")
        self.push_mock = self.push.start()
        self.addCleanup(self.push.stop)

    def pay_now_report(self, **kwargs):
        order = make_pay_now_order(self.student, self.restaurant, self.drop_point, **kwargs)
        report = ProblemReport.objects.create(order=order, reporter=self.student, category="missing_items")
        return order, report


class RefundTests(ResolutionTestBase):
    def test_partial_then_rest_capped_with_idempotency_keys(self):
        order, report = self.pay_now_report()  # €16.75 captured
        with self.captureOnCommitCallbacks(execute=True):
            refund = services.refund_report(report_id=report.pk, amount="6.50", user=self.root, note="")
        self.assertEqual(refund.status, RefundAttemptStatus.SUCCEEDED)
        call = self.fake.refunds[-1]
        self.assertEqual((call.amount, call.payment_intent, call.reverse_transfer, call.refund_application_fee),
                         (650, order.stripe_payment_reference, True, True))
        self.assertEqual(call.idempotency_key, refund.idempotency_key)
        report.refresh_from_db()
        self.assertEqual((report.status, report.resolution), (ProblemStatus.RESOLVED, Resolution.REFUND_PARTIAL))
        self.assertIn("€6.50", report.resolution_note)
        order.refresh_from_db()
        self.assertEqual(order.refund_status, RefundStatus.NOT_APPLICABLE)  # partial: order-level untouched
        self.assertEqual(services.refundable_amount(order), Decimal("10.25"))

        # A second report on the same order can refund at most the rest.
        report2 = ProblemReport.objects.create(order=order, reporter=self.student, category="other")
        with self.assertRaisesMessage(services.ResolutionError, "€10.25"):
            services.refund_report(report_id=report2.pk, amount="10.26", user=self.root, note="")
        refund2 = services.refund_report(report_id=report2.pk, amount="10.25", user=self.root, note="Sorry!")
        self.assertNotEqual(refund2.idempotency_key, refund.idempotency_key)
        report2.refresh_from_db()
        self.assertEqual((report2.resolution, report2.resolution_note), (Resolution.REFUND_FULL, "Sorry!"))
        order.refresh_from_db()
        self.assertEqual((order.refund_status, order.stripe_refund_reference), (RefundStatus.SUCCEEDED, refund2.stripe_refund_id))
        self.assertEqual(services.refundable_amount(order), Decimal("0.00"))

    def test_full_refund_and_cap_after_order_level_refund(self):
        order, report = self.pay_now_report()
        Order = type(order)
        Order.objects.filter(pk=order.pk).update(refund_status=RefundStatus.SUCCEEDED)
        with self.assertRaisesMessage(services.ResolutionError, "€0.00"):
            services.refund_report(report_id=report.pk, amount="1.00", user=self.root, note="")
        self.assertEqual(self.fake.count("refund.create"), 0)

    def test_amount_validation(self):
        _order, report = self.pay_now_report()
        for bad in ("0", "-1", "abc"):
            with self.assertRaises(services.ResolutionError):
                services.refund_report(report_id=report.pk, amount=bad, user=self.root, note="")
        self.assertEqual(self.fake.count("refund.create"), 0)

    def test_failure_recorded_report_stays_open_then_retry(self):
        order, report = self.pay_now_report()
        self.fake.fail_refund = True
        with self.assertLogs("apps.feedback.services", "ERROR"):
            refund = services.refund_report(report_id=report.pk, amount="5.00", user=self.root, note="")
        self.assertEqual(refund.status, RefundAttemptStatus.FAILED)
        self.assertTrue(refund.failure_reason)
        report.refresh_from_db()
        self.assertEqual(report.status, ProblemStatus.OPEN)
        self.assertEqual(services.refundable_amount(order), Decimal("16.75"))  # failed doesn't count
        self.push_mock.assert_not_called()
        self.fake.fail_refund = False
        retry = services.refund_report(report_id=report.pk, amount="5.00", user=self.root, note="")
        self.assertEqual(retry.status, RefundAttemptStatus.SUCCEEDED)
        self.assertNotEqual(retry.idempotency_key, refund.idempotency_key)

    def test_pending_refund_counts_against_cap(self):
        order, report = self.pay_now_report()
        ProblemRefund.objects.create(report=report, order=order, amount=Decimal("16.00"), idempotency_key="k1")
        self.assertEqual(services.refundable_amount(order), Decimal("0.75"))

    def test_superuser_only(self):
        _order, report = self.pay_now_report()
        for user in (self.editor, self.viewer):
            with self.assertRaises(services.ResolutionError):
                services.refund_report(report_id=report.pk, amount="1.00", user=user, note="")
        self.assertEqual(self.fake.count("refund.create"), 0)

    def test_cash_order_cannot_be_refunded(self):
        order = self.order()
        report = ProblemReport.objects.create(order=order, reporter=self.student, category="cold_damaged")
        with self.assertRaisesMessage(services.ResolutionError, "can't refund"):
            services.refund_report(report_id=report.pk, amount="0.75", user=self.root, note="")

    def test_fee_only_capture_refundable_up_to_fee(self):
        order = self.order(payment_status=PaymentStatus.CAPTURED, stripe_payment_reference="pi_fee", online_amount=Decimal("0.75"))
        report = ProblemReport.objects.create(order=order, reporter=self.student, category="other")
        self.assertEqual(services.refundable_amount(order), Decimal("0.75"))
        refund = services.refund_report(report_id=report.pk, amount="0.75", user=self.root, note="")
        self.assertEqual(refund.status, "succeeded")
        self.assertFalse(hasattr(self.fake.refunds[-1], "reverse_transfer"))  # not a Connect charge

    def test_capture_review_is_refundable(self):
        _order, report = self.pay_now_report(payment_status=PaymentStatus.CAPTURE_REVIEW)
        self.assertEqual(services.refund_report(report_id=report.pk, amount="16.75", user=self.root, note="").status, "succeeded")

    def test_closed_report_cannot_be_refunded(self):
        _order, report = self.pay_now_report()
        services.reject_report(report_id=report.pk, user=self.root, note="Photo shows it was complete.")
        with self.assertRaises(services.ResolutionError):
            services.refund_report(report_id=report.pk, amount="1.00", user=self.root, note="")


class CreditRejectPushTests(ResolutionTestBase):
    def test_credit_grant(self):
        order = self.order()
        report = ProblemReport.objects.create(order=order, reporter=self.student, category="cold_damaged")
        with self.captureOnCommitCallbacks(execute=True):
            services.grant_credit(report_id=report.pk, credits=2, user=self.editor, note="")
        self.student.refresh_from_db()
        self.assertEqual(self.student.free_service_fee_credits, 2)
        report.refresh_from_db()
        self.assertEqual((report.status, report.resolution, report.credits_granted), ("resolved", "credit", 2))
        self.assertEqual(report.resolved_by, self.editor)
        self.assertIn("2 service fees", report.resolution_note)
        with self.assertRaises(services.ResolutionError):  # closed → no double grant
            services.grant_credit(report_id=report.pk, credits=1, user=self.editor, note="")
        self.student.refresh_from_db()
        self.assertEqual(self.student.free_service_fee_credits, 2)

    def test_credit_bounds(self):
        report = ProblemReport.objects.create(order=self.order(), reporter=self.student, category="other")
        for bad in (0, 4):
            with self.assertRaises(services.ResolutionError):
                services.grant_credit(report_id=report.pk, credits=bad, user=self.editor, note="")

    def test_reject_requires_note(self):
        report = ProblemReport.objects.create(order=self.order(), reporter=self.student, category="other")
        with self.assertRaises(services.ResolutionError):
            services.reject_report(report_id=report.pk, user=self.editor, note="")
        services.reject_report(report_id=report.pk, user=self.editor, note="Not our order.")
        report.refresh_from_db()
        self.assertEqual((report.status, report.resolution_note), ("rejected", "Not our order."))

    def test_ask_restaurant_requires_note(self):
        report = ProblemReport.objects.create(order=self.order(), reporter=self.student, category="wrong_item")
        with self.assertRaises(services.ResolutionError):
            services.close_without_refund(report_id=report.pk, resolution=Resolution.ASK_RESTAURANT, user=self.editor, note="")
        services.close_without_refund(report_id=report.pk, resolution=Resolution.ASK_RESTAURANT, user=self.editor,
                                      note="The restaurant will give you €6.50 back at your next order.")
        report.refresh_from_db()
        self.assertEqual(report.resolution, "ask_restaurant")

    def test_push_on_resolution_respects_preference(self):
        report = ProblemReport.objects.create(order=self.order(), reporter=self.student, category="other")
        with self.captureOnCommitCallbacks(execute=True):
            services.reject_report(report_id=report.pk, user=self.editor, note="No.")
        self.push_mock.assert_called_once()
        queryset, title, body = self.push_mock.call_args.args
        self.assertEqual(list(queryset), [self.student])
        self.assertIn(report.order.order_number, body)

        self.push_mock.reset_mock()
        self.other.order_status_notifications = False
        self.other.save()
        from .helpers import make_order
        other_report = ProblemReport.objects.create(
            order=make_order(self.other, self.restaurant, self.drop_point), reporter=self.other, category="other",
        )
        with self.captureOnCommitCallbacks(execute=True):
            services.grant_credit(report_id=other_report.pk, credits=1, user=self.editor, note="")
        queryset = self.push_mock.call_args.args[0]
        self.assertEqual(list(queryset), [])  # opted out of order updates

    def test_student_sees_resolution(self):
        report = ProblemReport.objects.create(order=self.order(), reporter=self.student, category="other")
        state = self.client.get(reverse("order-feedback", args=[report.order_id]), **{"HTTP_AUTHORIZATION": f"Bearer {self.token}"}).data
        self.assertEqual((state["reports"][0]["status"], state["reports"][0]["resolution_message"]), ("open", ""))
        services.grant_credit(report_id=report.pk, credits=1, user=self.editor, note="Next fee is on us.")
        state = self.client.get(reverse("order-feedback", args=[report.order_id]), **{"HTTP_AUTHORIZATION": f"Bearer {self.token}"}).data
        self.assertEqual(state["reports"][0]["resolution_message"], "Next fee is on us.")
        self.assertEqual(state["reports"][0]["resolution"], "credit")


class AdminTests(ResolutionTestBase):
    def resolve(self, user, report, **data):
        self.client.force_login(user)
        return self.client.post(reverse("admin:feedback_problemreport_resolve", args=[report.pk]), data)

    def test_changelist_and_detail_render_with_filters(self):
        order, report = self.pay_now_report()
        self.client.force_login(self.root)
        for query in ("", "?status__exact=open", "?age=24h", "?age=3d%2B", "?frequent=yes", "?category__exact=missing_items",
                      f"?order__restaurant__id__exact={self.restaurant.id}"):
            response = self.client.get(reverse("admin:feedback_problemreport_changelist") + query)
            self.assertEqual(response.status_code, 200, query)
        detail = self.client.get(reverse("admin:feedback_problemreport_change", args=[report.pk]))
        self.assertContains(detail, "Resolve this report")
        self.assertContains(detail, "Falafel Wrap")
        self.assertContains(detail, "€16.75 of €16.75 captured online can still be refunded")
        page = self.client.get(reverse("admin:feedback_problemreport_resolve", args=[report.pk]))
        self.assertContains(page, "Refund money to the card")

    def test_frequent_reporter_flag(self):
        for _ in range(3):
            ProblemReport.objects.create(order=self.order(), reporter=self.student, category="other", status="rejected")
        self.client.force_login(self.root)
        response = self.client.get(reverse("admin:feedback_problemreport_changelist") + "?frequent=yes")
        self.assertContains(response, "⚑ 3 in 90 d")
        self.assertEqual(len(response.context["cl"].result_list), 3)

    def test_refund_via_admin_superuser(self):
        _order, report = self.pay_now_report()
        response = self.resolve(self.root, report, action="refund", amount="4.00", note="")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.fake.refunds[-1].amount, 400)
        report.refresh_from_db()
        self.assertEqual(report.status, "resolved")

    def test_refund_over_cap_shows_error(self):
        _order, report = self.pay_now_report()
        response = self.resolve(self.root, report, action="refund", amount="99.00", note="")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "At most €16.75")
        self.assertEqual(self.fake.count("refund.create"), 0)

    def test_refund_failure_via_admin_message(self):
        _order, report = self.pay_now_report()
        self.fake.fail_refund = True
        with self.assertLogs("apps.feedback.services", "ERROR"):
            response = self.resolve(self.root, report, action="refund", amount="4.00", note="")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(ProblemRefund.objects.get().status, "failed")

    def test_non_superuser_cannot_refund_via_admin(self):
        _order, report = self.pay_now_report()
        self.client.force_login(self.editor)
        page = self.client.get(reverse("admin:feedback_problemreport_resolve", args=[report.pk]))
        self.assertNotContains(page, "Refund money to the card")
        response = self.resolve(self.editor, report, action="refund", amount="4.00", note="")
        self.assertEqual(response.status_code, 200)  # invalid choice for this user
        self.assertEqual(self.fake.count("refund.create"), 0)
        report.refresh_from_db()
        self.assertEqual(report.status, "open")

    def test_editor_can_credit_and_reject_viewer_cannot(self):
        _order, report = self.pay_now_report()
        self.assertEqual(self.resolve(self.viewer, report, action="credit", credits="1").status_code, 403)
        self.assertEqual(self.resolve(self.editor, report, action="credit", credits="1").status_code, 302)
        self.student.refresh_from_db()
        self.assertEqual(self.student.free_service_fee_credits, 1)
        report2 = ProblemReport.objects.create(order=self.order(), reporter=self.student, category="other")
        self.assertEqual(self.resolve(self.editor, report2, action="reject", note="").status_code, 200)  # note required
        self.assertEqual(self.resolve(self.editor, report2, action="reject", note="Duplicate").status_code, 302)

    def test_cash_order_offers_credit_or_restaurant(self):
        report = ProblemReport.objects.create(order=self.order(), reporter=self.student, category="cold_damaged")
        self.client.force_login(self.root)
        page = self.client.get(reverse("admin:feedback_problemreport_resolve", args=[report.pk]))
        self.assertNotContains(page, "Refund money to the card")
        self.assertContains(page, "Cash/card on delivery order")

    def test_photo_view_staff_only(self):
        report = ProblemReport.objects.create(order=self.order(), reporter=self.student, category="cold_damaged")
        photo = sanitize_photo(SimpleUploadedFile("p.jpg", image_bytes("JPEG"), content_type="image/jpeg"))
        report.photo.save(photo.name, photo)
        url = reverse("admin:feedback_problemreport_photo", args=[report.pk])
        self.assertEqual(self.client.get(url).status_code, 302)  # anonymous → admin login
        nobody = User.objects.create_user("nobody", password="pw", is_staff=True)
        self.client.force_login(nobody)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(self.viewer)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "image/jpeg")
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")
        self.assertTrue(b"".join(response.streaming_content).startswith(b"\xff\xd8"))
        # Student token doesn't open it either (it's not an API route at all).
        self.client.logout()
        self.assertEqual(self.client.get(url, HTTP_AUTHORIZATION=f"Bearer {self.token}").status_code, 302)
