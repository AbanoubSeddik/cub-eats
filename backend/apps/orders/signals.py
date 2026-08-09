from django.db import transaction
from django.db.models.signals import post_save
from django.dispatch import receiver

from . import realtime
from .models import Order


@receiver(post_save, sender=Order)
def broadcast_new_order(sender, instance, created, **kwargs):
    if not created:
        return
    transaction.on_commit(lambda: realtime.notify_new_order(instance))
