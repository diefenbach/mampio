"""The email-only user model, the personal API token, and the access tokens of app devices."""

import hashlib
import secrets
from typing import TYPE_CHECKING, Any, ClassVar, Self

from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.db import models, transaction
from django.db.models.functions import Lower
from django.utils.translation import gettext_lazy as _

if TYPE_CHECKING:
    # Django adds the reverse relations at runtime; these declarations tell the type checker.
    from django.db.models.fields.related_descriptors import RelatedManager

    from mampio.models import Article, Department, IdempotencyRecord, MealPlanEntry, Recipe, ShoppingList, Tombstone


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
        tombstones: "RelatedManager[Tombstone]"
        device_tokens: "RelatedManager[DeviceToken]"
        api_token: "ApiToken"
        idempotency_records: "RelatedManager[IdempotencyRecord]"
        # AbstractBaseUser's raw password between set_password() and save(), which the stubs leave out.
        _password: str | None

    # Sign-in is by email; removing AbstractUser's username field is not something the stubs can describe.
    username = None  # pyright: ignore[reportAssignmentType]
    email = models.EmailField(_("email address"), unique=True)
    # The meals (MealPlanEntry.Meal values) the planner, the home page and the week's shopping list use; read
    # through services.planned_meals. A database default, so that the previous image, running again after a
    # failed deploy, can still create users.
    planned_meals = models.JSONField(_("planned meals"), db_default=["breakfast", "lunch", "dinner"])
    # Unused since the home page's "add a passkey" hint is gone. The column stays for now: a deploy migrates while the
    # previous image still runs, and that image reads it with every user.
    passkey_hint_dismissed = models.BooleanField(_("passkey hint dismissed"), db_default=False)
    # How many recipe pictures the user may generate per calendar day; the operator changes it in the Django
    # admin. Read through services.generated_pictures_left. A database default as for planned_meals.
    generated_pictures_per_day = models.PositiveSmallIntegerField(
        _("generated pictures per day"), db_default=3, help_text=_("0 means the user cannot generate pictures.")
    )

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

    def save(self, **kwargs: Any) -> None:
        """Save the user; a new password also deletes the personal API token and the tokens of all app devices.

        Whoever got hold of a token must not keep access once the password changes. Django itself ends the
        sessions of other browsers. Here rather than in a view or signal, so that a reset, a change on the web or
        in the app, the Django admin and `manage.py changepassword` all do it.
        """
        # Django's marker for a new password; not set when signing in only stores a stronger hash of the same one.
        password_changed = self._password is not None
        with transaction.atomic():
            super().save(**kwargs)
            if password_changed:
                ApiToken.objects.filter(user=self).delete()
                self.device_tokens.all().delete()


class HashedToken(models.Model):
    """A secret that signs requests in as its user. Only its SHA-256 hash is stored, so the database holds no token.

    The tokens are long and random, so a plain hash is enough: nobody can guess them from it.
    """

    if TYPE_CHECKING:
        # Every subclass has it, as a foreign key or one-to-one.
        user: models.ForeignKey[User]
        objects: ClassVar[models.Manager[Self]]

    key_hash = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        abstract = True

    @staticmethod
    def hash_key(key: str) -> str:
        """Return the hex SHA-256 hash under which a token is stored."""
        return hashlib.sha256(key.encode()).hexdigest()

    @classmethod
    def user_for_key(cls, key: str) -> User | None:
        """Return the active user a token belongs to, or None for an unknown or revoked token."""
        token = cls.objects.select_related("user").filter(key_hash=cls.hash_key(key)).first()
        if token is None or not token.user.is_active:
            return None
        return token.user


class ApiToken(HashedToken):
    """The user's one personal token for the REST API and the MCP server (docs/adr/0022-api-token-stored-as-a-hash.md)."""

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="api_token")

    class Meta(HashedToken.Meta):
        verbose_name = _("API token")
        verbose_name_plural = _("API tokens")

    def __str__(self):
        """Return whose token it is."""
        return str(self.user)

    @classmethod
    def issue(cls, user: User) -> str:
        """Give the user a new token and return it; the one before stops working. It cannot be read again later."""
        key = secrets.token_hex(20)
        with transaction.atomic():
            cls.objects.filter(user=user).delete()
            cls.objects.create(user=user, key_hash=cls.hash_key(key))
        return key


class DeviceToken(HashedToken):
    """The access token of one signed-in app device for the REST API (docs/adr/0012-native-app-sync-and-device-tokens.md).

    Issued by the headless sign-in (accounts.tokens.DeviceTokenStrategy); shown once, in the sign-in response.
    """

    PREFIX = "mpa_"
    NAME_LIMIT = 100

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="device_tokens")
    name = models.CharField(_("device"), max_length=NAME_LIMIT, blank=True)

    class Meta(HashedToken.Meta):
        verbose_name = _("device token")
        verbose_name_plural = _("device tokens")

    def __str__(self):
        """Return the device name, or the creation time when the device sent none."""
        return self.name or self.created_at.isoformat()

    @classmethod
    def issue(cls, user: User, name: str = "") -> str:
        """Create a token for the user's device and return it; only its hash is stored."""
        key = cls.PREFIX + secrets.token_urlsafe(32)
        cls.objects.create(user=user, key_hash=cls.hash_key(key), name=name.strip()[: cls.NAME_LIMIT])
        return key
