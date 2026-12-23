from django.urls import re_path

from . import consumers

# No credentials in any path: each socket authenticates with `?ticket=`
# (apps/realtime/tickets.py). The old /ws/restaurant/<token>/ and
# /ws/driver/<token>/ routes are gone on purpose.
websocket_urlpatterns = [
    re_path(r"^ws/restaurant/$", consumers.RestaurantDashboardConsumer.as_asgi()),
    re_path(r"^ws/orders/(?P<order_id>\d{1,12})/$", consumers.OrderStatusConsumer.as_asgi()),
    re_path(r"^ws/driver/$", consumers.DriverConsumer.as_asgi()),
]
