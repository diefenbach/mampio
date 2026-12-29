"""Business operations shared by the web UI, the REST API, and MCP.

Every function takes the acting user and only reads or changes that user's records; another user's
id behaves as if it did not exist (ObjectNotFoundError). Invalid input raises ServiceError with a
stable code.
"""

import logging
import re
import secrets
import time
import unicodedata
from collections import Counter
from difflib import SequenceMatcher
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from datetime import date, datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from functools import cache
from typing import Any, Literal, TypedDict
from uuid import uuid4

from allauth.socialaccount.models import SocialAccount
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.db import IntegrityError, transaction
from django.db.models.fields.files import FieldFile
from django.db.models import CharField, Exists, F, Manager, Max, Model, OuterRef, Q, QuerySet, Sum
from django.db.models.functions import Length
from django.utils import timezone
from django.utils.text import slugify
from django.utils.translation import gettext as _, override

from accounts.apple import revoke_apple_access
from accounts.models import ApiToken, DeviceToken, User

from .departments import DEFAULT_DEPARTMENTS
from .quantities import scale_quantity
from .image_download import MAX_BYTES as MAX_IMAGE_BYTES, ImageDownloadError, NotAnImageError, download_image, reencode_image
from .image_generation import ImageGenerationError, generate_image, recipe_image_prompt
from .errors import (
    ObjectNotFoundError, QuantityOverflowError, RecordLimitError, SelectionMismatchError, ServiceError,
    TooManyRequestsError,
)
from .validation import (
    NAME_LIMIT, QUANTITY_LIMIT, RECIPE_FIELDS, COUNT_LIMIT, DEFAULT_LIST_LIMIT, MAX_LIST_LIMIT,
    USER_ARTICLES_LIMIT, USER_DEPARTMENTS_LIMIT, USER_ITEMS_LIMIT, USER_LISTS_LIMIT,
    USER_RECIPES_LIMIT, USER_RECIPE_LINES_LIMIT, check_import_size, check_list_size, clean_recipe_changes, clean_servings, clean_text,
)
from .workload import count_user_work, picture_slot
from .models import (
    Article,
    Department,
    GeneratedPicture,
    IdempotencyRecord,
    MealPlanEntry,
    Recipe,
    RecipeIngredient,
    RecipeStep,
    ShoppingItem,
    ShoppingList,
    Tombstone,
    lock_owner_positions,
)
from . import presenters

logger = logging.getLogger(__name__)

# Images downloaded from a recipe's image URL are stored in this folder, so they can be told apart
# from uploaded images (an upload's name never contains a slash) and removed when the URL is cleared
# or changes.
DOWNLOADED_IMAGE_DIR = "recipes/downloaded/"
# The editor accepts larger files than the API and MCP, so phone photos fit; nginx refuses larger requests anyway.
MAX_FORM_IMAGE_BYTES = 20 * 1024 * 1024
# Images uploaded through the API or MCP go where the editor's uploads go (Recipe.image upload_to).
UPLOADED_IMAGE_DIR = "recipes/"
# Generated pictures cost money: the limit of all users together per calendar day. Each user's own limit is
# User.generated_pictures_per_day.
GENERATED_PICTURES_TOTAL = 50
# One import downloads at most this many pictures, in at most this many seconds: together with the rest of the
# request it must stay below gunicorn's 30 s worker timeout.
IMPORT_DOWNLOADS = 20
IMPORT_DOWNLOAD_SECONDS = 15.0
# How long an upload waits for a picture slot (mampio.workload) before it is refused.
UPLOAD_SLOT_WAIT = 5.0

_QUANTITY_AMOUNT = re.compile(r"^(\d+(?:[.,]\d+)?)\s*([^\d/–-]*)$")
_INGREDIENT_AMOUNT = r"\d+(?:[.,]\d+)?(?:/\d+)?(?:\s*[-–]\s*\d+(?:[.,]\d+)?)?"
_LEADING_INGREDIENT = re.compile(
    rf"^(?P<amount>{_INGREDIENT_AMOUNT})(?:\s+(?P<second>\S+))?(?:\s+(?P<rest>.+))?$"
)
_TRAILING_INGREDIENT = re.compile(
    rf"^(?P<name>.+?)\s+(?P<amount>{_INGREDIENT_AMOUNT})(?:\s+(?P<unit>\S+))?$"
)


def _normalized_name(name: str) -> str:
    """Collapse whitespace so names compare and store consistently."""
    return " ".join(name.split())


def _quantity_parts(quantity: str) -> list[str]:
    """Split a stored quantity on ', ' into the pieces that can be merged."""
    return [part.strip() for part in (quantity or "").split(", ") if part.strip()]


def _format_amount(number: Decimal, separator: str) -> str:
    """Render a summed amount, keeping a comma when the input used one."""
    if number == number.to_integral_value():
        return str(number.to_integral_value())
    text = format(number, "f").rstrip("0").rstrip(".")
    if separator == ",":
        text = text.replace(".", ",")
    return text


def _merge_quantities(quantity_entries: Sequence[str]) -> str:
    """Add amounts that share a unit and keep other text in its original order."""
    entries = []
    amounts = {}
    seen_text = set()
    for part in quantity_entries:
        part = part.strip()
        if not part:
            continue
        text_key = part.casefold()
        match = _QUANTITY_AMOUNT.match(part)
        if match is None:
            # Unsupported numeric expressions retain each contribution, including
            # identical fractions/ranges from repeated recipe additions.
            if not part[0].isdigit() and text_key in seen_text:
                continue
            seen_text.add(text_key)
            entries.append(("text", part))
            continue
        number_text, unit = match.group(1), match.group(2).strip()
        number = Decimal(number_text.replace(",", "."))
        normalized_unit = unit.casefold().rstrip(".")
        key = normalized_unit
        existing = amounts.get(key)
        if existing is None:
            amounts[key] = {
                "total": number,
                "unit": unit,
                "separator": "," if "," in number_text else ".",
            }
            entries.append(("amount", key))
        else:
            existing["total"] += number
    rendered = []
    for kind, value in entries:
        if kind == "text":
            rendered.append(value)
            continue
        amount = amounts[value]
        number = _format_amount(amount["total"], amount["separator"])
        rendered.append(f"{number} {amount['unit']}".strip())
    return ", ".join(rendered)


def seed_default_departments(user: User, *, using: str = "default") -> None:
    """Create the starter catalogue once when a new account is created."""
    Department.objects.using(using).bulk_create([
        Department(user_id=user.pk, code=code, name=name, position=position)
        for position, (code, name) in enumerate(DEFAULT_DEPARTMENTS, start=1)
    ])


class DepartmentResolutionError(ServiceError):
    """A department needs an explicit choice; approximate matches never authorize a write."""

    def __init__(self, query: str, *, ambiguous: bool = False, candidates: list[dict] | None = None):
        self.query = query
        self.code = "department_ambiguous" if ambiguous else "department_not_found"
        self.candidates = candidates or []
        message = (_("Invalid department. More than one department matches; choose a saved code.")
                   if ambiguous else _("Invalid department. No exact match was found; choose a saved code."))
        super().__init__(str(message))

    def as_dict(self) -> dict:
        """Return the error as JSON-ready data, including the query and the candidate departments to
        choose from.
        """
        return {"code": self.code, "query": self.query, "message": str(self), "candidates": self.candidates}


def department_data(department: Department) -> dict:
    """Public department metadata; ownership is established before calling this function."""
    return {"id": department.pk, "code": department.code, "name": department.name, "label": str(department)}


def _owned_record(queryset, pk: int, message):
    record = queryset.filter(pk=pk).first()
    if record is None:
        raise ObjectNotFoundError(message)
    return record


def get_owned_recipe(user: User, *, recipe_id: int) -> Recipe:
    """Return the user's recipe with its ingredients and steps. Raises ObjectNotFoundError for unknown
    or foreign ids.
    """
    return _owned_record(user.recipes.prefetch_related("ingredients", "steps"), recipe_id, _("Recipe not found."))


def get_owned_shopping_list(user: User, *, list_id: int) -> ShoppingList:
    """Return the user's shopping list with its items. Raises ObjectNotFoundError for unknown or
    foreign ids.
    """
    return _owned_record(user.shopping_lists.prefetch_related("items__department"), list_id, _("Shopping list not found."))


def get_owned_shopping_item(user: User, *, item_id: int) -> ShoppingItem:
    """Return an item on one of the user's lists. Raises ObjectNotFoundError for unknown or foreign
    ids.
    """
    return _owned_record(ShoppingItem.objects.filter(shopping_list__user=user).select_related("department"), item_id, _("Item not found."))


def get_owned_article(user: User, *, article_id: int) -> Article:
    """Return the user's article with its department. Raises ObjectNotFoundError for unknown or foreign
    ids.
    """
    return _owned_record(user.articles.select_related("department"), article_id, _("Article not found."))


def get_owned_department(user: User, *, department_id: int) -> Department:
    """Return the user's department. Raises ObjectNotFoundError for unknown or foreign ids."""
    return _owned_record(user.departments.all(), department_id, _("Department not found."))


def delete_owned_recipe(user: User, *, recipe_id: int) -> None:
    """Delete the owned recipe with its children and existing planner references."""
    count, _details = user.recipes.filter(pk=recipe_id).delete()
    if not count:
        raise ObjectNotFoundError(_("Recipe not found."))


def delete_owned_shopping_list(user: User, *, list_id: int) -> None:
    """Delete the owned list and entries, retaining saved articles and recipes."""
    count, _details = user.shopping_lists.filter(pk=list_id).delete()
    if not count:
        raise ObjectNotFoundError(_("Shopping list not found."))


def _collection_window(q, limit, offset):
    q = clean_text(q, field="q", limit=NAME_LIMIT, normalize=True)
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_LIST_LIMIT:
        raise ServiceError(_("Choose a limit between 1 and %(maximum)d.") % {"maximum": MAX_LIST_LIMIT}, field="limit")
    if isinstance(offset, bool) or not isinstance(offset, int) or not 0 <= offset <= COUNT_LIMIT:
        raise ServiceError(_("Choose an offset between 0 and %(maximum)d.") % {"maximum": COUNT_LIMIT}, field="offset")
    return q, slice(offset, offset + limit)


def search_recipes(recipes: QuerySet[Recipe], q: str) -> QuerySet[Recipe]:
    """Narrow `recipes` to those matching every word of `q` in title, description, or an ingredient name.

    Each recipe appears at most once, however many of its ingredients match.
    """
    for term in q.split():
        ingredients = RecipeIngredient.objects.filter(recipe_id=OuterRef("pk"), name__icontains=term)
        recipes = recipes.filter(Q(title__icontains=term) | Q(description__icontains=term) | Q(Exists(ingredients)))
    return recipes


def query_owned_recipes(user, *, q="", is_favorite=None, limit=DEFAULT_LIST_LIMIT, offset=0, summary=False):
    """Return one page of the user's recipes matching every word of `q` in title, description, or an
    ingredient.

    Optionally only favourites or non-favourites. Raises ServiceError for an invalid query, limit,
    or offset.
    """
    q, window = _collection_window(q, limit, offset)
    recipes = user.recipes.all()
    if is_favorite is not None:
        recipes = recipes.filter(is_favorite=is_favorite)
    recipes = search_recipes(recipes, q)
    if not summary:
        recipes = recipes.prefetch_related("ingredients", "steps")
    return recipes[window]


def query_owned_shopping_lists(user, *, q="", date_from=None, date_to=None, limit=DEFAULT_LIST_LIMIT, offset=0, summary=False):
    """Return one page of the user's lists whose title contains every word of `q`, optionally within a
    date range.

    Raises ServiceError for an invalid query, limit, offset, or a start date after the end date.
    """
    q, window = _collection_window(q, limit, offset)
    if date_from is not None and date_to is not None and date_from > date_to:
        raise ServiceError(_("Start date must not be after end date."), field="date_from")
    lists = user.shopping_lists.all()
    for term in q.split():
        lists = lists.filter(title__icontains=term)
    if date_from is not None:
        lists = lists.filter(date__gte=date_from)
    if date_to is not None:
        lists = lists.filter(date__lte=date_to)
    if not summary:
        lists = lists.prefetch_related("items__department")
    return lists[window]


def query_owned_shopping_items(user, *, q="", checked=None, list_id=None, limit=DEFAULT_LIST_LIMIT, offset=0):
    """Return one page of items on the user's lists matching every word of `q`, optionally of one list
    or check state.

    Raises ObjectNotFoundError for a foreign list id and ServiceError for invalid paging.
    """
    q, window = _collection_window(q, limit, offset)
    items = ShoppingItem.objects.filter(shopping_list__user=user).select_related("department")
    if list_id is not None:
        if not user.shopping_lists.filter(pk=list_id).exists():
            raise ObjectNotFoundError(_("Shopping list not found."))
        items = items.filter(shopping_list_id=list_id)
    if checked is not None:
        items = items.filter(checked=checked)
    for term in q.split():
        items = items.filter(name__icontains=term)
    return items[window]


def query_owned_articles(user, *, q="", department=None, limit=DEFAULT_LIST_LIMIT, offset=0):
    """Return one page of the user's articles matching every word of `q`, optionally in one department.

    The department is resolved like everywhere else, so an unknown or ambiguous one raises
    DepartmentResolutionError.
    """
    q, window = _collection_window(q, limit, offset)
    articles = user.articles.select_related("department")
    if department is not None:
        articles = articles.filter(department=resolve_department(user, department))
    for term in q.split():
        articles = articles.filter(name__icontains=term)
    return articles[window]


def list_department_data(user: User, *, q="", limit=DEFAULT_LIST_LIMIT, offset=0) -> list[dict]:
    """List only this user's departments, sorted by the displayed label."""
    q, window = _collection_window(q, limit, offset)

    def sort_key(department):
        label = unicodedata.normalize("NFKD", str(department).casefold())
        return "".join(character for character in label if not unicodedata.combining(character))

    records = [department_data(department) for department in sorted(user.departments.all(), key=sort_key)]
    terms = _department_match_key(q).split()
    if terms:
        records = [record for record in records if all(term in _department_match_key(
            " ".join((record["code"], record["name"], record["label"]))) for term in terms)]
    return records[window]


def _department_match_key(value: str) -> str:
    text = unicodedata.normalize("NFKC", value).casefold()
    text = text.translate(str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue"}))
    text = unicodedata.normalize("NFKD", text)
    text = "".join(character for character in text if not unicodedata.combining(character))
    text = re.sub(r"[&+/]", " and ", text)
    words = re.findall(r"[^\W_]+", text)
    return " ".join("and" if word == "und" else word for word in words)


def resolve_department(user: User, value: Department | str | None, *, suggest: bool = True) -> Department | None:
    """Resolve owned codes or unambiguous names; return suggestions instead of guessing.

    Finding similar names is slow; suggest=False leaves the suggestions out of the error.
    """
    if value is None or value == "":
        return None
    if isinstance(value, Department):
        if value.user_id != user.pk:
            raise DepartmentResolutionError(value.code)
        try:
            return user.departments.get(pk=value.pk)
        except Department.DoesNotExist:
            raise DepartmentResolutionError(value.code) from None
    query = value.strip()
    if not query:
        return None
    exact = user.departments.filter(code=query).first()
    if exact is not None:
        return exact
    departments = list(user.departments.all())
    names = {department.pk: {department.code, department.name} for department in departments}
    for language, label in settings.LANGUAGES:
        with override(language):
            for department in departments:
                names[department.pk].add(str(department))
    keys = {pk: {_department_match_key(name) for name in variants} for pk, variants in names.items()}
    query_key = _department_match_key(query)
    matches = [department for department in departments if query_key and query_key in keys[department.pk]]

    def candidate(department):
        return {key: value for key, value in department_data(department).items() if key != "id"}

    if len(matches) == 1:
        return matches[0]
    if matches:
        raise DepartmentResolutionError(query, ambiguous=True, candidates=[candidate(department) for department in matches])
    if not suggest:
        raise DepartmentResolutionError(query)
    ranked = []
    query_words = [word for word in query_key.split() if word != "and"]
    for department in departments:
        score = 0.0
        for key in keys[department.pk]:
            score = max(score, SequenceMatcher(None, query_key, key, autojunk=False).ratio())
            if query_words and all(len(word) >= 3 and any(part.startswith(word) for part in key.split()) for word in query_words):
                score = max(score, 0.65)
        if query_key and score >= 0.45:
            ranked.append((score, department))
    ranked.sort(key=lambda entry: (-entry[0], str(entry[1]).casefold(), entry[1].code))
    raise DepartmentResolutionError(query, candidates=[candidate(department) for score, department in ranked[:5]])


def remember_article(user: User, name: str, department: Department | str | None = None) -> Article | None:
    """Store the item name for later suggestions, reusing a case-insensitive match.

    Returns None, and stores nothing, for a blank name or a new one beyond USER_ARTICLES_LIMIT.
    """
    resolved_department = resolve_department(user, department)
    name = _normalized_name(name)
    if not name:
        return None
    existing = user.articles.filter(name__iexact=name).order_by("id").first()
    if existing is not None:
        if department is not None and existing.department_id != (resolved_department.pk if resolved_department else None):
            existing.department = resolved_department
            existing.save(update_fields=["department", "updated_at"])
        return existing
    if user.articles.count() >= USER_ARTICLES_LIMIT:
        return None  # a suggestion less is better than a shopping-list item that cannot be added
    try:
        with transaction.atomic():
            return user.articles.create(name=name, department=resolved_department)
    except IntegrityError:
        existing = user.articles.filter(name__iexact=name).order_by("id").first()
        if existing is None:
            raise
        return remember_article(user, name, department)


def save_article(user: User, name: str, article: Article | None = None,
                 department: Department | str | None = None) -> Article:
    """Create an article, or rename the given one."""
    name = _normalized_name(name)
    if article is None:
        return user.articles.create(name=name, department=resolve_department(user, department))
    article.name = name
    if department is not None:
        article.department = resolve_department(user, department)
    article.save(update_fields=["name", "department", "updated_at"])
    return article


def _lock_in_pk_order[M: Model](queryset: QuerySet[M]) -> list[M]:
    """Lock every row of a user's catalog in primary-key order and return the rows.

    Every catalog write takes these locks first and in the same order, so two concurrent writers queue
    for the first row instead of each holding a row the other needs (a PostgreSQL deadlock).
    """
    return list(queryset.select_for_update().order_by("pk"))


@transaction.atomic
def save_articles(user: User, records: Sequence[Mapping[str, Any]], deleted_ids: Sequence[int]) -> None:
    """Save an article draft atomically, permitting name swaps and name reuse after deletion."""
    existing = {article.pk: article for article in _lock_in_pk_order(user.articles.all())}
    departments = {department.code: department for department in user.departments.all()}
    ids = [record["id"] for record in records if record["id"] is not None]
    all_ids = [*ids, *deleted_ids]
    if len(all_ids) != len(set(all_ids)) or not set(all_ids) <= existing.keys():
        raise ServiceError(_("Invalid article selection."))
    names = {article.name.casefold() for pk, article in existing.items() if pk not in all_ids}
    changed = []
    for record in records:
        name = _normalized_name(record["name"])
        if not name:
            raise ServiceError(_("Enter an article name."))
        if name.casefold() in names:
            raise ServiceError(_("An article with this name already exists."))
        value = record["department"]
        target = departments.get(value) if isinstance(value, str) else None
        if target is None:
            target = resolve_department(user, value)
        names.add(name.casefold())
        article = existing.get(record["id"])
        if article is None or (article.name, article.department_id) != (name, target.pk if target else None):
            changed.append(record)
    added = sum(1 for record in records if record["id"] is None)
    if added and len(existing) - len(deleted_ids) + added > USER_ARTICLES_LIMIT:
        raise RecordLimitError(
            _("You can have at most %(limit)d saved articles. Delete some first.") % {"limit": USER_ARTICLES_LIMIT}
        )
    user.articles.filter(pk__in=deleted_ids).delete()
    # Free names before applying renames so two existing articles can exchange names.
    for record in changed:
        if record["id"] is not None:
            user.articles.filter(pk=record["id"]).update(name=f"__article_draft_{uuid4().hex}")
    for record in changed:
        save_article(user, record["name"], article=existing.get(record["id"]), department=record["department"] or "")


@transaction.atomic
def save_departments(user: User, records: Sequence[Mapping[str, Any]], deleted_ids: Sequence[int]) -> None:
    """Save only this user's department draft, keeping existing codes and references stable."""
    existing = {department.pk: department for department in _lock_in_pk_order(user.departments.all())}
    ids = [record["id"] for record in records if record["id"] is not None]
    all_ids = [*ids, *deleted_ids]
    if len(all_ids) != len(set(all_ids)) or not set(all_ids) <= existing.keys():
        raise ServiceError(_("Invalid department selection."))
    names = {department.name.casefold() for pk, department in existing.items() if pk not in all_ids}
    for record in records:
        name = _normalized_name(record["name"])
        if not name or len(name) > 100:
            raise ServiceError(_("Enter a department name."))
        if name.casefold() in names:
            raise ServiceError(_("A department with this name already exists."))
        names.add(name.casefold())
    added = sum(1 for record in records if record["id"] is None)
    if added and len(existing) - len(deleted_ids) + added > USER_DEPARTMENTS_LIMIT:
        raise RecordLimitError(
            _("You can have at most %(limit)d departments. Delete some first.") % {"limit": USER_DEPARTMENTS_LIMIT}
        )
    user.departments.filter(pk__in=deleted_ids).delete()
    codes = {department.code for pk, department in existing.items() if pk not in deleted_ids}
    position = max((department.position for department in existing.values()), default=0)
    for record in records:
        name = _normalized_name(record["name"])
        if record["id"] is not None:
            department = existing[record["id"]]
            if department.name != name:
                department.name = name
                department.save(update_fields=["name", "updated_at"])
        else:
            base = slugify(name)[:20] or "department"
            code, suffix = base, 2
            while code in codes:
                tail = f"-{suffix}"
                code = base[:20-len(tail)] + tail
                suffix += 1
            codes.add(code)
            position += 1
            user.departments.create(code=code, name=name, position=position)


def _checked_changes(changes: Mapping[str, Any], allowed: set[str]) -> dict[str, Any]:
    if set(changes) - allowed:
        raise ServiceError(_("Unsupported update field."))
    return dict(changes)


def _validate_update(instance: Model) -> None:
    try:
        instance.full_clean()
    except ValidationError as error:
        raise ServiceError(" ".join(error.messages)) from None


@transaction.atomic
def update_owned_shopping_item(user: User, *, item_id: int, changes: Mapping[str, Any]) -> ShoppingItem:
    """Replace supplied item fields without merging quantities or resetting checked state."""
    item = ShoppingItem.objects.select_for_update().filter(pk=item_id, shopping_list__user=user).first()
    if item is None:
        raise ObjectNotFoundError(_("Item not found."))
    values = _checked_changes(changes, {"name", "quantity", "department", "checked"})
    previous = (item.name, item.department_id)
    for field, value in values.items():
        if field == "department":
            value = resolve_department(user, value)
        elif field == "name":
            value = _normalized_name(value)
        setattr(item, field, value)
    _validate_update(item)
    if values:
        item.save(update_fields=[*values, "updated_at"])
        changed = previous != (item.name, item.department_id)
        if {"name", "quantity", "department"} & values.keys():
            remember_article(user, item.name, (item.department or "") if changed else None)
    return item


@transaction.atomic
def update_owned_shopping_list(user: User, *, list_id: int, changes: Mapping[str, Any]) -> ShoppingList:
    """Update list metadata; replace items only when explicitly supplied."""
    shopping_list = user.shopping_lists.select_for_update().filter(pk=list_id).first()
    if shopping_list is None:
        raise ObjectNotFoundError(_("Shopping list not found."))
    values = _checked_changes(changes, {"title", "date", "icon", "items"})
    items = values.pop("items", None)
    for field, value in values.items():
        if field == "title":
            value = _normalized_name(value)
        setattr(shopping_list, field, value)
    _validate_update(shopping_list)
    if values:
        shopping_list.save(update_fields=[*values, "updated_at"])
    if items is not None:
        shopping_list.items.all().delete()
        for position, record in enumerate(items, start=1):
            record = dict(record)
            create_item(shopping_list, position=record.pop("position", position), **record)
    return shopping_list


@transaction.atomic
def update_owned_article(user: User, *, article_id: int, changes: Mapping[str, Any]) -> Article:
    """Change an article default without rewriting existing shopping-list entries."""
    _lock_in_pk_order(user.articles.all())
    article = user.articles.filter(pk=article_id).first()
    if article is None:
        raise ObjectNotFoundError(_("Article not found."))
    values = _checked_changes(changes, {"name", "department"})
    name = _normalized_name(values.get("name", article.name))
    department = resolve_department(user, values["department"]) if "department" in values else article.department
    article.name, article.department = name, department
    _validate_update(article)
    if values:
        save_articles(user, [{"id": article.pk, "name": name, "department": department.code if department else ""}], [])
    return article


@transaction.atomic
def update_owned_department(user: User, *, department_id: int, changes: Mapping[str, Any]) -> Department:
    """Rename an owned department, preserving its stable code and all references."""
    _lock_in_pk_order(user.departments.all())
    department = user.departments.filter(pk=department_id).first()
    if department is None:
        raise ObjectNotFoundError(_("Department not found."))
    values = _checked_changes(changes, {"name"})
    if values:
        save_departments(user, [{"id": department.pk, "name": values["name"]}], [])
        department.refresh_from_db()
    return department


def set_owned_recipe_favorite(
    user: User, *, is_favorite: bool, recipe_id: int | None = None, recipe_title: str = "",
) -> Recipe:
    """Set an explicit favorite state, making retries safe."""
    if not isinstance(is_favorite, bool):
        raise ServiceError(_("Invalid request."))
    recipe = owned_recipe(user, recipe_id=recipe_id, title=recipe_title)
    recipe.is_favorite = is_favorite
    recipe.save(update_fields=["is_favorite", "updated_at"])
    return recipe


def share_recipe(user: User, *, recipe_id: int, share_picture: bool | None = None) -> Recipe:
    """Give one of the user's recipes a public read-only link; an already shared recipe keeps its link.

    `share_picture` says whether the public page shows the recipe's picture; None keeps the current choice.
    """
    if share_picture is not None:
        set_share_picture(user, recipe_id=recipe_id, share_picture=share_picture)
    recipe = owned_recipe(user, recipe_id=recipe_id)
    if not recipe.share_token:
        recipe.share_token = secrets.token_urlsafe(16)
        recipe.save(update_fields=["share_token"])
    return recipe


def set_share_picture(user: User, *, recipe_id: int, share_picture: bool) -> Recipe:
    """Choose whether the public page of the user's recipe shows its picture; neither starts nor stops sharing."""
    recipe = owned_recipe(user, recipe_id=recipe_id)
    recipe.share_picture = share_picture
    recipe.save(update_fields=["share_picture"])
    return recipe


def unshare_recipe(user: User, *, recipe_id: int) -> Recipe:
    """Stop sharing one of the user's recipes; its old public link no longer finds it."""
    recipe = owned_recipe(user, recipe_id=recipe_id)
    if recipe.share_token:
        recipe.share_token = None
        recipe.save(update_fields=["share_token"])
    return recipe


def api_token(user: User) -> ApiToken | None:
    """Return the record of the user's personal token for the API and the MCP server, or None; it has only the hash."""
    return ApiToken.objects.filter(user=user).first()


def create_api_token(user: User) -> str:
    """Give the user a new personal token and return it, the only time it can be read; an existing one stops working."""
    return ApiToken.issue(user)


def revoke_api_token(user: User) -> None:
    """Delete the user's personal token, so the API and the MCP server no longer accept it."""
    ApiToken.objects.filter(user=user).delete()


def sign_out_device(user: User, device_id: int) -> None:
    """Delete one of the user's app device tokens by its id, so that device is signed out of the API.

    Raises ObjectNotFoundError for an unknown id or another user's device.
    """
    count, _details = user.device_tokens.filter(pk=device_id).delete()
    if not count:
        raise ObjectNotFoundError(_("Device not found."))


def revoke_device_token(user: User, key: str) -> None:
    """Delete the user's app device token `key`, so the API no longer accepts it.

    Raises ServiceError when `key` is not one of the user's device tokens (for example the personal token).
    """
    count, _details = DeviceToken.objects.filter(user=user, key_hash=DeviceToken.hash_key(key)).delete()
    if not count:
        raise ServiceError(_("This request was not made with an app access token."))


def check_new_list(user: User, *, adding: int = 1) -> None:
    """Raise RecordLimitError when `adding` more shopping lists would exceed the user's limit."""
    if user.shopping_lists.count() + adding > USER_LISTS_LIMIT:
        raise RecordLimitError(
            _("You can have at most %(limit)d shopping lists. Delete some first.") % {"limit": USER_LISTS_LIMIT}
        )


def check_new_recipe(user: User, *, adding: int = 1) -> None:
    """Raise RecordLimitError when `adding` more recipes would exceed the user's limit."""
    if user.recipes.count() + adding > USER_RECIPES_LIMIT:
        raise RecordLimitError(
            _("You can have at most %(limit)d recipes. Delete some first.") % {"limit": USER_RECIPES_LIMIT}
        )


def check_recipe_lines_total(user: User, *, adding: int = 0) -> None:
    """Raise RecordLimitError when the user's recipes together have, or with `adding` more would have, too many
    ingredients and steps.

    Without `adding`, call it after writing lines, inside the transaction, so that the error undoes them.
    """
    count = (adding + RecipeIngredient.objects.filter(recipe__user=user).count()
             + RecipeStep.objects.filter(recipe__user=user).count())
    if count > USER_RECIPE_LINES_LIMIT:
        raise RecordLimitError(
            _("Your recipes can have at most %(limit)d ingredients and steps together. Delete some first.")
            % {"limit": USER_RECIPE_LINES_LIMIT}
        )


def check_list_items(shopping_list: ShoppingList, count: int, *, adding: int) -> None:
    """Raise ServiceError when the list cannot have `count` items, or its owner `adding` more on all lists."""
    check_list_size(count)
    if adding > 0:
        total = ShoppingItem.objects.filter(shopping_list__user=shopping_list.user_id).count()
        if total + adding > USER_ITEMS_LIMIT:
            raise RecordLimitError(
                _("Your shopping lists can have at most %(limit)d items together. Delete some first.")
                % {"limit": USER_ITEMS_LIMIT}
            )


@transaction.atomic
def create_item(
    shopping_list: ShoppingList,
    *,
    name: str,
    quantity: str = "",
    checked: bool = False,
    position: int | None = None,
    department: Department | str | None = None,
) -> ShoppingItem:
    """Add an item, or merge the quantity into the existing line with the same name."""
    name = clean_text(name, field="name", limit=NAME_LIMIT, required=True, normalize=True)
    quantity = clean_text(quantity, field="quantity", limit=QUANTITY_LIMIT)
    # Lock a row that exists even before the first item is added. All additions
    # to this list then observe the preceding committed quantity and article.
    ShoppingList.objects.select_for_update().get(pk=shopping_list.pk)
    article = remember_article(shopping_list.user, name, department)
    # Only the names: loading every item for every added one made long imports slower than the worker timeout.
    items = list(shopping_list.items.order_by("position", "id").values_list("pk", "name"))
    existing_pk = next((pk for pk, stored in items if _normalized_name(stored).casefold() == name.casefold()), None)
    if existing_pk is not None:
        existing = shopping_list.items.get(pk=existing_pk)
        quantity_entries = _quantity_parts(existing.quantity)
        if quantity:
            quantity_entries.append(quantity)
        merged = _merge_quantities(quantity_entries)
        _validate_item_quantity(merged)
        existing.quantity = merged
        existing.checked = False
        if department is not None:
            existing.department = resolve_department(shopping_list.user, department)
        existing.save(update_fields=["quantity", "checked", "department", "updated_at"])
        return existing
    # Counting all items of the user for every item of an import would be slow; every 50th is exact enough.
    check_list_items(shopping_list, len(items) + 1, adding=1 if len(items) % 50 == 0 else 0)
    if position is None:
        position = (shopping_list.items.aggregate(last=Max("position"))["last"] or 0) + 1
    _validate_item_quantity(quantity)
    return ShoppingItem.objects.create(
        shopping_list=shopping_list,
        name=name,
        quantity=quantity,
        department=article.department if article else None,
        checked=checked,
        position=position,
    )


def _validate_item_quantity(quantity: str) -> None:
    field = ShoppingItem._meta.get_field("quantity")
    assert isinstance(field, CharField) and field.max_length is not None
    limit = field.max_length
    if len(quantity) > limit:
        raise QuantityOverflowError(
            _("The combined quantity exceeds %(limit)d characters. Use a shorter quantity.")
            % {"limit": limit}
        )


def _clean_list_icon(icon: str | None) -> str | None:
    """Return a known icon, None when none was given, or raise for an unknown value."""
    if icon in (None, ""):
        return None
    if icon not in ShoppingList.Icon.values:
        raise ServiceError(_("Choose an icon."))
    return icon


@transaction.atomic
def create_shopping_list(
    user: User,
    *,
    title: str,
    date: date | None = None,
    items: Sequence[Mapping[str, Any]] | None = None,
    position: int = 0,
    icon: str | None = None,
) -> ShoppingList:
    """Create a list and its items. An omitted icon stays the basket default."""
    title = clean_text(title, field="title", limit=NAME_LIMIT, required=True, normalize=True)
    icon = _clean_list_icon(icon)
    check_new_list(user)
    shopping_list = user.shopping_lists.create(
        title=title,
        date=date or timezone.localdate(),
        position=position,
        **({"icon": icon} if icon else {}),
    )
    for item_position, item_data in enumerate(items or [], start=1):
        item_data = dict(item_data)
        create_item(shopping_list, position=item_data.pop("position", item_position), **item_data)
    return shopping_list


@transaction.atomic
def import_shopping_lists(
    user: User, lists_data: Sequence[Mapping[str, Any]]
) -> list[ShoppingList]:
    """Insert imported lists at the front and shift the user's existing lists down."""
    records = [dict(record) for record in lists_data]
    check_import_size(lists=records)
    lock_owner_positions(user.pk)
    check_new_list(user, adding=len(records))
    user.shopping_lists.update(position=F("position") + len(records), updated_at=timezone.now())
    created = []
    for index, record in enumerate(records, start=1):
        record.pop("position", None)
        created.append(create_shopping_list(user, position=index, **record))
    return created


@transaction.atomic
def reorder_shopping_lists(user: User, list_ids: Sequence[int]) -> None:
    """Set list positions. The ids must be exactly this user's lists."""
    _reorder_owned(user.shopping_lists, list_ids)


@transaction.atomic
def reorder_items(shopping_list: ShoppingList, item_ids: Sequence[int]) -> None:
    """Set item positions. The ids must be exactly the items of this list."""
    ShoppingList.objects.select_for_update().get(pk=shopping_list.pk)
    _reorder_owned(shopping_list.items, item_ids)


def _line_text(line: str | Mapping[str, Any]) -> str:
    """Read a step as a string or as a mapping with a text field."""
    if isinstance(line, str):
        return _normalized_name(line)
    return _normalized_name(line.get("text") or "")


def _lines_in_order[Line: str | Mapping[str, Any]](lines: Sequence[Line] | None) -> list[Line]:
    """Sort lines by their given position; a line without one counts as standing at its place in the input.

    0 is a given position, so callers may count from 0 or 1. Lines with equal positions keep the input order.
    """
    def place(entry: tuple[int, Line]) -> int:
        index, line = entry
        position = None if isinstance(line, str) else line.get("position")
        return index if position is None else position

    return [line for _index, line in sorted(enumerate(lines or [], start=1), key=place)]


def _write_lines(recipe: Recipe, lines: Sequence[str | Mapping[str, Any]]) -> None:
    """Replace every step with the given lines, numbered from 1 in their order; blank text is skipped."""
    recipe.steps.all().delete()
    texts = [text for line in _lines_in_order(lines) if (text := _line_text(line))]
    RecipeStep.objects.bulk_create(
        RecipeStep(recipe=recipe, text=text, position=position) for position, text in enumerate(texts, start=1)
    )


def _write_ingredients(recipe: Recipe, ingredients: Sequence[Mapping[str, Any]]) -> None:
    """Replace every ingredient, numbered from 1 in their order; lines that have no name are skipped."""
    recipe.ingredients.all().delete()
    named = [(name, line) for line in _lines_in_order(ingredients) if (name := _normalized_name(line.get("name") or ""))]
    RecipeIngredient.objects.bulk_create(
        RecipeIngredient(recipe=recipe, name=name, quantity=(line.get("quantity") or "").strip(), position=position)
        for position, (name, line) in enumerate(named, start=1)
    )


def _insert_recipe(user: User, changes: Mapping[str, Any], position: int) -> Recipe:
    """Store a new recipe with its lines from cleaned input; its picture is left to the caller."""
    recipe = user.recipes.create(
        position=position, **{field: changes[field] for field in RECIPE_FIELDS if field in changes}
    )
    _write_ingredients(recipe, changes.get("ingredients", []))
    _write_lines(recipe, changes.get("steps", []))
    return recipe


@transaction.atomic
def create_recipe(
    user: User,
    *,
    title: str,
    description: str = "",
    image_url: str = "",
    calories: int | None = None,
    protein: int | None = None,
    carbohydrates: int | None = None,
    fiber: int | None = None,
    fat: int | None = None,
    preparation_minutes: int | None = None,
    servings: int | None = None,
    ingredients: Sequence[Mapping[str, Any]] | None = None,
    steps: Sequence[str | Mapping[str, Any]] | None = None,
    recipe: Recipe | None = None,
    position: int = 0,
) -> Recipe:
    """Create or update a recipe. Ingredients and steps are replaced only when passed."""
    changes = clean_recipe_changes({
        "title": title, "description": description, "image_url": image_url,
        "calories": calories, "protein": protein, "carbohydrates": carbohydrates,
        "fiber": fiber, "fat": fat, "preparation_minutes": preparation_minutes, "servings": servings,
        **({"ingredients": list(ingredients)} if ingredients is not None else {}),
        **({"steps": list(steps)} if steps is not None else {}),
    })
    if recipe is None:
        check_new_recipe(user)
        recipe = _insert_recipe(user, changes, position)
        check_recipe_lines_total(user)
        sync_recipe_image(recipe, previous_url="")
        return recipe
    recipe = user.recipes.select_for_update().filter(pk=recipe.pk).first()
    if recipe is None:
        raise ObjectNotFoundError(_("Recipe not found."))
    return _save_recipe_changes(recipe, changes)


def _save_recipe_changes(recipe: Recipe, changes: Mapping[str, Any]) -> Recipe:
    """Write only supplied scalars and replace only supplied child collections."""
    fields = [field for field in RECIPE_FIELDS if field in changes]
    previous_url = recipe.image_url
    for field in fields:
        setattr(recipe, field, changes[field])
    if changes:
        recipe.save(update_fields=[*fields, "updated_at"])
    if "image_url" in changes:
        sync_recipe_image(recipe, previous_url=previous_url)
    if "ingredients" in changes:
        _write_ingredients(recipe, changes["ingredients"])
    if "steps" in changes:
        _write_lines(recipe, changes["steps"])
    if changes.get("ingredients") or changes.get("steps"):
        check_recipe_lines_total(recipe.user)
    return recipe


def delete_file_on_commit(file: FieldFile | None) -> None:
    """Delete a stored file from its storage once the current transaction commits.

    A rollback keeps the file, so the row that still points to it stays valid. Outside a
    transaction the file is deleted at once. A file that cannot be deleted is logged and does not stop
    what else runs after the commit, such as deleting the other files of a deleted account. Does nothing
    for an empty file field.
    """
    if not file or not file.name:
        return
    name, storage = file.name, file.storage
    transaction.on_commit(lambda: storage.delete(name), robust=True)


def _is_downloaded_image(name: str) -> bool:
    """Tell whether a stored image name belongs to a downloaded (not uploaded) image."""
    return name.startswith(DOWNLOADED_IMAGE_DIR)


def _store_downloaded_image(recipe: Recipe, url: str, image_name: str, data: bytes | None) -> None:
    """In a short transaction, store `data` as the image (None removes a downloaded image).

    Only applies when the recipe still exists with the same image URL and image as when the
    download started; otherwise nothing changes and the new file is dropped. The replaced
    file (uploaded, generated or downloaded) is deleted after the commit.
    """
    new_name = ""
    if data is not None:
        new_name = recipe.image.storage.save(
            f"{DOWNLOADED_IMAGE_DIR}{uuid4().hex}.webp", ContentFile(data)
        )
    try:
        with transaction.atomic():
            current = Recipe.objects.select_for_update().filter(pk=recipe.pk).first()
            if current is None or current.image_url != url or (current.image.name or "") != image_name:
                if new_name:
                    recipe.image.storage.delete(new_name)
                return
            if not new_name and not _is_downloaded_image(image_name):
                return  # nothing to remove; an uploaded image stays
            delete_file_on_commit(current.image)
            current.image.name = new_name
            current.image_ai_generated = False
            current.save(update_fields=["image", "image_ai_generated", "updated_at"])
    except Exception:
        if new_name:
            recipe.image.storage.delete(new_name)
        raise
    recipe.image.name = new_name
    recipe.image_ai_generated = False
    recipe.updated_at = current.updated_at


def download_recipe_image(recipe: Recipe, *, deadline: float | None = None, for_user: bool = True) -> str:
    """Download the recipe's image URL once and store it as the recipe image.

    Call it outside a transaction: the download holds no lock; the result is stored in a short
    update afterwards, and dropped if the recipe changed or was deleted meanwhile. The previous
    image is replaced (its file deleted). On failure the recipe keeps no downloaded
    image, the reason is logged, and the user-facing message is returned and set on
    `recipe.image_download_error`; on success an empty string is returned. An unexpected error counts
    as a failure too: the recipe is already saved, and an error answer would make clients create it again.

    `deadline` (as in time.monotonic) can end the download earlier than its own time limit. The download counts
    against the user's hourly pictures and fails at once when all picture slots are taken; the operator's command
    passes for_user=False to skip the count and wait for a slot.
    """
    url, image_name = recipe.image_url, recipe.image.name or ""
    try:
        if for_user:
            count_user_work("picture", recipe.user_id)
        with picture_slot(wait=0 if for_user else 60):
            data = download_image(url, deadline)
        _store_downloaded_image(recipe, url, image_name, data)
        recipe.image_download_error = ""
        return ""
    except (ImageDownloadError, TooManyRequestsError) as error:
        with override("en"):
            logger.warning("Recipe %s: image download failed: %s", recipe.pk, str(error))
        reason = str(error)
    except Exception:
        logger.exception("Recipe %s: image download failed unexpectedly", recipe.pk)
        reason = _("An unexpected error occurred.")
    _store_downloaded_image(recipe, url, image_name, None)
    recipe.image_download_error = _("The image could not be downloaded: %(reason)s") % {"reason": reason}
    return recipe.image_download_error


def sync_recipe_image(recipe: Recipe, *, previous_url: str, uploaded: bool = False) -> None:
    """Bring the stored image in line with a saved image URL; shared by every entry point.

    Downloads only when the URL is new or changed and no file was uploaded in the same save (an
    upload wins); a cleared URL removes a downloaded image. The work runs after the surrounding
    transaction commits (at once outside one), so no row lock is held while downloading; a
    failure is reported on `recipe.image_download_error`.
    """
    if uploaded or recipe.image_url == previous_url:
        return
    if not recipe.image_url:
        image_name = recipe.image.name or ""
        if image_name and _is_downloaded_image(image_name):
            delete_file_on_commit(recipe.image)
            recipe.image.name = ""
            recipe.save(update_fields=["image", "updated_at"])
        return
    transaction.on_commit(lambda: download_recipe_image(recipe))


def can_share_picture(recipe: Recipe) -> bool:
    """Return whether the recipe has a picture that its public page may show.

    A picture downloaded from an image URL may not be shown: it is usually someone else's photo, which the user
    may keep for themselves but not publish.
    """
    return bool(recipe.image) and not _is_downloaded_image(recipe.image.name or "")


def public_picture_url(recipe: Recipe) -> str:
    """Return the URL of the picture for the recipe's public page, or "" for none or when the owner left it out.

    Leaving it out only keeps the address off the page: the media files are served without a permission check, so
    whoever already has the file's address (random, but seen on the page before) can still open it.
    """
    return recipe.picture_url if recipe.share_picture and can_share_picture(recipe) else ""


def check_image_size(size: int, *, limit: int = MAX_IMAGE_BYTES) -> None:
    """Raise ServiceError (field "image") when an image of `size` bytes is over the limit (5 MB by default).

    Lets an entry point refuse a large upload before reading it into memory.
    """
    if size > limit:
        raise ServiceError(_("The image is too large."), field="image")


def reencoded_upload(data: bytes, *, limit: int = MAX_IMAGE_BYTES) -> bytes:
    """Return uploaded image data as WebP of at most 1600 px per side, without metadata.

    Raises ServiceError (field "image") when the data is over `limit` bytes, has too many pixels or is not an image,
    and TooManyRequestsError when no picture slot gets free in time.
    """
    check_image_size(len(data), limit=limit)
    try:
        with picture_slot(wait=UPLOAD_SLOT_WAIT):
            return reencode_image(data)
    except NotAnImageError:
        raise ServiceError(
            _("The file is not a supported image (JPEG, PNG, WebP or GIF)."), field="image"
        ) from None
    except ImageDownloadError as error:
        raise ServiceError(str(error), field="image") from None


def set_owned_recipe_image(user: User, *, recipe_id: int, data: bytes, ai_generated: bool = False) -> Recipe:
    """Store image bytes as the picture of the user's recipe; shared by the REST API and MCP.

    The data is processed like a downloaded image: at most 5 MB, only JPEG, PNG, WebP or GIF,
    re-encoded as WebP of at most 1600 px per side without metadata. The replaced image file
    (uploaded or downloaded) is deleted once the change commits. The image URL is kept, as in the
    editor, where an upload wins over the URL. Raises ObjectNotFoundError for unknown or foreign
    ids and ServiceError (field "image") for data that is too large or not an image.
    """
    _owned_record(user.recipes, recipe_id, _("Recipe not found."))
    webp = reencoded_upload(data)  # outside the row lock: decoding can take a moment
    with transaction.atomic():
        recipe = _owned_record(
            user.recipes.select_for_update().prefetch_related("ingredients", "steps"), recipe_id,
            _("Recipe not found."),
        )
        storage = recipe.image.storage
        new_name = storage.save(f"{UPLOADED_IMAGE_DIR}{uuid4().hex}.webp", ContentFile(webp))
        try:
            delete_file_on_commit(recipe.image)
            recipe.image.name = new_name
            recipe.image_ai_generated = ai_generated
            recipe.save(update_fields=["image", "image_ai_generated", "updated_at"])
        except Exception:
            storage.delete(new_name)
            raise
    return recipe


@transaction.atomic
def clear_owned_recipe_image(user: User, *, recipe_id: int) -> Recipe:
    """Remove the picture of the user's recipe (uploaded or downloaded); the file is deleted on commit.

    The image URL is kept, as when the image is cleared in the editor. A recipe without a picture
    is unchanged. Raises ObjectNotFoundError for unknown or foreign ids.
    """
    recipe = _owned_record(
        user.recipes.select_for_update().prefetch_related("ingredients", "steps"), recipe_id,
        _("Recipe not found."),
    )
    if recipe.image:
        delete_file_on_commit(recipe.image)
        recipe.image.name = ""
        recipe.image_ai_generated = False
        recipe.save(update_fields=["image", "image_ai_generated", "updated_at"])
    return recipe


def _recipe_for_generated_image(user: User, recipe_id: int) -> Recipe:
    """Return the user's recipe; ServiceError when it has a picture of the user's own, which is never replaced."""
    recipe = get_owned_recipe(user, recipe_id=recipe_id)
    if recipe.image and not recipe.image_ai_generated:
        raise ServiceError(_("This recipe already has its own picture. Remove it first to generate one."), field="image")
    return recipe


def _pictures_generated_today() -> QuerySet[GeneratedPicture]:
    return GeneratedPicture.objects.filter(created_at__date=timezone.localdate())


def generated_pictures_left(user: User) -> int:
    """Return how many pictures the user may still generate today; the total limit of all users is not included."""
    return max(0, user.generated_pictures_per_day - _pictures_generated_today().filter(user=user).count())


def _reserve_generated_picture(user: User) -> GeneratedPicture:
    """Count one generated picture for today; ServiceError when the user may generate none or a limit is reached."""
    with transaction.atomic():
        # Parallel requests of one user take turns; the total may be exceeded by a few, which only costs cents.
        lock_owner_positions(user.pk)
        if not user.generated_pictures_per_day:
            raise ServiceError(_("Generating pictures is not enabled for your account."), field="image")
        if not generated_pictures_left(user):
            raise ServiceError(_("Daily limit for generated pictures reached, try again tomorrow."), field="image")
        if _pictures_generated_today().count() >= GENERATED_PICTURES_TOTAL:
            raise ServiceError(_("No more pictures can be generated today, try again tomorrow."), field="image")
        return GeneratedPicture.objects.create(user=user)


def generate_recipe_image(user: User, recipe_id: int) -> Recipe:
    """Generate a picture for the user's recipe with Gemini, store it and mark it as AI-generated.

    Only the recipe's title and ingredient names are sent. Replaces an earlier generated picture, never the
    user's own. Takes up to half a minute and holds no lock meanwhile; a failed attempt does not count against
    the daily limits. Raises ObjectNotFoundError for unknown or foreign ids and ServiceError (field
    "image") without a configured key, over a limit, or when no picture could be generated.
    """
    recipe = _recipe_for_generated_image(user, recipe_id)
    if not settings.GEMINI_API_KEY:
        raise ServiceError(_("Generating pictures is not set up on this server."), field="image")
    count_user_work("picture", user.pk)  # failed attempts do not count against the daily limits, but here
    reserved = _reserve_generated_picture(user)
    try:
        with picture_slot():
            data = generate_image(recipe_image_prompt(recipe))
        _recipe_for_generated_image(user, recipe_id)  # the user may have added a picture meanwhile
    except TooManyRequestsError:
        reserved.delete()
        raise
    except ImageGenerationError:
        reserved.delete()
        logger.exception("Recipe %s: generating a picture failed", recipe_id)
        raise ServiceError(_("The picture could not be generated. Please try again later."), field="image") from None
    return set_owned_recipe_image(user, recipe_id=recipe_id, data=data, ai_generated=True)


@transaction.atomic
def import_recipes(
    user: User, recipes_data: Sequence[Mapping[str, Any]]
) -> list[Recipe]:
    """Insert imported recipes at the front and shift the user's existing recipes down."""
    records = [clean_recipe_changes({"title": "", **record}) for record in _without_positions(recipes_data)]
    check_import_size(recipes=records)
    lock_owner_positions(user.pk)
    check_new_recipe(user, adding=len(records))
    user.recipes.update(position=F("position") + len(records), updated_at=timezone.now())
    created = [_insert_recipe(user, record, position) for position, record in enumerate(records, start=1)]
    check_recipe_lines_total(user)
    transaction.on_commit(lambda: _download_imported_images(created))
    return created


def _without_positions(records: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Copy import records without their position: an import places its records itself."""
    return [{key: value for key, value in record.items() if key != "position"} for record in records]


def _download_imported_images(recipes: Sequence[Recipe]) -> None:
    """Download the pictures of imported recipes, up to IMPORT_DOWNLOADS and for IMPORT_DOWNLOAD_SECONDS.

    The other recipes keep their image URL and say on `image_download_error` why they have no picture.
    """
    deadline = time.monotonic() + IMPORT_DOWNLOAD_SECONDS
    for number, recipe in enumerate(recipe for recipe in recipes if recipe.image_url):
        if number < IMPORT_DOWNLOADS and time.monotonic() < deadline:
            download_recipe_image(recipe, deadline=deadline)
        else:
            recipe.image_download_error = _(
                "The image was not downloaded because the import has too many pictures or their servers are too slow."
            )


@transaction.atomic
def reorder_recipes(user: User, recipe_ids: Sequence[int]) -> None:
    """Set recipe positions. The ids must be exactly this user's recipes."""
    _reorder_owned(user.recipes, recipe_ids)


@transaction.atomic
def reorder_recipe_lines(
    recipe: Recipe, kind: Literal["ingredient", "step"], line_ids: Sequence[int]
) -> None:
    """Set positions for one kind of line. The ids must belong to that recipe."""
    Recipe.objects.select_for_update().get(pk=recipe.pk)
    manager = _recipe_lines(recipe, kind)
    _reorder_owned(manager, line_ids)
    # Ingredients and steps have no timestamp of their own; the change feed reports the whole recipe.
    Recipe.objects.filter(pk=recipe.pk).update(updated_at=timezone.now())


def _ingredient_name_and_quantity(text: str) -> tuple[str, str]:
    """Split free-text into a name and a quantity. A short token beside the amount is the unit."""
    text = _normalized_name(text)
    leading = _LEADING_INGREDIENT.match(text)
    if leading:
        amount, second, rest = (
            leading.group("amount"),
            leading.group("second"),
            leading.group("rest"),
        )
        if second and rest and len(second) <= 4:
            return _normalized_name(rest), f"{amount} {second}"
        if second and rest:
            return _normalized_name(f"{second} {rest}"), amount
        if second:
            return second, amount
        return text, ""
    trailing = _TRAILING_INGREDIENT.match(text)
    if trailing and not trailing.group("name")[:1].isdigit():
        name, amount, unit = (
            trailing.group("name"),
            trailing.group("amount"),
            trailing.group("unit"),
        )
        if unit and len(unit) <= 4:
            return _normalized_name(name), f"{amount} {unit}"
        if unit:
            return _normalized_name(f"{name} {unit}"), amount
        return _normalized_name(name), amount
    return text, ""


def recipe_servings(recipe: Recipe, servings: object = None) -> int | None:
    """Return the servings to show or copy: `servings` when given, otherwise the recipe's own.

    Raises ServiceError for invalid servings, or for servings on a recipe that has none to scale from.
    """
    servings = clean_servings(servings)
    if servings is None:
        return recipe.servings
    if recipe.servings is None:
        raise ServiceError(_("This recipe has no servings to scale from."), field="servings")
    return servings


def scaled_ingredients(recipe: Recipe, servings: int | None) -> list[dict[str, str]]:
    """Return the recipe's ingredient names and quantities scaled from its servings to `servings`."""
    factor = Fraction(servings, recipe.servings) if servings and recipe.servings else Fraction(1)
    return [
        {"name": line.name, "quantity": scale_quantity(line.quantity, factor)}
        for line in recipe.ingredients.all()
    ]


@transaction.atomic
def add_recipe_ingredients_to_list(
    recipe: Recipe, shopping_list: ShoppingList, *, servings: object = None
) -> ShoppingList:
    """Copy the recipe's ingredients onto a list owned by the same user, scaled to `servings` when given."""
    if shopping_list.user_id != recipe.user_id:
        raise ServiceError(_("Invalid shopping list."))
    for ingredient in scaled_ingredients(recipe, recipe_servings(recipe, servings)):
        create_item(shopping_list, name=ingredient["name"], quantity=ingredient["quantity"])
    return shopping_list


@transaction.atomic
def copy_recipe_to_list(
    recipe: Recipe, *, shopping_list: ShoppingList | None = None, title: str = "", servings: object = None
) -> ShoppingList:
    """Create the web UI's new target and copy ingredients as one operation."""
    servings = recipe_servings(recipe, servings)
    if title:
        shopping_list = create_shopping_list(recipe.user, title=title, date=timezone.localdate())
    if shopping_list is None:
        raise ServiceError(_("Invalid shopping list."))
    return add_recipe_ingredients_to_list(recipe, shopping_list, servings=servings)


def owned_recipe(
    user: User, *, recipe_id: int | None = None, title: str = ""
) -> Recipe:
    """Return one of this user's recipes by id or unique title."""
    if recipe_id is not None:
        recipe = user.recipes.filter(pk=recipe_id).first()
        if recipe is None:
            raise ObjectNotFoundError(_("Recipe not found."))
        if title.strip() and _normalized_name(title).casefold() != _normalized_name(recipe.title).casefold():
            raise SelectionMismatchError(_("The supplied ID and title do not match."), field="recipe_title")
        return recipe
    title = _normalized_name(title)
    if not title:
        raise ServiceError(_("Choose a recipe."))
    matches = [
        recipe
        for recipe in user.recipes.prefetch_related("ingredients")
        if _normalized_name(recipe.title).casefold() == title.casefold()
    ]
    if not matches:
        raise ObjectNotFoundError(_("Recipe not found."))
    if len(matches) > 1:
        raise ServiceError(_("That title matches more than one recipe."))
    return matches[0]


@transaction.atomic
def update_owned_recipe(
    user: User,
    *,
    changes: Mapping[str, Any],
    recipe_id: int | None = None,
    recipe_title: str = "",
) -> Recipe:
    """Update only supplied fields of an owned recipe using the shared writer."""
    recipe = owned_recipe(user, recipe_id=recipe_id, title=recipe_title)
    recipe = user.recipes.select_for_update().get(pk=recipe.pk)
    return _save_recipe_changes(recipe, clean_recipe_changes(changes))


@transaction.atomic
def owned_or_today_list(
    user: User, *, list_id: int | None = None, title: str = ""
) -> ShoppingList:
    """Return a list by id or title, or today's list, creating it when needed.

    Without an id it takes the owner lock before looking, so parallel calls find the list the first one created
    instead of each creating their own.
    """
    if list_id is not None:
        shopping_list = user.shopping_lists.filter(pk=list_id).first()
        if shopping_list is None:
            raise ObjectNotFoundError(_("Shopping list not found."))
        if title.strip() and _normalized_name(title).casefold() != _normalized_name(shopping_list.title).casefold():
            raise SelectionMismatchError(_("The supplied ID and title do not match."), field="list_title")
        return shopping_list
    lock_owner_positions(user.pk)
    title = _normalized_name(title)
    if title:
        matches = [
            shopping_list
            for shopping_list in user.shopping_lists.all()
            if _normalized_name(shopping_list.title).casefold() == title.casefold()
        ]
        if len(matches) > 1:
            raise ServiceError(_("That title matches more than one shopping list."))
        if matches:
            return matches[0]
        return create_shopping_list(user, title=title, date=timezone.localdate())
    today = timezone.localdate()
    todays = list(user.shopping_lists.filter(date=today).order_by("position", "id"))
    if len(todays) > 1:
        raise ServiceError(_("There is more than one list for today. Say which list."))
    if todays:
        return todays[0]
    return create_shopping_list(user, title=_("Today"), date=today)


def set_item_checked(
    user: User,
    *,
    name: str = "",
    checked: bool = True,
    list_id: int | None = None,
    item_id: int | None = None,
) -> ShoppingItem:
    """Mark one of this user's items completed or open."""
    if not isinstance(checked, bool):
        raise ServiceError(_("Invalid request."))
    if item_id is not None:
        item = ShoppingItem.objects.filter(pk=item_id, shopping_list__user=user)
        if list_id is not None:
            item = item.filter(shopping_list_id=list_id)
        item = item.first()
        if item is None:
            raise ObjectNotFoundError(_("Item not found."))
        if name.strip() and _normalized_name(name).casefold() != _normalized_name(item.name).casefold():
            raise SelectionMismatchError(_("The supplied ID and name do not match."), field="name")
        return update_owned_shopping_item(user, item_id=item.pk, changes={"checked": checked})
    name = _normalized_name(name)
    if not name:
        raise ServiceError(_("Enter an item name."))
    items = ShoppingItem.objects.filter(shopping_list__user=user)
    if list_id is not None:
        if not user.shopping_lists.filter(pk=list_id).exists():
            raise ObjectNotFoundError(_("Shopping list not found."))
        items = items.filter(shopping_list_id=list_id)
    matches = [
        item
        for item in items.select_related("shopping_list")
        if _normalized_name(item.name).casefold() == name.casefold()
    ]
    if not matches:
        raise ObjectNotFoundError(_("Item not found."))
    if len(matches) > 1:
        message = (_("That item is on more than one list. Say which list.") if list_id is None
                   else _("That name matches more than one item. Choose an item ID."))
        raise ServiceError(message)
    item = matches[0]
    return update_owned_shopping_item(user, item_id=item.pk, changes={"checked": checked})


def delete_completed_items(shopping_list: ShoppingList) -> int:
    """Remove every completed item from this list. Returns how many were deleted."""
    count, _details = shopping_list.items.filter(checked=True).delete()
    return count


def delete_owned_shopping_item(user: User, *, item_id: int) -> None:
    """Delete only the owned list entry, retaining the saved article and list."""
    count, _details = ShoppingItem.objects.filter(pk=item_id, shopping_list__user=user).delete()
    if not count:
        raise ObjectNotFoundError(_("Item not found."))


def delete_completed_items_from_owned_list(user: User, *, list_id: int) -> int:
    """Delete completed entries from an existing owned list, never creating one."""
    shopping_list = user.shopping_lists.filter(pk=list_id).first()
    if shopping_list is None:
        raise ObjectNotFoundError(_("Shopping list not found."))
    return delete_completed_items(shopping_list)


@transaction.atomic
def add_recipe_to_owned_list(
    user: User,
    *,
    recipe_id: int | None = None,
    recipe_title: str = "",
    list_id: int | None = None,
    list_title: str = "",
    servings: object = None,
) -> ShoppingList:
    """Copy a recipe's ingredients onto a list belonging to the same user, scaled to `servings` when given.

    Invalid servings are refused before a list is looked up or created.
    """
    recipe = owned_recipe(user, recipe_id=recipe_id, title=recipe_title)
    servings = recipe_servings(recipe, servings)
    shopping_list = owned_or_today_list(user, list_id=list_id, title=list_title)
    return add_recipe_ingredients_to_list(recipe, shopping_list, servings=servings)


@transaction.atomic
def add_item_to_owned_list(
    user: User,
    *,
    name: str,
    quantity: str = "",
    list_id: int | None = None,
    list_title: str = "",
    department: Department | str | None = None,
) -> ShoppingItem:
    """Add an item to a list belonging to this user."""
    name = _normalized_name(name)
    if not name:
        raise ServiceError(_("Enter an item name."))
    shopping_list = owned_or_today_list(user, list_id=list_id, title=list_title)
    return create_item(shopping_list, name=name, quantity=quantity, department=department)


def _recipe_lines(recipe: Recipe, kind: Literal["ingredient", "step"]) -> Manager:
    """Return the ingredients or steps manager for this recipe."""
    if kind == "ingredient":
        return recipe.ingredients
    if kind == "step":
        return recipe.steps
    raise ServiceError(_("Invalid order."))


def _reorder_owned(manager: Manager, ordered_ids: Sequence[int]) -> None:
    """Require the ids to be exactly these records, then write positions from 1 (and updated_at, where the
    records have one)."""
    existing = set(manager.select_for_update().order_by("pk").values_list("pk", flat=True))
    if existing != set(ordered_ids) or len(ordered_ids) != len(existing):
        raise ServiceError(_("Invalid order."))
    stamp = {"updated_at": timezone.now()} if _has_field(manager.model, "updated_at") else {}
    for position, record_id in enumerate(ordered_ids, start=1):
        manager.filter(pk=record_id).update(position=position, **stamp)


def _has_field(model: type[Model], name: str) -> bool:
    return any(field.name == name for field in model._meta.get_fields())



def shopping_list_export_data(shopping_list: ShoppingList) -> dict[str, Any]:
    """JSON for one list that Import JSON can read again."""
    return {
        "title": shopping_list.title,
        "icon": shopping_list.icon,
        "date": shopping_list.date.isoformat(),
        "items": [
            {"name": item.name, "quantity": item.quantity, "checked": item.checked, "department": item.department_code}
            for item in shopping_list.items.all()
        ],
    }


def recipe_export_data(recipe: Recipe) -> dict[str, Any]:
    """JSON for one recipe that Import JSON can read again."""
    data: dict[str, Any] = {
        "title": recipe.title,
        "description": recipe.description,
        "ingredients": [
            {"name": line.name, "quantity": line.quantity} for line in recipe.ingredients.all()
        ],
        "steps": [{"text": line.text} for line in recipe.steps.all()],
    }
    if recipe.image_url:
        data["image_url"] = recipe.image_url
    if recipe.calories is not None:
        data["calories"] = recipe.calories
    if recipe.protein is not None:
        data["protein"] = recipe.protein
    if recipe.carbohydrates is not None:
        data["carbohydrates"] = recipe.carbohydrates
    if recipe.fiber is not None:
        data["fiber"] = recipe.fiber
    if recipe.fat is not None:
        data["fat"] = recipe.fat
    if recipe.preparation_minutes is not None:
        data["preparation_minutes"] = recipe.preparation_minutes
    if recipe.servings is not None:
        data["servings"] = recipe.servings
    return data


class RecipeSearchDocument(TypedDict):
    """What the planner's recipe autocomplete needs to match and show one recipe."""

    text: str
    description: str
    ingredients: list[str]
    picture_url: str


def recipe_search_documents(user: User) -> dict[str, RecipeSearchDocument]:
    """Provide the user's recipe titles, descriptions, ingredient names and pictures for planner autocomplete.

    planner.js matches them by the rule of search_recipes, the source of truth for recipe search.
    Ingredients are prefetched in one query.
    """
    return {
        str(recipe.pk): {
            "text": recipe.title,
            "description": recipe.description,
            "ingredients": [ingredient.name for ingredient in recipe.ingredients.all()],
            "picture_url": recipe.picture_url,
        }
        for recipe in user.recipes.prefetch_related("ingredients")
    }



def week_start_for(day: date) -> date:
    """Return the Monday on or before the given day."""
    return day - timedelta(days=day.weekday())


def week_dates(week_start: date) -> list[date]:
    """Return Monday through Sunday for a week that starts on Monday."""
    return [week_start + timedelta(days=offset) for offset in range(7)]


def planned_meals(user: User) -> list[str]:
    """Return the meals the user chose to plan, in the order breakfast, lunch, dinner."""
    return [meal for meal in MealPlanEntry.Meal.values if meal in user.planned_meals]


def set_planned_meals(user: User, meals: Collection[str]) -> None:
    """Store which meals the user plans; entries of other meals stay stored, only hidden.

    Raises ServiceError when no meal or an unknown one is given.
    """
    if not meals or any(meal not in MealPlanEntry.Meal.values for meal in meals):
        raise ServiceError(_("Choose at least one meal."))
    user.planned_meals = [meal for meal in MealPlanEntry.Meal.values if meal in meals]
    user.save(update_fields=["planned_meals"])


def set_name(user: User, name: str) -> None:
    """Store the name the user entered as one text; an empty one deletes it.

    It goes in `first_name`. `last_name` is emptied: only accounts from before ADR 0025 have one, from Google or Apple.
    """
    user.first_name, user.last_name = name, ""
    user.save(update_fields=["first_name", "last_name"])


def meal_plan_entries_for_week(user: User, week_start: date, meals: Collection[str]) -> list[MealPlanEntry]:
    """Return the week's planned entries of the given meals that have a recipe, by date and meal of the day."""
    entries = MealPlanEntry.objects.filter(
        user=user, date__in=week_dates(week_start), meal__in=meals, recipe__isnull=False
    ).select_related("recipe")
    return sorted(entries, key=lambda entry: (entry.date, MealPlanEntry.Meal.values.index(entry.meal)))


def meal_plan_slots_for_week(
    user: User, week_start: date, meals: Sequence[str]
) -> dict[date, dict[str, MealPlanEntry | None]]:
    """Map each day of the week to the given meals, in that order, and their entries."""
    slots: dict[date, dict[str, MealPlanEntry | None]] = {
        day: dict.fromkeys(meals) for day in week_dates(week_start)
    }
    for entry in meal_plan_entries_for_week(user, week_start, meals):
        slots[entry.date][entry.meal] = entry
    return slots


def _check_meal(meal: str) -> None:
    if meal not in MealPlanEntry.Meal.values:
        raise ServiceError(_("Invalid meal."))


def set_meal_plan_recipe(
    user: User, day: date, recipe: Recipe, meal: str = MealPlanEntry.Meal.DINNER
) -> MealPlanEntry:
    """Assign one recipe to a meal of a day for this user, replacing that meal's recipe.

    Raises ObjectNotFoundError for another user's recipe and ServiceError for an unknown meal.
    """
    if recipe.user_id != user.pk:
        raise ObjectNotFoundError(_("Recipe not found."))
    _check_meal(meal)
    entry, _created = MealPlanEntry.objects.update_or_create(
        user=user,
        date=day,
        meal=meal,
        defaults={"recipe": recipe},
    )
    return entry


def clear_meal_plan_day(user: User, day: date, meal: str = MealPlanEntry.Meal.DINNER) -> None:
    """Remove the planned recipe for one meal of a day; raises ServiceError for an unknown meal."""
    _check_meal(meal)
    MealPlanEntry.objects.filter(user=user, date=day, meal=meal).delete()


def planned_recipe_count(user: User, week_start: date) -> int:
    """Return how many of the user's chosen meals in the week have a planned recipe."""
    return len(meal_plan_entries_for_week(user, week_start, planned_meals(user)))


@transaction.atomic
def add_meal_plan_week_to_list(
    user: User,
    week_start: date,
    *,
    shopping_list: ShoppingList | None,
    title: str = "",
) -> ShoppingList:
    """Copy the week's planned recipes of the user's chosen meals onto one shopping list, merging quantities."""
    count_user_work("import", user.pk)  # up to 21 recipes at once: as expensive as an import
    planned = [
        entry.recipe
        for entry in meal_plan_entries_for_week(user, week_start, planned_meals(user))
        if entry.recipe is not None
    ]
    if not planned:
        raise ServiceError(_("This week has no planned recipes yet."))

    if title:
        target = create_shopping_list(user, title=title, date=timezone.localdate())
    elif shopping_list is not None:
        if shopping_list.user_id != user.pk:
            raise ServiceError(_("Invalid shopping list."))
        target = shopping_list
    else:
        raise ServiceError(_("Choose a list or enter a title for a new one."))

    for recipe in planned:
        add_recipe_ingredients_to_list(recipe, target)
    return target


class PlannedRecipeData(TypedDict):
    """A planned recipe in the API and MCP: its id and title."""

    id: int
    title: str


class MealPlanSlotData(TypedDict):
    """One meal of a calendar day after planning or clearing it in the API and MCP."""

    date: str
    meal: str
    recipe: PlannedRecipeData | None


class MealPlanDayData(TypedDict):
    """One calendar day of a week in the API and MCP.

    `meals` maps breakfast, lunch and dinner to their recipes; `recipe` repeats the dinner for clients written
    before a day had three meals.
    """

    date: str
    recipe: PlannedRecipeData | None
    meals: dict[str, PlannedRecipeData | None]


class MealPlanWeekData(TypedDict):
    """A Monday–Sunday week of the meal plan in the API and MCP."""

    week_start: str
    week_end: str
    days: list[MealPlanDayData]


def _planned_recipe_data(entry: MealPlanEntry | None) -> PlannedRecipeData | None:
    recipe = entry.recipe if entry else None
    return {"id": recipe.pk, "title": recipe.title} if recipe else None


def meal_plan_slot_data(day: date, meal: str, recipe: Recipe | None = None) -> MealPlanSlotData:
    """Represent one meal of a calendar day consistently in the API and MCP."""
    return {
        "date": day.isoformat(),
        "meal": meal,
        "recipe": {"id": recipe.pk, "title": recipe.title} if recipe else None,
    }


def _complete_meal_plan_week(day: date) -> date:
    """Normalize a date to Monday and reject a week beyond the calendar range."""
    start = week_start_for(day)
    try:
        week_dates(start)
    except OverflowError:
        raise ServiceError(_("Choose a complete calendar week.")) from None
    return start


def meal_plan_week_data(user: User, week: date | None = None) -> MealPlanWeekData:
    """Read all seven days of the selected local week for the current user, each with all three meals.

    The meals the user chose in the settings only shape the web pages; API and MCP clients see every meal.
    """
    start = _complete_meal_plan_week(week if week is not None else timezone.localdate())
    slots = meal_plan_slots_for_week(user, start, MealPlanEntry.Meal.values)
    return {
        "week_start": start.isoformat(),
        "week_end": week_dates(start)[-1].isoformat(),
        "days": [
            {
                "date": day.isoformat(),
                "recipe": _planned_recipe_data(meals[MealPlanEntry.Meal.DINNER]),
                "meals": {meal: _planned_recipe_data(entry) for meal, entry in meals.items()},
            }
            for day, meals in slots.items()
        ],
    }


def plan_owned_recipe(
    user: User,
    day: date,
    *,
    recipe_id: int | None = None,
    recipe_title: str = "",
    meal: str = MealPlanEntry.Meal.DINNER,
) -> MealPlanSlotData:
    """Assign or replace one meal of a day using an owned recipe id or an unambiguous title."""
    recipe = owned_recipe(user, recipe_id=recipe_id, title=recipe_title)
    set_meal_plan_recipe(user, day, recipe, meal)
    return meal_plan_slot_data(day, meal, recipe)


def add_meal_plan_to_owned_list(
    user: User,
    week: date,
    *,
    list_id: int | None = None,
    title: str = "",
) -> ShoppingList:
    """Copy a complete week to exactly one owned list or a newly named list."""
    start = _complete_meal_plan_week(week)
    title = _normalized_name(title)
    if (list_id is not None) == bool(title):
        raise ServiceError(_("Choose exactly one shopping list or a title for a new one."))
    target = None
    if list_id is not None:
        target = user.shopping_lists.filter(pk=list_id).first()
        if target is None:
            raise ObjectNotFoundError(_("Shopping list not found."))
    return add_meal_plan_week_to_list(user, start, shopping_list=target, title=title)


def export_records(
    *,
    lists: Sequence[ShoppingList] | None = None,
    recipes: Sequence[Recipe] | None = None,
) -> dict[str, Any]:
    """Build an importable document from the chosen lists and recipes."""
    payload: dict[str, Any] = {}
    if lists:
        payload["lists"] = [shopping_list_export_data(shopping_list) for shopping_list in lists]
    if recipes:
        payload["recipes"] = [recipe_export_data(recipe) for recipe in recipes]
    return payload


# The change feed returns everything changed since this long before the cursor, so a write whose transaction
# committed after the previous sync read the data still comes (docs/sync.md, ADR 0012).
SYNC_OVERLAP = timedelta(minutes=1)
# Deleted records are reported for this long; an older cursor must sync everything again.
TOMBSTONE_RETENTION = timedelta(days=90)
# The stored response to a write with an `Idempotency-Key` is replayed for this long (mampio.api.idempotency).
IDEMPOTENCY_RETENTION = timedelta(days=30)
# The nightly cleanup deletes this many expired records per transaction, so its row locks are short.
EXPIRED_BATCH = 1000

TOMBSTONE_TYPES: dict[type[Model], str] = {
    ShoppingList: Tombstone.Type.SHOPPING_LIST,
    ShoppingItem: Tombstone.Type.SHOPPING_ITEM,
    Department: Tombstone.Type.DEPARTMENT,
    Article: Tombstone.Type.ARTICLE,
    Recipe: Tombstone.Type.RECIPE,
    MealPlanEntry: Tombstone.Type.MEAL_PLAN_ENTRY,
}


class InvalidCursorError(ServiceError):
    """The change feed's `since` is not a cursor the server gave out."""

    code = "invalid_cursor"


class CursorExpiredError(ServiceError):
    """The cursor is older than the tombstones; the app must sync everything again."""

    code = "cursor_expired"


class SyncChangesData(TypedDict):
    """The change feed's response (docs/sync.md)."""

    cursor: str
    full: bool
    shopping_lists: list[dict[str, Any]]
    shopping_items: list[dict[str, Any]]
    departments: list[dict[str, Any]]
    articles: list[dict[str, Any]]
    recipes: list[dict[str, Any]]
    meal_plan_entries: list[dict[str, Any]]
    deleted: list[dict[str, Any]]


def _deletes_the_account(origin: object) -> bool:
    """Whether a delete was started by deleting users (an instance or a queryset), which needs no tombstones."""
    return isinstance(origin, User) or getattr(origin, "model", None) is User


def record_tombstone(instance: Model, origin: object = None) -> None:
    """Store a tombstone for a deleted synced record; called by the post_delete signals.

    Deleting a whole account stores none: the tombstones would go with the account anyway.
    """
    record_type = TOMBSTONE_TYPES.get(type(instance))
    if record_type is None or _deletes_the_account(origin):
        return
    if isinstance(instance, ShoppingItem):
        if isinstance(origin, ShoppingList) and origin.pk == instance.shopping_list_id:
            user_id = origin.user_id
        else:
            user_id = ShoppingList.objects.filter(pk=instance.shopping_list_id).values_list("user_id", flat=True).first()
            if user_id is None:
                return
    else:
        user_id = instance.user_id  # pyright: ignore[reportAttributeAccessIssue]
    Tombstone.objects.create(user_id=user_id, type=record_type, object_id=instance.pk)


def expired_tombstones() -> QuerySet[Tombstone]:
    """Return the tombstones of all users that no accepted cursor needs any more.

    They outlive TOMBSTONE_RETENTION by SYNC_OVERLAP, because the feed reaches that much further back than the cursor.
    """
    return Tombstone.objects.filter(deleted_at__lt=timezone.now() - TOMBSTONE_RETENTION - SYNC_OVERLAP)


def expired_idempotency_records() -> QuerySet[IdempotencyRecord]:
    """Return the stored responses of all users that are older than IDEMPOTENCY_RETENTION."""
    return IdempotencyRecord.objects.filter(created_at__lt=timezone.now() - IDEMPOTENCY_RETENTION)


def _delete_in_batches(expired: QuerySet[Any]) -> int:
    """Delete the records in short transactions of EXPIRED_BATCH and return how many there were.

    Records locked by a request are skipped: that request is deleting them itself. Waiting for it while holding other
    records could deadlock with it.
    """
    total = 0
    while True:
        with transaction.atomic():
            batch = list(expired.select_for_update(skip_locked=True).values_list("pk", flat=True)[:EXPIRED_BATCH])
            expired.filter(pk__in=batch).delete()
        total += len(batch)
        if len(batch) < EXPIRED_BATCH:
            return total


def delete_expired_sync_data() -> tuple[int, int]:
    """Delete the expired sync data of all users; return the number of stored responses and of tombstones.

    For the nightly command, not for a request: unlike the rest of this module it is not bound to one user.
    """
    return _delete_in_batches(expired_idempotency_records()), _delete_in_batches(expired_tombstones())


def touch_department_references(department: Department, origin: object = None) -> None:
    """Mark the items and articles of a department that is being deleted as changed for the change feed."""
    if _deletes_the_account(origin):
        return
    now = timezone.now()
    ShoppingItem.objects.filter(department=department).update(updated_at=now)
    Article.objects.filter(department=department).update(updated_at=now)


def parse_sync_cursor(value: str) -> datetime:
    """Read a cursor the change feed gave out; raises InvalidCursorError for anything else.

    A cursor from the future (beyond the overlap, which allows for small clock corrections) is invalid too.
    """
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        raise InvalidCursorError(_("This is not a sync cursor."), field="since") from None
    if moment.tzinfo is None or moment > timezone.now() + SYNC_OVERLAP:
        raise InvalidCursorError(_("This is not a sync cursor."), field="since")
    return moment


def _changed_since(queryset: QuerySet, threshold: datetime | None) -> QuerySet:
    return queryset if threshold is None else queryset.filter(updated_at__gte=threshold)


def _sync_threshold(since: datetime | None) -> datetime | None:
    """Return from when on changed records belong in the feed; raises CursorExpiredError for too old a cursor."""
    if since is None:
        return None
    if since < timezone.now() - TOMBSTONE_RETENTION:
        raise CursorExpiredError(_("The sync cursor has expired. Sync everything again."), field="since")
    return since - SYNC_OVERLAP


def recipe_text_size(recipes: QuerySet[Recipe] | Sequence[Recipe]) -> int:
    """Return how many characters the steps and ingredient names of the recipes have, without reading them.

    Finding the ingredients of the steps takes time in proportion to it (see workload.LARGE_READ_TEXT).
    """
    steps = RecipeStep.objects.filter(recipe__in=recipes).aggregate(size=Sum(Length("text")))["size"]
    names = RecipeIngredient.objects.filter(recipe__in=recipes).aggregate(size=Sum(Length("name")))["size"]
    return (steps or 0) + (names or 0)


def sync_text_size(user: User, since: datetime | None) -> int:
    """Return the `recipe_text_size` of the recipes that `sync_changes` would return.

    Raises CursorExpiredError as sync_changes does.
    """
    return recipe_text_size(_changed_since(user.recipes.all(), _sync_threshold(since)))


def sync_changes(
    user: User, since: datetime | None, *, absolute_url: Callable[[str], str] = lambda value: value
) -> SyncChangesData:
    """Return the user's records changed since the cursor `since` (all of them for None) and the deletions since.

    Removes the user's expired tombstones. Raises CursorExpiredError for a cursor older than TOMBSTONE_RETENTION.
    `absolute_url` turns stored image paths into full URLs.
    """
    now = timezone.now()
    threshold = _sync_threshold(since)
    expired_tombstones().filter(user=user).delete()
    lists = _changed_since(user.shopping_lists.all(), threshold)
    items = _changed_since(
        ShoppingItem.objects.filter(shopping_list__user=user).select_related("department"), threshold
    )
    departments = _changed_since(user.departments.all(), threshold)
    articles = _changed_since(user.articles.select_related("department"), threshold)
    recipes = _changed_since(user.recipes.prefetch_related("ingredients", "steps"), threshold)
    entries = _changed_since(user.meal_plan_entries.all(), threshold)
    tombstones = [] if threshold is None else user.tombstones.filter(deleted_at__gte=threshold).order_by("pk")
    return {
        "cursor": now.isoformat(),
        "full": since is None,
        "shopping_lists": [presenters.shopping_list_data(record, summary=True) for record in lists],
        "shopping_items": [presenters.item_data(record) for record in items],
        "departments": [
            {**department_data(record), "position": record.position, "updated_at": record.updated_at.isoformat()}
            for record in departments
        ],
        "articles": [
            {**presenters.article_data(record), "updated_at": record.updated_at.isoformat()} for record in articles
        ],
        "recipes": [
            presenters.recipe_data(record, absolute_url=absolute_url, step_ingredients=step_ingredients, ai_mark=True)
            for record in recipes
        ],
        "meal_plan_entries": [
            {"id": entry.pk, "date": entry.date.isoformat(), "meal": entry.meal, "recipe_id": entry.recipe_id,
             "updated_at": entry.updated_at.isoformat()}
            for entry in entries
        ],
        "deleted": [
            {"type": tombstone.type, "id": tombstone.object_id, "deleted_at": tombstone.deleted_at.isoformat()}
            for tombstone in tombstones
        ],
    }


def delete_account(user: User, *, apple_authorization_code: str = "", apple_refresh_token: str = "") -> bool:
    """Delete the user and everything they own, including recipe image files (uploaded and downloaded).

    Lists, items, articles, departments, recipes with ingredients and steps, meal plan entries, API tokens and
    the allauth email addresses and social accounts go with the user through CASCADE. Each deleted recipe's
    image file is removed by the Recipe post_delete signal through delete_file_on_commit, so only after the
    transaction commits; a failed delete keeps the files.

    Afterwards Mampio's access to a connected Apple account is revoked at Apple, over the network, with a fresh
    authorization code from the native app or the refresh token of a web sign-in. A failure there is only logged.
    Returns False when an Apple account was connected and could not be revoked, so the user has to remove Mampio
    there themselves.
    """
    apple_accounts = list(SocialAccount.objects.filter(user=user, provider="apple"))
    with transaction.atomic():
        user.delete()
    return revoke_apple_access(
        apple_accounts, authorization_code=apple_authorization_code, refresh_token=apple_refresh_token
    )


_INGREDIENT_NOTE = re.compile(r"\([^)]*\)|,.*$")
_WORD = re.compile(r"[^\W\d_]+")
_PLURAL_ENDINGS = ("en", "er", "n", "e", "s")
# Words in an ingredient name that say how or how much, not what: never matched on their own.
_FILLER_WORDS = {
    "frisch", "gehackt", "klein", "groß", "gross", "rot", "grün", "gelb", "weiß", "fein", "grob", "gemahl",
    "getrocknet", "etwa", "optional", "prise", "stück", "und", "oder", "zum", "nach", "belieb", "geschmack",
    "für", "mit", "tl", "el", "ml", "g", "kg", "dos", "pack", "packung", "bund", "zeh", "tass", "pulv", "past",
}
# A capitalised word before another noun in a name, ending like an adjective: "Rote Zwiebel", "Schwarze Bohnen".
_NAME_ADJECTIVE = re.compile(r"[A-ZÄÖÜ][a-zäöüß]+(?:e|er|es|en|em)")
# Generic last parts of compounds: "Soße" alone is not "Sojasoße", "Saft" not "Zitronensaft".
_GENERIC_TAILS = {"soß", "soße", "sauc", "sauce", "saft", "pulv", "pulver", "past", "paste", "mark"}
# What may follow the ingredient inside one compound and still mean the same ingredient: "Knoblauchzehe",
# "Tofuwürfel", "Lorbeerblatt". Anything else makes another ingredient: "Tomatenmark", "Paprikapulver".
_PART_WORDS = {
    "zeh", "zehe", "zehen", "flock", "flocken", "würfel", "würfeln", "streifen", "blatt", "blätt", "blätter", "röschen", "scheib",
    "scheiben",
}


def _word_stem(word: str) -> str:
    """Lowercase a word and cut one simple German plural or inflection ending (Tomaten → tomat, Eier → ei)."""
    word = word.lower()
    for ending in _PLURAL_ENDINGS:
        if word.endswith(ending) and len(word) - len(ending) >= 2:
            return word[: -len(ending)]
    return word


def _ingredient_keys(name: str) -> frozenset[str]:
    """Return the stems that identify an ingredient: its nouns, without notes, adjectives, and fillers."""
    tokens = _INGREDIENT_NOTE.sub(" ", name).split()
    tokens = [
        token for position, token in enumerate(tokens)
        if not (
            _NAME_ADJECTIVE.fullmatch(token)
            and position + 1 < len(tokens)
            and tokens[position + 1][:1].isupper()
        )
    ]
    words = [word for token in tokens for word in _WORD.findall(token)]
    nouns = [word for word in words if word[0].isupper()] or words
    return frozenset(
        key
        for noun in nouns
        if not {_word_stem(noun), noun.lower()} & _FILLER_WORDS
        for key in (_word_stem(noun), noun.lower())
    )


def _word_forms(word: str) -> set[str]:
    """Return the forms a step word is compared in: as written (lowercased) and as its stem."""
    return {_word_stem(word), word.lower()}


class _KeyIndex:
    """Finds the ingredients (by their key sets) that a step word names.

    Looks words up instead of comparing every key with every word: with long names and steps that comparison took
    minutes for one page.
    """

    def __init__(self, key_sets: Iterable[frozenset[str]]) -> None:
        self._exact: dict[str, set[int]] = {}
        self._endings: dict[str, set[int]] = {}
        self._without_part: dict[str, set[int]] = {}
        self._key_sets = list(key_sets)
        for number, key_set in enumerate(self._key_sets):
            for key in key_set:
                self._exact.setdefault(key, set()).add(number)
                for start in range(len(key) - 3):
                    self._endings.setdefault(key[start:], set()).add(number)
                for part in _PART_WORDS:
                    if key.endswith(part):
                        self._without_part.setdefault(key[:-len(part)], set()).add(number)
        self._longest = max((len(key) for key in self._exact), default=0)

    def named_by(self, word: str) -> list[frozenset[str]]:
        """Return the key sets the word names: those with exactly this word, otherwise those it is a compound of."""
        forms = _word_forms(word)
        found = set().union(*(self._exact.get(form, ()) for form in forms))
        if not found:
            found = set().union(*(self._in_compound(form) for form in forms))
        return [self._key_sets[number] for number in sorted(found)]

    def _in_compound(self, form: str) -> set[int]:
        """Match one word form in a compound that means the same ingredient.

        Kirschtomaten matches tomat, Reis matches Basmatireis, Knoblauch matches Knoblauchzehen and the other way
        round. A compound with another meaning does not: Tomaten is not Tomatenmark, Soße is not Sojasoße.
        """
        found = set(self._without_part.get(form, ()))
        if len(form) >= 4 and form not in _GENERIC_TAILS:
            found |= self._endings.get(form, set())
        for start in range(max(0, len(form) - self._longest), len(form) - 3):
            found |= self._exact.get(form[start:], set())
        for part in _PART_WORDS:
            if form.endswith(part):
                found |= self._exact.get(form[:-len(part)], set())
        return found


# Seasonings that nearly every step uses; they would crowd the chips.
_SEASONING_KEYS = {"salz", "pfeff", "pfeffer"}
_STEP_NUMBER = r"(?:\d+(?:[.,]\d+)?(?:/\d+)?(?:\s*[½¼¾⅓⅔])?|[½¼¾⅓⅔])"
_STEP_AMOUNT = rf"(?:{_STEP_NUMBER}(?:\s*[-–]\s*{_STEP_NUMBER})?|(?i:eine[nr]?|ein))"
_STEP_UNIT = (
    r"(?:EL|TL|g|kg|ml|l|cl|Prisen?|Zehen?|Stück|Dosen?|Bund|Handvoll|Msp\.?|Scheiben?|Becher|Tassen?|cm"
    r"|Stangen?)"
)
# A quantity right before the ingredient word: "1 Knoblauchzehe", "2 EL gehacktes Olivenöl", "¼–½ TL Chili",
# "einer halben Limette", "die Hälfte der Zwiebeln", "den restlichen Oregano". At most one lowercase adjective sits
# between quantity and word.
_QUANTITY_BEFORE = re.compile(
    r"(?<!\w)(?:(?P<half>(?i:eine[nr]?|ein)\s+halbe[nrs]?|(?:die\s+|der\s+)?Hälfte(?:\s+(?:der|des|vom|von\s+den))?)"
    rf"|(?P<amount>{_STEP_AMOUNT})(?:\s+(?P<unit>{_STEP_UNIT})\b)?"
    r"|(?:den\s+|die\s+|das\s+)?(?P<rest>Rest(?:\s+(?:der|des|vom|von\s+den))?|restliche[nrs]?))"
    r"(?:\s+[a-zäöüß]+)?\s+$"
)
# A quantity with a unit in brackets right after the word: "Olivenöl (2 EL)". Not after a comma: in "Tomaten,
# 150 ml Brühe" the quantity belongs to the next word.
_QUANTITY_AFTER = re.compile(rf"^\s*\(\s*(?P<amount>{_STEP_AMOUNT})\s+(?P<unit>{_STEP_UNIT})\b")
_SPOKEN_AMOUNTS = {"ein": "1", "eine": "1", "einen": "1", "einer": "1"}
_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")


def _step_quantity(text: str, start: int, end: int) -> str | None:
    """Return the quantity the step gives for the word at text[start:end], or None when it gives none."""
    before = _QUANTITY_BEFORE.search(text[max(0, start - 40):start])
    match = before or _QUANTITY_AFTER.match(text[end:end + 20])
    if not match:
        return None
    groups = match.groupdict()
    if groups.get("half"):
        return "½"
    if groups.get("rest"):
        return _("remaining")
    amount = _SPOKEN_AMOUNTS.get(groups["amount"].lower(), groups["amount"].strip())
    return f"{amount} {groups['unit']}" if groups.get("unit") else amount


def _quantity_range(quantity: str) -> tuple[list[str], float, float] | None:
    """Return the first word and the lowest and highest number of a stored quantity ("300–400 ml"), if it has one."""
    numbers = _NUMBER.findall(_INGREDIENT_NOTE.sub(" ", quantity))
    if not numbers:
        return None
    low, high = (float(n.replace(",", ".")) for n in (numbers[0], numbers[:2][-1]))
    return _WORD.findall(quantity)[:1], low, high


def _qualifiers(name: str, keys: frozenset[str]) -> set[str]:
    """Return the stems of the words in a name beyond its keys, long enough to tell it apart ("edelsüß", "heiß")."""
    return {_word_stem(word) for word in _WORD.findall(name) if len(word) >= 4 and not _word_forms(word) & keys}


class _SameNamed:
    """Ingredients of one recipe with the same name; picks the one a mention means."""

    def __init__(self, group: list[int], names: Sequence[str], quantities: Sequence[str], keys: frozenset[str]) -> None:
        self.last_used = group[0]
        # The first ingredient with each qualifier.
        self._qualifiers: dict[str, int] = {}
        self._ranges: list[tuple[int, tuple[list[str], float, float]]] = []
        for index in group:
            for qualifier in _qualifiers(names[index], keys):
                self._qualifiers.setdefault(qualifier, index)
            if index < len(quantities) and (stored := _quantity_range(quantities[index])):
                self._ranges.append((index, stored))
        self._longest = max(map(len, self._qualifiers), default=0)

    def pick(self, neighbours: Iterable[str], quantity: str | None) -> int:
        """Pick by a word next to the mention, then by its quantity; otherwise the one used last, or the first."""
        qualified = [
            self._qualifiers[neighbour[:end]] for neighbour in neighbours
            for end in range(1, min(len(neighbour), self._longest) + 1) if neighbour[:end] in self._qualifiers
        ]
        if qualified:
            self.last_used = min(qualified)
        elif quantity and (numbers := _NUMBER.findall(quantity)):
            value, unit = float(numbers[0].replace(",", ".")), _WORD.findall(quantity)[:1]
            self.last_used = next(
                (index for index, (word, low, high) in self._ranges if word == unit and low <= value <= high),
                self.last_used,
            )
        return self.last_used


class StepIngredient(TypedDict):
    """One ingredient a step mentions: its index in the recipe and the quantity the step text gives, if any."""

    index: int
    quantity: str | None


def match_step_ingredients(
    ingredient_names: Sequence[str], step_texts: Sequence[str], ingredient_quantities: Sequence[str] = ()
) -> list[list[StepIngredient]]:
    """For each step text, return the ingredients whose name the step mentions, with the step's own quantity.

    A guess from the text alone (there is no stored link): names are reduced to their nouns, notes such as
    "(abgetropft)" or ", fest" and adjectives such as "Rote" are dropped, and simple plural and compound differences
    are tolerated, but a compound with another meaning is another ingredient (Tomaten, Tomatenmark). A word that
    names an ingredient exactly goes only to that ingredient. Seasonings such as salt and pepper are left out. The
    quantity is the one written right before the word ("1 Knoblauchzehe", "2 EL Olivenöl", "die Hälfte der
    Zwiebeln") or right after it with a unit; None when the step gives none.

    Ingredients with the same name ("Gemüsebrühe (zum Einweichen)", "Gemüsebrühe (für die Soße)") share each mention:
    it goes to the one whose other words stand next to it ("heißer Gemüsebrühe"), else whose quantity
    (`ingredient_quantities`, in the same order as the names) fits the step's, else the one used last, else the first.
    """
    keys = [_ingredient_keys(name) for name in ingredient_names]
    groups: dict[frozenset[str], list[int]] = {}
    for index, key_set in enumerate(keys):
        if key_set and not key_set & _SEASONING_KEYS:
            groups.setdefault(key_set, []).append(index)
    same_named = {
        key_set: _SameNamed(group, ingredient_names, ingredient_quantities, key_set)
        for key_set, group in groups.items() if len(group) > 1
    }
    key_index = _KeyIndex(groups)
    named_by = cache(key_index.named_by)
    matches: list[list[StepIngredient]] = []
    for text in step_texts:
        words = list(_WORD.finditer(text))
        hits: dict[int, str | None] = {}
        seen: dict[str, str | None] = {}
        for position, word in enumerate(words):
            named = named_by(word.group())
            if not named:
                continue
            # Without same-named ingredients to choose from, a repeated word only adds a quantity still missing.
            repeated = word.group() in seen and same_named.keys().isdisjoint(named)
            if repeated and seen[word.group()]:
                continue
            quantity = _step_quantity(text, word.start(), word.end())
            if repeated and not quantity:
                continue
            seen[word.group()] = quantity
            neighbours = [_word_stem(w.group()) for w in words[max(0, position - 1):position + 2] if w is not word]
            for key_set in named:
                same = same_named.get(key_set)
                index = same.pick(neighbours, quantity) if same else groups[key_set][0]
                hits[index] = hits.get(index) or quantity
        matches.append([{"index": index, "quantity": hits[index]} for index in sorted(hits)])
    return matches


class StepNeed(TypedDict):
    """An ingredient shown with a step: its index in the recipe's ingredients and what to show for it.

    `quantity` is "" when neither the step nor the ingredient gives one, and when a partly used ingredient's full
    quantity has no number ("nach Geschmack"): "of to taste" would say nothing.
    """

    index: int
    quantity: str
    partly: bool


def step_ingredients(ingredients: Sequence[RecipeIngredient], steps: Sequence[RecipeStep]) -> list[list[StepNeed]]:
    """Per step, the ingredients it mentions, as the web pages and the API show them.

    The quantity is the step's own when its text gives one; otherwise the full quantity, marked as partly used
    when the ingredient appears in more than one step. "remaining" is in the active language.
    """
    matches = match_step_ingredients(
        [i.name for i in ingredients], [s.text for s in steps], [i.quantity for i in ingredients]
    )
    uses = Counter(match["index"] for step in matches for match in step)

    def need(match: StepIngredient) -> StepNeed:
        partly = not match["quantity"] and uses[match["index"]] > 1
        quantity = match["quantity"] or ingredients[match["index"]].quantity
        if partly and not any(character.isnumeric() for character in quantity):  # isnumeric() knows "½" too
            quantity = ""
        return {"index": match["index"], "quantity": quantity, "partly": partly}

    return [[need(match) for match in step] for step in matches]
