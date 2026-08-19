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
        "drop_point": {
            "id": order.drop_point_id,
            "college_name": order.drop_point.college.name,
            "block_label": order.drop_point.block_label,
        },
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
