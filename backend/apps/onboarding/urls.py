from django.urls import path

from .views import InviteCheckView, InviteRedeemView, OnboardingCompleteView, OnboardingMeView, OnboardingProfileView

urlpatterns = [
    # PUBLIC (intentional, throttled per IP): the invite token in the body is the credential.
    path("onboarding/invites/check/", InviteCheckView.as_view(), name="onboarding-invite-check"),
    path("onboarding/invites/redeem/", InviteRedeemView.as_view(), name="onboarding-invite-redeem"),
    # Restaurant dashboard token.
    path("onboarding/me/", OnboardingMeView.as_view(), name="onboarding-me"),
    path("onboarding/me/profile/", OnboardingProfileView.as_view(), name="onboarding-profile"),
    path("onboarding/me/complete/", OnboardingCompleteView.as_view(), name="onboarding-complete"),
]
