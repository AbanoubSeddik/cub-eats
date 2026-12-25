from django.urls import path

from .views import LiveActivitySnapshotView, LiveActivityTokenView

urlpatterns = [
    path("live-activities/orders/<int:order_id>/", LiveActivitySnapshotView.as_view(), name="live-activity-snapshot"),
    path("live-activities/orders/<int:order_id>/token/", LiveActivityTokenView.as_view(), name="live-activity-token"),
]
