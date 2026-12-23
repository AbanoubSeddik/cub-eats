from django.conf import settings
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.restaurants.authentication import DashboardTokenAuthentication
from apps.restaurants.permissions import IsDashboardRestaurant
from apps.restaurants.serializers import dashboard_login_url

from .models import RestaurantOnboarding
from .progress import menu_import_available, progress_for
from .serializers import InviteCheckSerializer, ProfileUpdateSerializer, RedeemInviteSerializer, restaurant_summary
from .services import InviteInvalid, NameTaken, find_redeemable_invite, redeem_invite
from .throttling import InviteIPThrottle

# One response for unknown, malformed, expired, used and revoked invites —
# no oracle for which invite tokens exist or what state they are in.
GENERIC_INVITE_ERROR = {
    "detail": "This invite link is not valid any more. Ask CUB Eats for a new one.",
    "code": "invite_invalid",
}


def _invite_error():
    return Response(GENERIC_INVITE_ERROR, status=status.HTTP_400_BAD_REQUEST)


def _plain(data):
    """A plain dict from request.data (a multipart QueryDict included) — see
    the QueryDict/ListSerializer note in apps/restaurants/views.py."""
    return {key: data.get(key) for key in data}


class InviteCheckView(APIView):
    """POST /api/onboarding/invites/check/ {invite} — PUBLIC ENDPOINT
    (intentional): the person opening an invite link has no credential yet;
    the invite token in the body *is* the credential. Returns only the
    optional pre-filled name and the expiry. Throttled per IP; every
    invalid case gets the same generic 400. POST (not GET) so the token is
    never in a URL or access log."""

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [InviteIPThrottle]

    def post(self, request):
        serializer = InviteCheckSerializer(data=request.data)
        if not serializer.is_valid():
            return _invite_error()
        try:
            invite = find_redeemable_invite(serializer.validated_data["invite"])
        except InviteInvalid:
            return _invite_error()
        return Response({"prefill_name": invite.prefill_name, "expires_at": invite.expires_at})


class InviteRedeemView(APIView):
    """POST /api/onboarding/invites/redeem/ — PUBLIC ENDPOINT (intentional,
    same reasoning as InviteCheckView). JSON or multipart (photo). Creates
    the restaurant (hidden from students until it is open with ≥1 available
    menu item, see visibility.py), marks the invite used, and returns the
    new dashboard token + login link — the only time either is ever shown.
    Atomic and race-safe (services.redeem_invite)."""

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [InviteIPThrottle]

    def post(self, request):
        data = _plain(request.data)
        # DRF reads a boolean missing from a multipart body as an unchecked
        # checkbox (False), not "not provided" — same quirk as
        # DashboardMenuItemsView.post.
        data.setdefault("is_active", True)
        serializer = RedeemInviteSerializer(data=data)
        if not serializer.is_valid():
            errors = serializer.errors
            # Field errors are fine to return (they say nothing about the
            # invite); a problem with the invite field itself is generic.
            if set(errors) == {"invite"}:
                return _invite_error()
            errors.pop("invite", None)
            return Response(errors, status=status.HTTP_400_BAD_REQUEST)
        values = serializer.validated_data
        try:
            restaurant = redeem_invite(
                values["invite"],
                name=values["name"],
                description=values.get("description", ""),
                is_active=values.get("is_active", True),
                alert_phone=values.get("alert_phone", ""),
                image=values.get("image"),
            )
        except InviteInvalid:
            return _invite_error()
        except NameTaken:
            return Response({"name": ["A restaurant with this name already exists."]}, status=status.HTTP_400_BAD_REQUEST)

        raw = restaurant.dashboard_token
        return Response(
            {
                "token": raw,
                "login_url": dashboard_login_url(raw),
                "restaurant": restaurant_summary(restaurant, request),
                "share_url": f"{settings.STUDENT_APP_BASE_URL}/r/{restaurant.slug}?ref=wa",
            },
            status=status.HTTP_201_CREATED,
        )


class OnboardingMeView(APIView):
    """GET /api/onboarding/me/ — the authenticated restaurant's onboarding
    state for the join wizard and the "finish setting up" banner. Works for
    founder-created restaurants too (created_via_invite: false). Never
    contains a token."""

    authentication_classes = [DashboardTokenAuthentication]
    permission_classes = [IsDashboardRestaurant]

    def get(self, request):
        restaurant = request.user
        onboarding = RestaurantOnboarding.objects.filter(restaurant=restaurant).first()
        return Response(
            {
                "created_via_invite": onboarding is not None,
                "wizard_completed_at": onboarding.wizard_completed_at if onboarding else None,
                "listed_at": onboarding.listed_at if onboarding else None,
                "restaurant": restaurant_summary(restaurant, request),
                "progress": progress_for(restaurant),
                "features": {"menu_import": menu_import_available()},
            }
        )


class OnboardingProfileView(APIView):
    """PATCH /api/onboarding/me/profile/ — name/description/photo of the
    authenticated restaurant (wizard step 1 revisited). Multipart for the
    photo; same image rules as redemption."""

    authentication_classes = [DashboardTokenAuthentication]
    permission_classes = [IsDashboardRestaurant]

    def patch(self, request):
        serializer = ProfileUpdateSerializer(request.user, data=_plain(request.data), partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(restaurant_summary(request.user, request))


class OnboardingCompleteView(APIView):
    """POST /api/onboarding/me/complete/ — the wizard reached "Done". Only
    affects the founder's progress view and the dashboard's resume banner."""

    authentication_classes = [DashboardTokenAuthentication]
    permission_classes = [IsDashboardRestaurant]

    def post(self, request):
        updated = RestaurantOnboarding.objects.filter(
            restaurant=request.user, wizard_completed_at__isnull=True,
        ).update(wizard_completed_at=timezone.now())
        return Response({"completed": True, "changed": bool(updated)})
