from django.urls import re_path

from . import consumers

websocket_urlpatterns = [
    re_path(r"^ws/restaurant/(?P<token>[0-9a-fA-F-]{36})/$", consumers.RestaurantDashboardConsumer.as_asgi()),
    re_path(r"^ws/orders/(?P<order_id>\d+)/$", consumers.OrderStatusConsumer.as_asgi()),
    re_path(r"^ws/driver/(?P<token>[0-9a-fA-F-]{36})/$", consumers.DriverConsumer.as_asgi()),
]
