"""Signal handlers."""

from django.conf import settings
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from .models import Recipe
from .services import delete_file_on_commit, seed_default_departments


@receiver(post_save, sender=settings.AUTH_USER_MODEL, dispatch_uid="mampio.seed_user_departments")
def create_user_departments(sender, instance, created, raw, using, **kwargs):
    """Give a newly created user their own copy of the default departments; skipped for fixtures (raw).
    """
    if created and not raw:
        seed_default_departments(instance, using=using)


@receiver(post_delete, sender=Recipe, dispatch_uid="mampio.delete_recipe_image")
def delete_recipe_image(sender: type[Recipe], instance: Recipe, **kwargs: object) -> None:
    """Remove a deleted recipe's image file (uploaded or downloaded) once the delete commits.

    A signal, not a service call, because recipes are also deleted by the admin and by cascades
    (deleting a user), which bypass services.py; the file deletion itself is the service helper.
    """
    delete_file_on_commit(instance.image)
