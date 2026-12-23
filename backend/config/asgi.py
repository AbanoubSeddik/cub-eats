import os

from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

# Populates the app registry before any app code (routing -> consumers ->
# models) gets imported below.
django_asgi_app = get_asgi_application()

from channels.routing import ProtocolTypeRouter, URLRouter  # noqa: E402
from channels.security.websocket import OriginValidator  # noqa: E402
from django.conf import settings  # noqa: E402

from apps.groups.routing import websocket_urlpatterns as group_websocket_urlpatterns  # noqa: E402
from apps.orders.routing import websocket_urlpatterns  # noqa: E402

application = ProtocolTypeRouter(
    {
        "http": django_asgi_app,
        # OriginValidator refuses the handshake (403) for any Origin not in
        # WS_ALLOWED_ORIGINS, or no Origin at all, before routing — so
        # another website can't open a socket from a victim's browser. The
        # ticket check inside each consumer is the actual authentication.
        "websocket": OriginValidator(
            URLRouter(websocket_urlpatterns + group_websocket_urlpatterns),
            settings.WS_ALLOWED_ORIGINS,
        ),
    }
)
