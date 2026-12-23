from channels.db import database_sync_to_async

from apps.realtime import principals
from apps.realtime.consumers import TicketAuthConsumer, revoked_or_forbidden

from .models import GroupMember
from .realtime import group_channel_name


class GroupOrderConsumer(TicketAuthConsumer):
    """Live shared cart for one group order — members only.

    Auth: a single-use ticket from POST /api/ws-tickets/groups/<code>/
    (student bearer token, members only — non-members get 404 there), so
    neither the group code nor the session token is in the WebSocket URL.
    A non-member, unknown group or bad ticket are all refused the same way.

    Membership (and the student's session) is re-checked on every push and
    periodically, not just at connect: a member who leaves the group (or is
    otherwise removed) stops receiving the cart immediately (close 4004), a
    logged-out session is dropped with 4401.
    """

    ticket_kind = "group"

    async def authorize(self, ticket_data):
        self.group_id = ticket_data["r"]
        self.student_id = ticket_data["p"]
        self.session_id = ticket_data["c"]
        return await self.access_close_code() is None

    @database_sync_to_async
    def access_close_code(self):
        if not principals.student_session_still_valid(self.session_id, self.student_id):
            return revoked_or_forbidden(True)
        if not GroupMember.objects.filter(group_id=self.group_id, student_id=self.student_id).exists():
            return revoked_or_forbidden(False)
        return None

    async def joined_groups(self):
        return [group_channel_name(self.group_id)]

    async def group_state(self, event):
        if await self.close_if_unauthorized():
            return
        await self.send_json(event["payload"])
