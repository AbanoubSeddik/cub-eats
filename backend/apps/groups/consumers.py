from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer

from apps.students.models import StudentSession

from .models import GroupMember
from .realtime import group_channel_name


class GroupOrderConsumer(AsyncJsonWebsocketConsumer):
    """Live shared cart for one group order — members only.

    Auth: the student's own session token in the URL path (browsers can't
    set headers on a WS handshake — same constraint and same scheme as the
    restaurant/driver consumers; UUID-shaped, so RedactTokensFilter scrubs
    it from logs, and the group code is redacted there too). The
    connection is accepted only if that session's student is a *current*
    member of the group with that code; a non-member, an unknown code or a
    bad token are all closed with the same 4004, so the socket can't be
    used to probe which codes exist.

    Membership is re-checked on every push, not just at connect: a member
    who leaves the group (or is otherwise removed) stops receiving the
    cart immediately rather than for as long as their socket stays open.
    """

    async def connect(self):
        kwargs = self.scope["url_route"]["kwargs"]
        membership = await self._membership(kwargs["code"], kwargs["token"])
        if membership is None:
            await self.close(code=4004)
            return
        self.group_id, self.student_id = membership
        self.channel_group = group_channel_name(self.group_id)
        await self.channel_layer.group_add(self.channel_group, self.channel_name)
        await self.accept()

    async def disconnect(self, close_code):
        if hasattr(self, "channel_group"):
            await self.channel_layer.group_discard(self.channel_group, self.channel_name)

    @database_sync_to_async
    def _membership(self, code, token):
        # Hashed-token + expiry lookup shared with StudentTokenAuthentication
        # (security audit H4) — the URL still carries the raw UUID token, so
        # the WS protocol is unchanged; get_active() returns None for a
        # malformed, unknown or expired token alike.
        session = StudentSession.get_active(token)
        if session is None:
            return None
        member = GroupMember.objects.filter(group__code=code, student_id=session.student_id).first()
        return (member.group_id, session.student_id) if member else None

    @database_sync_to_async
    def _still_member(self):
        return GroupMember.objects.filter(group_id=self.group_id, student_id=self.student_id).exists()

    async def group_state(self, event):
        if not await self._still_member():
            await self.close(code=4004)
            return
        await self.send_json(event["payload"])
