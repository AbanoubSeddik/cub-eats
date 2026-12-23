import os

from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

# Populates the app registry before any app code (routing -> consumers ->
# models) gets imported below.
django_asgi_app = get_asgi_application()

from channels.routing import ProtocolTypeRouter, URLRouter  # noqa: E402

from apps.groups.routing import websocket_urlpatterns as group_websocket_urlpatterns  # noqa: E402
from apps.orders.routing import websocket_urlpatterns  # noqa: E402

application = ProtocolTypeRouter(
    {
        "http": django_asgi_app,
        "websocket": URLRouter(websocket_urlpatterns + group_websocket_urlpatterns),
    }
)
