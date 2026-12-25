from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from .models import FeatureFlag
from .services import invalidate_cache


@receiver(post_save, sender=FeatureFlag)
@receiver(post_delete, sender=FeatureFlag)
def _flag_changed(**kwargs):
    invalidate_cache()
