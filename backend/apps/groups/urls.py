from django.urls import path

from . import views

# <code> is a GroupOrder.code (secrets.token_urlsafe — [A-Za-z0-9_-]).
urlpatterns = [
    path("groups/", views.GroupCreateView.as_view(), name="group-create"),
    path("groups/<str:code>/", views.GroupDetailView.as_view(), name="group-detail"),
    path("groups/<str:code>/join/", views.GroupJoinView.as_view(), name="group-join"),
    path("groups/<str:code>/leave/", views.GroupLeaveView.as_view(), name="group-leave"),
    path("groups/<str:code>/items/", views.GroupItemsView.as_view(), name="group-items"),
    path("groups/<str:code>/items/<int:line_id>/", views.GroupItemDetailView.as_view(), name="group-item-detail"),
    path("groups/<str:code>/lock/", views.GroupLockView.as_view(), name="group-lock"),
    path("groups/<str:code>/unlock/", views.GroupUnlockView.as_view(), name="group-unlock"),
    path("groups/<str:code>/cancel/", views.GroupCancelView.as_view(), name="group-cancel"),
    path("groups/<str:code>/checkout/", views.GroupCheckoutView.as_view(), name="group-checkout"),
    path("groups/<str:code>/payment-intent/", views.GroupPaymentIntentView.as_view(), name="group-payment-intent"),
]
