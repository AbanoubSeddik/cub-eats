from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/", include("apps.orders.urls")),
    path("api/", include("apps.locations.urls")),
    path("api/", include("apps.restaurants.urls")),
    path("api/", include("apps.students.urls")),
    path("api/", include("apps.groups.urls")),
    path("api/", include("apps.payments.urls")),
    path("api/", include("apps.realtime.urls")),
    path("api/", include("apps.onboarding.urls")),
]

# Dev-only: Django doesn't serve user-uploaded media itself outside DEBUG.
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
