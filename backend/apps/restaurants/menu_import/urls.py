from django.urls import path

from .views import MenuImportConfigView, MenuImportConfirmView, MenuImportCreateView, MenuImportJobDetailView

urlpatterns = [
    path("dashboard/menu-import/config/", MenuImportConfigView.as_view(), name="menu-import-config"),
    path("dashboard/menu-import/", MenuImportCreateView.as_view(), name="menu-import-create"),
    path("dashboard/menu-import/<int:pk>/", MenuImportJobDetailView.as_view(), name="menu-import-detail"),
    path("dashboard/menu-import/<int:pk>/confirm/", MenuImportConfirmView.as_view(), name="menu-import-confirm"),
]
