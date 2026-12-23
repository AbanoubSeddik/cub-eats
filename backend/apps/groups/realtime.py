from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer


def group_channel_name(group_id):
    # Keyed on the internal id, not the share code — channel-layer group
    # names end up in Redis keys/logs, and the code is a join credential.
    return f"grouporder_{group_id}"


def broadcast_group_state(group):
    """Push the full, viewer-independent group state (serializers.group_state)
    to every connected member. Called only via transaction.on_commit from
    services.py, so a rolled-back change is never broadcast. Full state
    rather than a diff: a group is at most GROUP_MAX_MEMBERS people and a
    few dozen lines, and a full snapshot makes every client trivially
    convergent (a missed message is healed by the next one)."""
    from .serializers import group_state

    channel_layer = get_channel_layer()
    if channel_layer is None:
        return
    async_to_sync(channel_layer.group_send)(
        group_channel_name(group.id),
        {"type": "group.state", "payload": {"event": "group.state", "group": group_state(group)}},
    )
