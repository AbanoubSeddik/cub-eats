from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/", include("apps.orders.urls")),
    path("api/", include("apps.locations.urls")),
    path("api/", include("apps.restaurants.urls")),
    path("api/", include("apps.students.urls")),
]
