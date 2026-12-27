from django.contrib.auth import get_user_model
from django.db.models.signals import post_save
from django.dispatch import receiver

from .services import get_or_create_user_workspace

User = get_user_model()


@receiver(post_save, sender=User)
def ensure_user_workspace(sender, instance, created, **kwargs):
    if created:
        get_or_create_user_workspace(instance)
