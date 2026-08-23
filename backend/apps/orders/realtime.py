from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer


def restaurant_group_name(restaurant_id):
    return f"restaurant_{restaurant_id}"


def order_group_name(order_id):
    return f"order_{order_id}"


def driver_group_name(driver_id):
    return f"driver_{driver_id}"


def _serialize_order(order):
    return {
        "id": order.id,
        "order_number": order.order_number,
        "restaurant_id": order.restaurant_id,
        "status": order.status,
        "payment_method": order.payment_method,
        "student_phone_number": order.student.phone_number,
        # Null for a student who hasn't set one yet — see Student.name's
        # docstring. Included here too so a live-pushed new order card
        # shows the name immediately, same as the REST-fetched queue.
        "student_name": order.student.name,
        # None for a custom (geocoded, off the fixed college list) drop-off
        # — see CLAUDE.md's "Custom student location" section. custom_address
        # is included alongside either way so the dashboard has *something*
        # to show without needing a second lookup; college_id-shaped
        # grouping/coloring for a custom drop-off is Stage 2's job.
        "drop_point": (
            {"id": order.drop_point_id, "college_name": order.drop_point.college.name, "block_label": order.drop_point.block_label}
            if order.drop_point_id
            else None
        ),
        "custom_address": order.custom_address or None,
        "items": [
            {"name": item.name, "price": str(item.price), "quantity": item.quantity}
            for item in order.items.all()
        ],
        "placed_at": order.placed_at.isoformat(),
    }


def notify_new_order(order):
    """Push a new order card to every connected client for its restaurant."""
    channel_layer = get_channel_layer()
    if channel_layer is None:
        return
    async_to_sync(channel_layer.group_send)(
        restaurant_group_name(order.restaurant_id),
        {"type": "order.new", "payload": {"event": "order.new", "order": _serialize_order(order)}},
    )


def notify_status_changed(order):
    """Push a status update to the restaurant's dashboard clients (so
    multiple staff tabs stay in sync) and to that order's own tracking
    channel (student app)."""
    channel_layer = get_channel_layer()
    if channel_layer is None:
        return
    payload = {
        "event": "order.status_changed",
        "id": order.id,
        "order_number": order.order_number,
        "status": order.status,
        "refund_status": order.refund_status,
        # Empty string for every non-refusal transition — harmless to
        # always include (see Order.decline_message's docstring for the
        # bug this closes: this was never reaching the student before).
        "decline_message": order.decline_message,
    }
    async_to_sync(channel_layer.group_send)(
        restaurant_group_name(order.restaurant_id),
        {"type": "order.status_changed", "payload": payload},
    )
    async_to_sync(channel_layer.group_send)(
        order_group_name(order.id),
        {"type": "order.status_changed", "payload": payload},
    )

    # Also push to the assigned driver's own group, if any — covers both a
    # fresh batch-dispatch (order enters the driver app's active list, on
    # transition to out_for_delivery) and mark-delivered (order leaves it),
    # from the same single choke point every other status push already
    # goes through. Local import to avoid realtime.py importing
    # serializers.py at module load time — this module is reached via
    # apps.py's ready() -> signals.py -> realtime import chain, and a
    # function-scoped import here is the safe way to sidestep any import-
    # ordering risk from that, not just a style preference.
    if order.driver_id:
        from .serializers import DriverOrderSerializer

        async_to_sync(channel_layer.group_send)(
            driver_group_name(order.driver_id),
            {"type": "order.updated", "payload": {"event": "order.updated", "order": DriverOrderSerializer(order).data}},
        )


def notify_assignment_changed(order):
    """Push a driver assignment/unassignment change to the restaurant's
    dashboard clients only (multi-staff-tab sync) — unlike
    notify_status_changed above, this deliberately does NOT also push to
    the order's own student-facing group: assignment doesn't change
    `status` (see services.assign_order_to_driver/unassign_order_from_driver),
    and the student doesn't need to know which driver an order is sitting
    with before it's actually dispatched."""
    channel_layer = get_channel_layer()
    if channel_layer is None:
        return
    payload = {
        "event": "order.assignment_changed",
        "id": order.id,
        "driver_id": order.driver_id,
        "driver_name": order.driver.name if order.driver_id else None,
    }
    async_to_sync(channel_layer.group_send)(
        restaurant_group_name(order.restaurant_id),
        {"type": "order.assignment_changed", "payload": payload},
    )


def notify_driver_location(driver, order_ids, drop_points):
    """Push a driver's current position to two audiences: (1) the
    order-tracking group for every one of `order_ids` (the student watching
    each currently out_for_delivery order this driver has), and (2) the
    driver's restaurant's dashboard group (so staff see all of their active
    drivers on one map). `order_ids` and `drop_points` (a list of
    {"lat", "lng"} dicts, one per active order, for the restaurant
    dashboard's route-line map — a student's own tracking screen already
    has its single order's drop-off client-side and just ignores this
    field) are both passed in rather than looked up here — the caller
    (services.update_driver_location) already resolved them, so this
    function stays a pure "given already-known state, broadcast it" step,
    same as every other function in this module."""
    channel_layer = get_channel_layer()
    if channel_layer is None:
        return
    payload = {
        "event": "driver.location",
        "driver_id": driver.id,
        "driver_name": driver.name,
        "lat": str(driver.last_lat),
        "lng": str(driver.last_lng),
        "drop_points": drop_points,
    }
    for order_id in order_ids:
        async_to_sync(channel_layer.group_send)(
            order_group_name(order_id),
            {"type": "driver.location", "payload": payload},
        )
    async_to_sync(channel_layer.group_send)(
        restaurant_group_name(driver.restaurant_id),
        {"type": "driver.location", "payload": payload},
    )
