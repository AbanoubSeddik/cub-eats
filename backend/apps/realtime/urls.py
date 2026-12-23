from django.urls import path

from . import views

urlpatterns = [
    path("ws-tickets/restaurant/", views.RestaurantTicketView.as_view(), name="ws-ticket-restaurant"),
    path("ws-tickets/driver/", views.DriverTicketView.as_view(), name="ws-ticket-driver"),
    path("ws-tickets/orders/<int:order_id>/", views.OrderTicketView.as_view(), name="ws-ticket-order"),
    path("ws-tickets/groups/<str:code>/", views.GroupTicketView.as_view(), name="ws-ticket-group"),
]
