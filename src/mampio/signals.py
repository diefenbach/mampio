"""Signal handlers."""

from django.conf import settings
from django.db.models import Model
from django.db.models.signals import post_delete, post_save, pre_delete
from django.dispatch import receiver

from .models import Article, Department, MealPlanEntry, Recipe, ShoppingItem, ShoppingList
from .services import (
    delete_file_on_commit,
    record_tombstone,
    seed_default_departments,
    touch_department_references,
)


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


@receiver(post_delete, sender=ShoppingList, dispatch_uid="mampio.tombstone_shopping_list")
@receiver(post_delete, sender=ShoppingItem, dispatch_uid="mampio.tombstone_shopping_item")
@receiver(post_delete, sender=Department, dispatch_uid="mampio.tombstone_department")
@receiver(post_delete, sender=Article, dispatch_uid="mampio.tombstone_article")
@receiver(post_delete, sender=Recipe, dispatch_uid="mampio.tombstone_recipe")
@receiver(post_delete, sender=MealPlanEntry, dispatch_uid="mampio.tombstone_meal_plan_entry")
def leave_tombstone(sender: type[Model], instance: Model, origin: object = None, **kwargs: object) -> None:
    """Record a deleted record for the app's change feed (docs/sync.md).

    A signal, so deletions through the web UI, the API, MCP, the admin and cascades all leave one.
    """
    record_tombstone(instance, origin)


@receiver(pre_delete, sender=Department, dispatch_uid="mampio.touch_department_references")
def touch_items_and_articles(sender: type[Department], instance: Department, origin: object = None,
                             **kwargs: object) -> None:
    """Mark the items and articles of a department about to be deleted as changed; they lose it (SET_NULL)."""
    touch_department_references(instance, origin)
