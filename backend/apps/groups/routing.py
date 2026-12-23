from django.urls import re_path

from . import consumers

websocket_urlpatterns = [
    re_path(
        r"^ws/groups/(?P<code>[A-Za-z0-9_-]{8,16})/(?P<token>[0-9a-fA-F-]{36})/$",
        consumers.GroupOrderConsumer.as_asgi(),
    ),
]
