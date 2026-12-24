from django.urls import re_path

from . import consumers

# Neither the group code (a join credential) nor the student token is in
# the path any more — the ticket (apps/realtime/tickets.py) binds the
# student, their session and the group.
websocket_urlpatterns = [
    re_path(r"^ws/groups/$", consumers.GroupOrderConsumer.as_asgi()),
]
