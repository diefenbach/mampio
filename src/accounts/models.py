"""The email-only user model."""

from typing import TYPE_CHECKING

from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.db import models
from django.db.models.functions import Lower
from django.utils.translation import gettext_lazy as _

if TYPE_CHECKING:
    # Django adds the reverse relations at runtime; these declarations tell the type checker.
    from django.db.models.fields.related_descriptors import RelatedManager

    from mampio.models import Article, Department, MealPlanEntry, Recipe, ShoppingList


class UserManager(BaseUserManager["User"]):
    """Creates users identified by email; there is no username."""

    use_in_migrations = True

    def _create_user(self, email, password, **extra_fields):
        if not email:
            raise ValueError("Users need an email address.")
        user = self.model(email=self.normalize_email(email), **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, email, password=None, **extra_fields):
        """Create a regular user with a normalized email. Raises ValueError when the email is empty.
        """
        extra_fields.setdefault("is_staff", False)
        extra_fields.setdefault("is_superuser", False)
        return self._create_user(email, password, **extra_fields)

    def create_superuser(self, email, password=None, **extra_fields):
        """Create a staff superuser. Raises ValueError when is_staff or is_superuser is passed as
        False.
        """
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        if not extra_fields["is_staff"] or not extra_fields["is_superuser"]:
            raise ValueError("Superusers need is_staff and is_superuser.")
        return self._create_user(email, password, **extra_fields)


class User(AbstractUser):
    """A person using Mampio, identified by their email address."""

    if TYPE_CHECKING:
        shopping_lists: "RelatedManager[ShoppingList]"
        departments: "RelatedManager[Department]"
        articles: "RelatedManager[Article]"
        recipes: "RelatedManager[Recipe]"
        meal_plan_entries: "RelatedManager[MealPlanEntry]"

    # Sign-in is by email; removing AbstractUser's username field is not something the stubs can describe.
    username = None  # pyright: ignore[reportAssignmentType]
    email = models.EmailField(_("email address"), unique=True)
    # The meals (MealPlanEntry.Meal values) the planner, the home page and the week's shopping list use; read
    # through services.planned_meals. A database default, so that the previous image, running again after a
    # failed deploy, can still create users.
    planned_meals = models.JSONField(_("planned meals"), db_default=["breakfast", "lunch", "dinner"])
    # Set when the user closes the home page's "add a passkey" hint; a database default for the same reason.
    passkey_hint_dismissed = models.BooleanField(_("passkey hint dismissed"), db_default=False)

    USERNAME_FIELD = "email"
    EMAIL_FIELD = "email"
    REQUIRED_FIELDS = []

    # Email-only manager; replaces AbstractUser's username-based one, whose type the stubs expect here.
    objects = UserManager()  # pyright: ignore[reportAssignmentType]

    # The stubs type AbstractUser.Meta with plain-str verbose names; a fresh Meta with lazy translations is correct Django.
    class Meta:  # pyright: ignore[reportIncompatibleVariableOverride]
        verbose_name = _("user")
        verbose_name_plural = _("users")
        constraints = [models.UniqueConstraint(Lower("email"), name="accounts_user_unique_email_ignoring_case")]

    def __str__(self):
        """Return the email address."""
        return self.email
