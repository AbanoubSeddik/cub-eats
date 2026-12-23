"""Latches RestaurantOnboarding.listed_at the first time an invite-created
restaurant is open with ≥1 available menu item (see visibility.py). Hooked
on saves of the two things that can make it true: the restaurant itself
(open/closed toggle) and its menu items (create / availability toggle)."""

from django.db.models.signals import post_save
from django.dispatch import receiver

from apps.restaurants.models import MenuItem, Restaurant

from .visibility import mark_listed_if_ready


@receiver(post_save, sender=Restaurant, dispatch_uid="onboarding-latch-restaurant")
def _restaurant_saved(sender, instance, created, raw=False, **kwargs):
    if raw or created:
        return
    mark_listed_if_ready(instance.pk)


@receiver(post_save, sender=MenuItem, dispatch_uid="onboarding-latch-menu-item")
def _menu_item_saved(sender, instance, raw=False, **kwargs):
    if raw or not instance.is_available:
        return
    mark_listed_if_ready(instance.restaurant_id)
