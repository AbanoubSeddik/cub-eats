"""Who may see a given order (student side).

An order is visible to the student who placed it and to every current
member of the group order it was checked out from (members follow the
host's order on the same tracking screen). Everyone else gets 404 — same
not-found-vs-forbidden rule as the rest of the API, so order ids can't be
probed. Shared by OrderDetailView, the order WebSocket ticket endpoint and
OrderStatusConsumer so the three can never disagree.
"""

from django.db.models import Q

from .models import Order


def orders_visible_to_student(student_id):
    return Order.objects.filter(Q(student_id=student_id) | Q(group_order__members__student_id=student_id)).distinct()


def student_can_view_order(student_id, order_id):
    return orders_visible_to_student(student_id).filter(pk=order_id).exists()
