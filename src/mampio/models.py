"""Data model: shopping lists with items, articles and departments, recipes with ingredients and steps,
the meal plan, and the tombstones of deleted records for the app's change feed. Every record belongs to one user.
"""

from typing import TYPE_CHECKING

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.validators import MaxValueValidator, MinValueValidator, URLValidator
from django.db import models, transaction
from django.db.models import F
from django.db.models.functions import Lower
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from .validation import SERVINGS_LIMIT

if TYPE_CHECKING:
    # Django adds reverse relations and `<field>_id` attributes at runtime; these declarations tell the type checker.
    from django.db.models.fields.related_descriptors import RelatedManager



def lock_owner_positions(user_id: int) -> None:
    """Lock the user's row so writers that shift this user's list or recipe positions take turns.

    Must run inside the transaction that shifts and inserts, before the shift. It works even when the
    user has no records to lock yet. NO KEY, because a plain FOR UPDATE also blocks the foreign key check of every
    row inserted for this user: a writer that holds a list and adds an article would deadlock with the lock's holder.
    """
    get_user_model().objects.select_for_update(no_key=True).only("pk").get(pk=user_id)


def _place_new_record_first(instance):
    """Shift this user's existing records down so a new one without a position is stored first.

    Must run inside the transaction that inserts the record; it takes the owner lock first.
    """
    if not instance._state.adding or instance.position:
        return
    lock_owner_positions(instance.user_id)
    type(instance).objects.filter(user_id=instance.user_id).update(
        position=F("position") + 1, updated_at=timezone.now()
    )
    instance.position = 1


class ShoppingList(models.Model):
    """A dated shopping list belonging to one user."""

    if TYPE_CHECKING:
        items: "RelatedManager[ShoppingItem]"
        user_id: int

    class Icon(models.TextChoices):
        """Icon shown on the list card. New lists use the basket."""

        BASKET = "basket", _("Basket")
        CART = "cart", _("Cart")
        BAG = "bag", _("Bag")
        EGG = "egg", _("Fried egg")
        CUP = "cup", _("Drink")
        APPLE = "apple", _("Apple")
        COOKIE = "cookie", _("Cookie")
        CAKE = "cake", _("Cake")
        DROPLET = "droplet", _("Drop")
        FLOWER = "flower", _("Flower")
        FIRE = "fire", _("Flame")
        SNOW = "snow", _("Frozen")
        HOUSE = "house", _("Home")
        GIFT = "gift", _("Gift")
        HEART = "heart", _("Heart")

    ICON_CLASSES: dict[str, str] = {
        Icon.BASKET: "bi-basket",
        Icon.CART: "bi-cart",
        Icon.BAG: "bi-bag",
        Icon.EGG: "bi-egg-fried",
        Icon.CUP: "bi-cup-hot",
        Icon.APPLE: "bi-apple",
        Icon.COOKIE: "bi-cookie",
        Icon.CAKE: "bi-cake2",
        Icon.DROPLET: "bi-droplet",
        Icon.FLOWER: "bi-flower1",
        Icon.FIRE: "bi-fire",
        Icon.SNOW: "bi-snow",
        Icon.HOUSE: "bi-house",
        Icon.GIFT: "bi-gift",
        Icon.HEART: "bi-heart",
    }

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="shopping_lists"
    )
    title = models.CharField(_("title"), max_length=255)
    icon = models.CharField(_("icon"), max_length=20, choices=Icon.choices, default=Icon.BASKET)
    date = models.DateField(_("date"), default=timezone.localdate)
    hide_completed_items = models.BooleanField(_("hide completed items"), default=False)
    position = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("position", "id")
        verbose_name = _("shopping list")
        verbose_name_plural = _("shopping lists")

    def __str__(self):
        """Return the title."""
        return self.title

    @property
    def icon_class(self) -> str:
        """Bootstrap Icons class for this list, falling back to the basket."""
        return self.ICON_CLASSES.get(self.icon, self.ICON_CLASSES[self.Icon.BASKET])

    def save(self, *args, **kwargs):
        """Save; a new list is placed first and the user's other lists move down, in one transaction.
        """
        with transaction.atomic():
            _place_new_record_first(self)
            return super().save(*args, **kwargs)


class Department(models.Model):
    """A user-owned supermarket department referenced by their articles and list entries."""

    if TYPE_CHECKING:
        items: "RelatedManager[ShoppingItem]"
        articles: "RelatedManager[Article]"
        user_id: int

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="departments")
    code = models.SlugField(_("code"), max_length=20)
    name = models.CharField(_("name"), max_length=100)
    position = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("position", "id")
        verbose_name = _("Department")
        verbose_name_plural = _("Departments")
        constraints = [models.UniqueConstraint(fields=("user", "code"), name="shopping_department_unique_code_per_user")]

    def __str__(self):
        """Return the name, translated when it is one of the default departments."""
        return str(_(self.name))


class DepartmentReference:
    """Mixin for models with an optional `department` foreign key (ShoppingItem, Article)."""

    @property
    def department_code(self) -> str:
        """Stable code used by forms, JSON and MCP; an empty string means unassigned."""
        # The models using this mixin define `department`; the mixin alone cannot declare it for the type checker.
        return self.department.code if self.department_id else ""  # pyright: ignore[reportAttributeAccessIssue]


class ShoppingItem(DepartmentReference, models.Model):
    """One line on a shopping list."""

    if TYPE_CHECKING:
        shopping_list_id: int
        department_id: int | None

    shopping_list = models.ForeignKey(ShoppingList, on_delete=models.CASCADE, related_name="items")
    name = models.CharField(_("item"), max_length=255)
    department = models.ForeignKey(
        Department, verbose_name=_("Department"), on_delete=models.SET_NULL,
        null=True, blank=True, related_name="items",
    )
    quantity = models.CharField(_("quantity"), max_length=100, blank=True)
    checked = models.BooleanField(_("completed"), default=False)
    position = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("position", "id")
        verbose_name = _("shopping item")
        verbose_name_plural = _("shopping items")

    def __str__(self):
        """Return the item name."""
        return self.name


class Article(DepartmentReference, models.Model):
    """A saved item name suggested while filling a shopping list."""

    if TYPE_CHECKING:
        department_id: int | None
        user_id: int

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="articles"
    )
    name = models.CharField(_("article"), max_length=255)
    department = models.ForeignKey(
        Department, verbose_name=_("Department"), on_delete=models.SET_NULL,
        null=True, blank=True, related_name="articles",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("name", "id")
        verbose_name = _("article")
        verbose_name_plural = _("articles")
        constraints = [
            models.UniqueConstraint(
                Lower("name"), "user", name="shopping_article_unique_name_per_user"
            ),
        ]

    def __str__(self):
        """Return the article name."""
        return self.name


class Recipe(models.Model):
    """A recipe belonging to one user. Empty nutrition fields mean the value is unknown."""

    if TYPE_CHECKING:
        ingredients: "RelatedManager[RecipeIngredient]"
        steps: "RelatedManager[RecipeStep]"
        meal_plan_entries: "RelatedManager[MealPlanEntry]"
        user_id: int

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="recipes"
    )
    title = models.CharField(_("title"), max_length=255)
    description = models.TextField(_("description"), blank=True)
    is_favorite = models.BooleanField(_("favorite"), default=False)
    image = models.ImageField(_("image"), upload_to="recipes/", blank=True)
    # The picture was generated by an AI model (services.generate_recipe_image), not uploaded or downloaded.
    image_ai_generated = models.BooleanField(default=False, db_default=False, editable=False)
    image_url = models.URLField(
        _("image URL"),
        max_length=500,
        blank=True,
        validators=[URLValidator(schemes=["http", "https"])],
    )
    calories = models.PositiveIntegerField(_("calories"), null=True, blank=True)
    protein = models.PositiveIntegerField(_("protein"), null=True, blank=True)
    carbohydrates = models.PositiveIntegerField(_("carbohydrates"), null=True, blank=True)
    fiber = models.PositiveIntegerField(_("fiber"), null=True, blank=True)
    fat = models.PositiveIntegerField(_("fat"), null=True, blank=True)
    preparation_minutes = models.PositiveIntegerField(_("preparation time"), null=True, blank=True)
    servings = models.PositiveSmallIntegerField(
        _("servings"),
        null=True,
        blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(SERVINGS_LIMIT)],
    )
    position = models.PositiveIntegerField(default=0)
    # Set while the owner shares the recipe: the secret part of its public link /r/<token>/.
    share_token = models.CharField(max_length=32, null=True, blank=True, unique=True, editable=False)
    # Whether the public page shows the picture; services.public_picture_url decides which pictures it may show at all.
    share_picture = models.BooleanField(default=True, db_default=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("position", "id")
        verbose_name = _("recipe")
        verbose_name_plural = _("recipes")

    def __str__(self):
        """Return the title."""
        return self.title

    def save(self, *args, **kwargs):
        """Save; a new recipe is placed first and the user's other recipes move down, in one
        transaction.
        """
        with transaction.atomic():
            _place_new_record_first(self)
            return super().save(*args, **kwargs)

    # Not a database field: the reason the last image download failed during this request, for
    # the API and MCP response (set by services.download_recipe_image).
    image_download_error = ""

    @property
    def picture_url(self) -> str:
        """URL of the stored image (uploaded or downloaded), or "" for the placeholder."""
        if self.image:
            return self.image.url
        return ""


class GeneratedPicture(models.Model):
    """One picture generated by AI, counted against the daily limits (services.generate_recipe_image)."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="generated_pictures")
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    def __str__(self):
        """Return when the picture was generated."""
        return self.created_at.isoformat()


class MealPlanEntry(models.Model):
    """One recipe assigned to a meal of a calendar day for meal planning."""

    class Meal(models.TextChoices):
        """The meals of a day, in the order the planner shows them."""

        BREAKFAST = "breakfast", _("Breakfast")
        LUNCH = "lunch", _("Lunch")
        DINNER = "dinner", _("Dinner")

    if TYPE_CHECKING:
        recipe_id: int | None
        user_id: int

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="meal_plan_entries"
    )
    date = models.DateField(_("date"))
    meal = models.CharField(_("meal"), max_length=20, choices=Meal.choices, default=Meal.DINNER)
    recipe = models.ForeignKey(
        Recipe,
        on_delete=models.CASCADE,
        related_name="meal_plan_entries",
        null=True,
        blank=True,
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("date",)
        verbose_name = _("meal plan entry")
        verbose_name_plural = _("meal plan entries")
        constraints = [
            models.UniqueConstraint(
                fields=("user", "date", "meal"), name="mampio_mealplanentry_unique_user_date_meal"
            ),
        ]

    def __str__(self):
        """Return the date, the meal and the planned recipe id."""
        return f"{self.date} {self.meal}: {self.recipe_id}"


class RecipeIngredient(models.Model):
    """One ingredient line of a recipe."""

    recipe = models.ForeignKey(Recipe, on_delete=models.CASCADE, related_name="ingredients")
    name = models.CharField(_("ingredient"), max_length=255)
    quantity = models.CharField(_("quantity"), max_length=100, blank=True)
    position = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ("position", "id")
        verbose_name = _("ingredient")
        verbose_name_plural = _("ingredients")

    def __str__(self):
        """Return the ingredient name."""
        return self.name


class RecipeStep(models.Model):
    """One preparation step of a recipe."""

    recipe = models.ForeignKey(Recipe, on_delete=models.CASCADE, related_name="steps")
    text = models.TextField(_("step"))
    position = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ("position", "id")
        verbose_name = _("step")
        verbose_name_plural = _("steps")

    def __str__(self):
        """Return the step text."""
        return self.text


class Tombstone(models.Model):
    """The record of a deleted list, item, department, article, recipe or meal plan entry, for the app's change feed.

    Written by the post_delete signals in mampio.signals, so every way of deleting leaves one, except deleting the
    whole account. Kept for TOMBSTONE_RETENTION in services; the change feed and the nightly command
    `delete_expired_sync_data` remove older ones (docs/sync.md).
    """

    class Type(models.TextChoices):
        """The kinds of deleted records, as named in the change feed."""

        SHOPPING_LIST = "shopping_list"
        SHOPPING_ITEM = "shopping_item"
        DEPARTMENT = "department"
        ARTICLE = "article"
        RECIPE = "recipe"
        MEAL_PLAN_ENTRY = "meal_plan_entry"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="tombstones")
    type = models.CharField(max_length=30, choices=Type.choices)
    object_id = models.BigIntegerField()
    deleted_at = models.DateTimeField(default=timezone.now)

    class Meta:
        indexes = [models.Index(fields=("user", "deleted_at"), name="mampio_tombstone_user_deleted")]

    def __str__(self):
        """Return the type and id of the deleted record."""
        return f"{self.type} {self.object_id}"


class IdempotencyRecord(models.Model):
    """The first response to an API write sent with an `Idempotency-Key`, so a retry gets it again (docs/sync.md).

    `status_code` is empty only inside the first request's transaction. Written and read by mampio.api.idempotency;
    records older than IDEMPOTENCY_RETENTION in services are removed when the user sends the next key and by the nightly
    command `delete_expired_sync_data`.
    """

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="idempotency_records")
    key = models.CharField(max_length=255)
    # SHA-256 of method, path and body: the same key for another request is refused.
    fingerprint = models.CharField(max_length=64)
    status_code = models.PositiveSmallIntegerField(null=True)
    body = models.JSONField(null=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("user", "key"), name="mampio_idempotency_unique_key_per_user"),
        ]

    def __str__(self):
        """Return the key."""
        return self.key
