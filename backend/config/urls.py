from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

from apps.core.views import HealthView

urlpatterns = [
    # Not at the well-known /admin/ in production — DJANGO_ADMIN_URL
    # (settings.ADMIN_URL; the production-config check rejects the default).
    path(settings.ADMIN_URL, admin.site.urls),
    path("api/health/", HealthView.as_view(), name="health"),
    path("api/", include("apps.orders.urls")),
    path("api/", include("apps.locations.urls")),
    path("api/", include("apps.restaurants.urls")),
    path("api/", include("apps.students.urls")),
    path("api/", include("apps.groups.urls")),
    path("api/", include("apps.payments.urls")),
    path("api/", include("apps.realtime.urls")),
    path("api/", include("apps.restaurants.menu_import.urls")),
    path("api/", include("apps.feedback.urls")),
    path("api/", include("apps.onboarding.urls")),
    path("api/", include("apps.features.urls")),
    path("api/", include("apps.liveactivities.urls")),
]

# Dev-only: Django doesn't serve user-uploaded media itself outside DEBUG.
# Production serves MEDIA_ROOT from object storage / the reverse proxy —
# see HANDOFF §9 ("Media serving").
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
