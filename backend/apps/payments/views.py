import logging

from django.http import HttpResponse, JsonResponse
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_exempt
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.restaurants.authentication import DashboardTokenAuthentication
from apps.restaurants.permissions import IsDashboardRestaurant

from . import connect, stripe_client, webhooks

logger = logging.getLogger(__name__)


@method_decorator(csrf_exempt, name="dispatch")
class StripeWebhookView(View):
    """POST /api/payments/webhook/ — necessarily unauthenticated at the HTTP
    layer; the gate is Stripe's signature, verified before the payload is
    even parsed. Fails closed: no usable secret configured, a missing or
    wrong Stripe-Signature, or a malformed body → 400, never processed.
    Plain Django view (not DRF) so the exact raw body bytes reach the
    signature check."""

    http_method_names = ["post"]

    def post(self, request):
        try:
            event = stripe_client.construct_webhook_event(request.body, request.headers.get("Stripe-Signature", ""))
        except stripe_client.WebhookVerificationError as exc:
            logger.warning("Rejected Stripe webhook: %s", exc)
            return HttpResponse(status=400)
        try:
            handled = webhooks.process_event(event)
        except Exception:
            # Rolled back (incl. the idempotency record) — a bare 500 makes
            # Stripe retry later. Never echo the error.
            logger.exception("Stripe webhook %s (%s) failed", event["id"], event["type"])
            return HttpResponse(status=500)
        return JsonResponse({"received": True, "handled": handled})


def _provider_error(exc):
    """Stripe's text is logged by stripe_client; the dashboard gets a fixed
    message + stable code (security hardening M9)."""
    return Response(
        {"detail": f"{exc} — please try again in a moment.", "code": "payment_provider_error"},
        status=status.HTTP_502_BAD_GATEWAY,
    )


class _DashboardPaymentsView(APIView):
    """Restaurant-token auth; acts only on request.user's own account —
    there is no account or restaurant id anywhere in these requests."""

    authentication_classes = [DashboardTokenAuthentication]
    permission_classes = [IsDashboardRestaurant]


class DashboardPaymentsStatusView(_DashboardPaymentsView):
    """GET /api/dashboard/payments/ — cached Connect status."""

    def get(self, request):
        return Response(connect.status_payload(request.user))


class DashboardPaymentsRefreshView(_DashboardPaymentsView):
    """POST /api/dashboard/payments/refresh/ — re-read the account at Stripe
    (on return from onboarding)."""

    def post(self, request):
        try:
            restaurant = connect.refresh_status(request.user)
        except stripe_client.ConnectAccountError as exc:
            return _provider_error(exc)
        return Response(connect.status_payload(restaurant))


class DashboardPaymentsOnboardingLinkView(_DashboardPaymentsView):
    """POST /api/dashboard/payments/onboarding-link/ — creates the Express
    account if missing, returns a fresh Stripe-hosted onboarding URL."""

    def post(self, request):
        try:
            url = connect.onboarding_url(request.user)
        except stripe_client.ConnectAccountError as exc:
            return _provider_error(exc)
        return Response({"url": url})


class DashboardPaymentsLoginLinkView(_DashboardPaymentsView):
    """POST /api/dashboard/payments/login-link/ — Express dashboard (payouts)."""

    def post(self, request):
        if not request.user.stripe_account_id:
            return Response(
                {"detail": "Set up online payments first.", "code": "not_connected"}, status=status.HTTP_409_CONFLICT,
            )
        try:
            url = connect.login_url(request.user)
        except stripe_client.ConnectAccountError as exc:
            return _provider_error(exc)
        return Response({"url": url})
