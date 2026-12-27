"""Forms and formsets of the web UI. Querysets and choices are always limited to the signed-in user's
records.
"""

import unicodedata
from typing import Any, Literal, TypeVar, cast
from uuid import uuid4

from django import forms
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import UploadedFile
from django.db.models import Prefetch
from django.forms import BaseInlineFormSet, BaseModelFormSet, inlineformset_factory, modelformset_factory
from django.forms.formsets import DELETION_FIELD_NAME
from django.core.validators import URLValidator
from django.utils.translation import gettext_lazy as _
from rest_framework.exceptions import ValidationError as DRFValidationError

from accounts.models import User

from .departments import department_choices
from .errors import ServiceError
from .validation import DESCRIPTION_LIMIT, SERVINGS_LIMIT, STEP_LIMIT, check_import_size, check_recipe_lines, parse_json
from .workload import count_user_work
from .api.serializers import RecipeSerializer, ShoppingListSerializer
from .models import Department, Article, MealPlanEntry, Recipe, RecipeIngredient, RecipeStep, ShoppingItem, ShoppingList
from .services import (
    MAX_FORM_IMAGE_BYTES, _normalized_name, check_image_size, check_list_items, reencoded_upload, save_article,
)


class ShoppingListForm(forms.ModelForm):
    """Edit a list title, icon, and date. A missing icon stays the basket."""

    class Meta:
        model = ShoppingList
        fields = ("title", "icon", "date")
        labels = {"icon": _("Icon")}
        widgets = {
            "icon": forms.RadioSelect(),
            "date": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
        }
        input_formats = {"date": ["%Y-%m-%d"]}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["icon"].required = False

    def clean_icon(self):
        """Keep a known icon and use the basket when the field was left empty."""
        icon = self.cleaned_data.get("icon")
        if icon in ShoppingList.Icon.values:
            return icon
        return ShoppingList.Icon.BASKET


class ShoppingItemForm(forms.ModelForm):
    """Edit an item name and quantity. The name field suggests saved articles."""

    class Meta:
        model = ShoppingItem
        fields = ("name", "quantity", "department")
        widgets = {
            "name": forms.TextInput(
                attrs={
                    "autocomplete": "off",
                    "role": "combobox",
                    "aria-autocomplete": "list",
                    "aria-expanded": "false",
                }
            )
        }

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        department = _field(self, "department", forms.ModelChoiceField)
        department.queryset = user.departments.all()
        department.to_field_name = "code"
        department.choices = department_choices(user)
        self.initial["department"] = self.instance.department_code


class ArticleForm(forms.Form):
    """Create or rename a saved article, rejecting a duplicate name for this user."""

    name = forms.CharField(label=_("Article"), max_length=255)
    department = forms.ChoiceField(
        label=_("Department"),
        choices=(),
        required=False,
    )

    def __init__(self, *args, user, instance=None, **kwargs):
        self.user = user
        self.instance = instance
        super().__init__(*args, **kwargs)
        _field(self, "department", forms.ChoiceField).choices = department_choices(user)

    def clean_name(self):
        """Normalize the name and reject a blank or duplicate article."""
        name = _normalized_name(self.cleaned_data["name"])
        if not name:
            raise forms.ValidationError(_("Enter an article name."))
        queryset = self.user.articles.all()
        if self.instance is not None:
            queryset = queryset.exclude(pk=self.instance.pk)
        if queryset.filter(name__iexact=name).exists():
            raise forms.ValidationError(_("An article with this name already exists."))
        return name

    def save(self):
        """Create the article, or rename the instance this form was given."""
        return save_article(
            self.user, self.cleaned_data["name"], article=self.instance,
            department=self.cleaned_data["department"] if "department" in self.data else None,
        )


class ArticleEditorForm(forms.ModelForm):
    """One row of the article editor: name and department of a saved article."""

    class Meta:
        model = Article
        fields = ("name", "department")
        labels = {"name": _("Article")}
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-control"}),
            "department": forms.Select(attrs={"class": "form-select"}),
        }

    def __init__(self, *args, user, department_options=None, **kwargs):
        super().__init__(*args, **kwargs)
        department = _field(self, "department", forms.ModelChoiceField)
        department.queryset = user.departments.all()
        department.to_field_name = "code"
        department.choices = department_options if department_options is not None else department_choices(user)
        self.initial["department"] = self.instance.department_code

    def clean_name(self):
        """Return the normalized name; a blank name is an error."""
        name = _normalized_name(self.cleaned_data["name"])
        if not name:
            raise forms.ValidationError(_("Enter an article name."))
        return name


class BaseArticleEditorFormSet(BaseModelFormSet):
    """Validate the user's complete article draft, including deleted row IDs."""

    deletion_widget = forms.HiddenInput

    def __init__(self, *args, user, **kwargs):
        self.user = user
        self.department_options = department_choices(self.user)
        super().__init__(*args, queryset=user.articles.select_related("department"), **kwargs)

    def get_form_kwargs(self, index):
        """Pass the user and the shared department choices to every row."""
        return {**super().get_form_kwargs(index), "department_options": self.department_options, "user": self.user}

    def add_fields(self, form, index):
        """Limit each row's hidden id to the user's articles, so a foreign id is invalid."""
        super().add_fields(form, index)
        _field(form, "id", forms.ModelChoiceField).queryset = self.get_queryset()

    def clean(self):
        """Reject foreign or duplicate rows and names that collide, ignoring case, with another saved
        or edited article.
        """
        super().clean()
        if any(form.errors.get("id") for form in self.forms):
            raise forms.ValidationError(_("Invalid article selection."))
        ids = [form.cleaned_data["id"].pk for form in self.forms if form.cleaned_data.get("id")]
        if len(ids) != len(set(ids)):
            raise forms.ValidationError(_("Invalid article selection."))
        if any(self.errors):
            return
        names = {name.casefold() for name in self.user.articles.exclude(pk__in=ids).values_list("name", flat=True)}
        draft_names = {}
        for form in self.forms:
            if self.can_delete and form.cleaned_data.get(DELETION_FIELD_NAME):
                continue
            name = form.cleaned_data.get("name")
            if not name:
                continue
            key = name.casefold()
            if key in names:
                form.add_error("name", _("An article with this name already exists."))
            elif key in draft_names:
                message = _("An article with this name already exists.")
                form.add_error("name", message)
                draft_names[key].add_error("name", message)
            else:
                draft_names[key] = form


ArticleEditorFormSet = cast(
    "type[BaseArticleEditorFormSet]",
    modelformset_factory(
        Article, form=ArticleEditorForm, formset=BaseArticleEditorFormSet,
        extra=0, can_delete=True,
    ),
)


class DepartmentEditorForm(forms.ModelForm):
    """One row of the department editor; shows translated default names."""

    class Meta:
        model = Department
        fields = ("name",)
        labels = {"name": _("Department")}
        widgets = {"name": forms.TextInput(attrs={"class": "form-control"})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.initial["name"] = str(self.instance)

    def clean_name(self):
        """Return the normalized name; keep the stored name when the translated default was left
        unchanged.
        """
        name = _normalized_name(self.cleaned_data["name"])
        if not name:
            raise forms.ValidationError(_("Enter a department name."))
        if self.instance.pk and name == _normalized_name(str(self.instance)):
            return self.instance.name
        return name


class BaseDepartmentEditorFormSet(BaseModelFormSet):
    """Formset of the department editor over the user's departments, ordered by name."""

    deletion_widget = forms.HiddenInput

    def __init__(self, *args, user, **kwargs):
        self.user = user
        super().__init__(*args, queryset=user.departments.order_by("name", "id"), **kwargs)

    def add_fields(self, form, index):
        """Limit each row's hidden id to the user's departments, so a foreign id is invalid."""
        super().add_fields(form, index)
        _field(form, "id", forms.ModelChoiceField).queryset = self.get_queryset()

    def clean(self):
        """Reject foreign or duplicate rows and names that collide, ignoring case, with another saved
        or edited department.
        """
        super().clean()
        if any(form.errors.get("id") for form in self.forms):
            raise forms.ValidationError(_("Invalid department selection."))
        ids = [form.cleaned_data["id"].pk for form in self.forms if form.cleaned_data.get("id")]
        if len(ids) != len(set(ids)):
            raise forms.ValidationError(_("Invalid department selection."))
        if any(self.errors):
            return
        names = {str(department).casefold() for department in self.user.departments.exclude(pk__in=ids)}
        draft_names = {}
        for form in self.forms:
            if form.cleaned_data.get(DELETION_FIELD_NAME):
                continue
            name = form.cleaned_data.get("name")
            if not name:
                continue
            key = str(_(name)).casefold()
            message = _("A department with this name already exists.")
            if key in names:
                form.add_error("name", message)
            elif key in draft_names:
                form.add_error("name", message)
                draft_names[key].add_error("name", message)
            else:
                draft_names[key] = form


DepartmentEditorFormSet = cast(
    "type[BaseDepartmentEditorFormSet]",
    modelformset_factory(
        Department, form=DepartmentEditorForm, formset=BaseDepartmentEditorFormSet,
        extra=0, can_delete=True,
    ),
)


_RECIPE_KEYS = {
    "ingredients",
    "steps",
    "description",
    "image_url",
    "calories",
    "protein",
    "carbohydrates",
    "fiber",
    "fat",
    "preparation_minutes",
    "servings",
}
_LIST_KEYS = {"items", "date", "icon"}


def _import_kind(record: object) -> Literal["list", "recipe"] | None:
    """Classify one record as a list or a recipe. Mixed signals and unknown records return None."""
    if not isinstance(record, dict):
        return None
    recipe = bool(_RECIPE_KEYS & record.keys())
    shopping_list = bool(_LIST_KEYS & record.keys())
    if recipe and shopping_list:
        return None
    if recipe or ("title" in record and not shopping_list):
        return "recipe"
    if shopping_list:
        return "list"
    return None


def _split_import_payload(payload: object) -> tuple[list[Any] | None, list[Any] | None] | None:
    """Split wrapped or bare JSON into list and recipe records. A title alone is a recipe."""
    if isinstance(payload, dict) and {"lists", "recipes"} & payload.keys():
        lists = payload["lists"] if "lists" in payload else None
        recipes = payload["recipes"] if "recipes" in payload else None
        if lists is not None and not isinstance(lists, list):
            return None
        if recipes is not None and not isinstance(recipes, list):
            return None
        return lists, recipes

    records = [payload] if isinstance(payload, dict) else payload
    if not isinstance(records, list) or not records:
        return None
    lists, recipes = [], []
    for record in records:
        kind = _import_kind(record)
        if kind == "list":
            lists.append(record)
        elif kind == "recipe":
            recipes.append(record)
        else:
            return None
    return (lists or None), (recipes or None)


class ImportForm(forms.Form):
    """Accept JSON and split it into shopping lists and recipes."""

    json_data = forms.CharField(
        label=_("JSON"),
        widget=forms.Textarea(attrs={"class": "form-control font-monospace", "rows": 16}),
    )

    def __init__(self, *args, user, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)

    def clean_json_data(self) -> dict[str, Any]:
        """Parse the JSON and validate each side with the API serializers."""
        try:
            payload = parse_json(self.cleaned_data["json_data"])
        except ValueError as error:
            raise forms.ValidationError(_("Enter valid JSON.")) from error

        split = _split_import_payload(payload)
        if split is None:
            raise forms.ValidationError(
                _("Could not tell whether this is a shopping list or a recipe.")
            )
        lists, recipes = split
        try:
            check_import_size(lists=lists or [], recipes=recipes or [])
            count_user_work("import", self.user.pk)
        except ServiceError as error:
            raise forms.ValidationError(str(error)) from None
        return {
            "lists": self._validate(ShoppingListSerializer, lists),
            "recipes": self._validate(RecipeSerializer, recipes),
        }

    def _validate(self, serializer_class: type[Any], records: list[Any] | None) -> list[Any] | None:
        """Return validated records, or None when that side of the import was omitted."""
        if records is None:
            return None
        serializer = serializer_class(data=records, many=True, context={"user": self.user})
        try:
            serializer.is_valid(raise_exception=True)
        except DRFValidationError as error:
            raise forms.ValidationError(
                _("The JSON does not match the Mampio format.")
            ) from error
        return serializer.validated_data


class RecipeForm(forms.ModelForm):
    """Edit a recipe, including optional nutrition and an uploaded image or image URL."""

    image_url = forms.URLField(
        label=_("Image URL"),
        assume_scheme="https",
        required=False,
        max_length=500,
        validators=[URLValidator(schemes=["http", "https"])],
    )
    description = forms.CharField(
        label=_("Description"),
        required=False,
        max_length=DESCRIPTION_LIMIT,
        widget=forms.Textarea(attrs={"rows": 4}),
    )

    class Meta:
        model = Recipe
        fields = (
            "title",
            "description",
            "servings",
            "calories",
            "protein",
            "carbohydrates",
            "fiber",
            "fat",
            "preparation_minutes",
            "image",
            "image_url",
        )
        labels = {
            "title": _("Title"),
            "calories": _("Calories (kcal)"),
            "protein": _("Protein (g)"),
            "carbohydrates": _("Carbohydrates (g)"),
            "fiber": _("Fiber (g)"),
            "fat": _("Fat (g)"),
            "preparation_minutes": _("Preparation time (min)"),
            "servings": _("Servings"),
            "image": _("Image"),
        }
        widgets = {
            "calories": forms.NumberInput(attrs={"min": 0}),
            "protein": forms.NumberInput(attrs={"min": 0}),
            "carbohydrates": forms.NumberInput(attrs={"min": 0}),
            "fiber": forms.NumberInput(attrs={"min": 0}),
            "fat": forms.NumberInput(attrs={"min": 0}),
            "preparation_minutes": forms.NumberInput(attrs={"min": 0}),
            "servings": forms.NumberInput(attrs={"min": 1, "max": SERVINGS_LIMIT}),
        }

    def clean_image(self) -> object:
        """Re-encode a new upload as the API does, so neither its metadata (such as the place a photo was
        taken) nor its file name is stored; only the size limit is higher, for phone photos. The upload counts
        toward the hourly pictures of the recipe's owner. An unchanged or cleared image passes.
        """
        image = self.cleaned_data["image"]
        if not isinstance(image, UploadedFile):
            return image
        try:
            check_image_size(image.size or 0, limit=MAX_FORM_IMAGE_BYTES)  # before reading the file into memory
            count_user_work("picture", self.instance.user_id)
            return ContentFile(
                reencoded_upload(image.read(), limit=MAX_FORM_IMAGE_BYTES), name=f"{uuid4().hex}.webp"
            )
        except ServiceError as error:
            raise forms.ValidationError(str(error)) from None


_FieldT = TypeVar("_FieldT", bound=forms.Field)


def _field(form: forms.BaseForm, name: str, kind: type[_FieldT]) -> _FieldT:
    """Return the form's field `name` as the declared `kind`, so its queryset or choices can be set per user."""
    field = form.fields[name]
    if not isinstance(field, kind):
        raise TypeError(f"{type(form).__name__}.{name} is a {type(field).__name__}, not a {kind.__name__}.")
    return field


class OwnedMultipleChoiceField(forms.ModelMultipleChoiceField):
    """Keep ids that belong to the queryset and ignore the rest."""

    def _check_values(self, value):
        try:
            value = frozenset(value)
        except TypeError:
            raise forms.ValidationError(self.error_messages["invalid_list"], code="invalid_list")
        queryset = self.queryset
        assert queryset is not None, "the form sets the queryset in __init__"
        for pk in value:
            try:
                number = queryset.model._meta.pk.to_python(pk)
                if not -(2**63) <= number < 2**63:
                    raise ValueError
            except (ValueError, TypeError, forms.ValidationError):
                raise forms.ValidationError(
                    self.error_messages["invalid_pk_value"],
                    code="invalid_pk_value", params={"pk": pk},
                ) from None
        return queryset.filter(pk__in=value)


class ExportForm(forms.Form):
    """Choose the current user's lists and recipes to download as JSON."""

    lists = OwnedMultipleChoiceField(
        label=_("Shopping lists"),
        queryset=ShoppingList.objects.none(),
        required=False,
        widget=forms.CheckboxSelectMultiple,
    )
    recipes = OwnedMultipleChoiceField(
        label=_("Recipes"),
        queryset=Recipe.objects.none(),
        required=False,
        widget=forms.CheckboxSelectMultiple,
    )

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        _field(self, "lists", forms.ModelMultipleChoiceField).queryset = user.shopping_lists.prefetch_related(Prefetch("items", queryset=ShoppingItem.objects.select_related("department")))
        _field(self, "recipes", forms.ModelMultipleChoiceField).queryset = user.recipes.prefetch_related("ingredients", "steps")

    def clean(self):
        """Require at least one list or recipe."""
        super().clean()
        cleaned = self.cleaned_data
        if not cleaned.get("lists") and not cleaned.get("recipes"):
            raise forms.ValidationError(_("Choose at least one shopping list or recipe."))
        return cleaned


class MealPlanDayForm(forms.Form):
    """Pick a recipe for one day in the meal plan."""

    date = forms.DateField(widget=forms.HiddenInput())
    meal = forms.ChoiceField(choices=MealPlanEntry.Meal.choices, widget=forms.HiddenInput())
    recipe = forms.ModelChoiceField(
        label=_("Recipe"),
        queryset=Recipe.objects.none(),
        widget=forms.Select(attrs={"class": "form-select"}),
    )

    def __init__(self, *args, user, recipes: list[Recipe] | None = None, **kwargs):
        """Validate against the user's recipes; render `recipes` (already loaded by the caller, so
        the seven forms of a week share one query) instead of querying the catalog again.
        """
        super().__init__(*args, **kwargs)
        field = _field(self, "recipe", forms.ModelChoiceField)
        field.queryset = Recipe.objects.filter(user=user).order_by("title", "pk")
        if recipes is not None:
            field.choices = [("", field.empty_label), *((recipe.pk, field.label_from_instance(recipe)) for recipe in recipes)]


class AddRecipeToPlannerForm(forms.Form):
    """Choose a required calendar date, using the same native picker as list forms, and a meal (dinner by default)."""

    date = forms.DateField(
        label=_("Date"),
        input_formats=["%Y-%m-%d"],
        widget=forms.DateInput(
            format="%Y-%m-%d", attrs={"type": "date", "class": "form-control"}
        ),
    )
    meal = forms.ChoiceField(
        label=_("Meal"),
        choices=MealPlanEntry.Meal.choices,
        initial=MealPlanEntry.Meal.DINNER,
        widget=forms.Select(attrs={"class": "form-select"}),
    )


class AddRecipeToListForm(forms.Form):
    """Choose one of the user's lists, or name a new list for the recipe's ingredients."""

    shopping_list = forms.ModelChoiceField(
        label=_("Shopping list"),
        queryset=ShoppingList.objects.none(),
        required=False,
        empty_label=_("Choose a list"),
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    title = forms.CharField(
        label=_("New list"),
        max_length=255,
        required=False,
        widget=forms.TextInput(attrs={"class": "form-control"}),
    )
    servings = forms.IntegerField(
        required=False, min_value=1, max_value=SERVINGS_LIMIT, widget=forms.HiddenInput
    )

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        _field(self, "shopping_list", forms.ModelChoiceField).queryset = ShoppingList.objects.filter(user=user)

    def clean(self):
        """Require an existing list or a title for a new one."""
        super().clean()
        cleaned = self.cleaned_data
        title = _normalized_name(cleaned.get("title") or "")
        cleaned["title"] = title
        if not title and not cleaned.get("shopping_list"):
            raise forms.ValidationError(_("Choose a list or enter a title for a new one."))
        return cleaned


class OrderedEditorLineFormSet(BaseInlineFormSet):
    """Order and delete draft lines, restricting submitted IDs to their parent."""

    ordering_widget = forms.HiddenInput
    deletion_widget = forms.HiddenInput

    def add_fields(self, form, index):
        """Limit ids and departments to the owner of the parent record and preselect each line's
        department.
        """
        super().add_fields(form, index)
        _field(form, "id", forms.ModelChoiceField).queryset = self.get_queryset()
        if "department" in form.fields:
            department = _field(form, "department", forms.ModelChoiceField)
            department.queryset = self.instance.user.departments.all()
            department.to_field_name = "code"
            if not hasattr(self, "department_options"):
                self.department_options = department_choices(self.instance.user)
            department.choices = self.department_options
            form.initial["department"] = form.instance.department_code

    def clean(self) -> None:
        """Reject a line ID that is submitted more than once, also as a delete and an edit.

        Each form saves to the row its ID names, so a repeated ID would let one form overwrite or
        delete another's changes.
        """
        super().clean()
        seen: set[int] = set()
        for form in self.forms:
            line = getattr(form, "cleaned_data", {}).get("id")
            if line is None:
                continue
            if line.pk in seen:
                raise forms.ValidationError(_("Each line can only be submitted once."))
            seen.add(line.pk)
        try:
            self.check_count(len(self.forms) - len(self.deleted_forms))
        except ServiceError as error:
            raise forms.ValidationError(str(error)) from None

    def check_count(self, count: int) -> None:
        """Raise ServiceError when the parent record cannot have `count` lines."""
        if self.model is ShoppingItem:
            check_list_items(self.instance, count, adding=self.added_count())
        else:
            check_recipe_lines("ingredients" if self.model is RecipeIngredient else "steps", count)

    def added_count(self) -> int:
        """Return how many lines the draft adds to the stored ones (negative when it removes more)."""
        return len(self.forms) - len(self.deleted_forms) - self.initial_form_count()

    def save_ordered(self):
        """Delete removed lines, then save the rest with positions in the submitted order; return the
        saved lines.
        """
        for form in self.deleted_forms:
            if form.instance.pk:
                form.instance.delete()
        saved = []
        for position, form in enumerate(self.ordered_forms):
            line = form.save(commit=False)
            setattr(line, self.fk.name, self.instance)
            line.position = position
            line.save()
            saved.append(line)
        return saved


RecipeIngredientEditorFormSet = cast(
    "type[OrderedEditorLineFormSet]",
    inlineformset_factory(
        Recipe, RecipeIngredient, formset=OrderedEditorLineFormSet,
        fields=("name", "quantity"), extra=0, can_delete=True, can_order=True,
        widgets={
            # A combobox like the list editor's item names: article-suggestions.js suggests the saved articles.
            "name": forms.TextInput(
                attrs={
                    "class": "form-control",
                    "autocomplete": "off",
                    "role": "combobox",
                    "aria-autocomplete": "list",
                    "aria-expanded": "false",
                }
            ),
            "quantity": forms.TextInput(attrs={"class": "form-control"}),
        },
    ),
)


class RecipeStepEditorForm(forms.ModelForm):
    """One step in the recipe editor, limited to the length the import accepts."""

    text = forms.CharField(
        label=_("Step"),
        max_length=STEP_LIMIT,
        widget=forms.Textarea(attrs={"class": "form-control", "rows": 3}),
    )

    class Meta:
        model = RecipeStep
        fields = ("text",)


RecipeStepEditorFormSet = cast(
    "type[OrderedEditorLineFormSet]",
    inlineformset_factory(
        Recipe, RecipeStep, form=RecipeStepEditorForm, formset=OrderedEditorLineFormSet,
        extra=0, can_delete=True, can_order=True,
    ),
)


ShoppingItemEditorFormSet = cast(
    "type[OrderedEditorLineFormSet]",
    inlineformset_factory(
        ShoppingList, ShoppingItem, formset=OrderedEditorLineFormSet,
        fields=("name", "quantity", "department", "checked"), extra=0, can_delete=True, can_order=True,
        widgets={
            # A combobox like the add-item form: list-detail.js suggests the saved articles.
            "name": forms.TextInput(
                attrs={
                    "class": "form-control",
                    "autocomplete": "off",
                    "role": "combobox",
                    "aria-autocomplete": "list",
                    "aria-expanded": "false",
                }
            ),
            "quantity": forms.TextInput(attrs={"class": "form-control"}),
            "department": forms.Select(attrs={"class": "form-select"}),
            "checked": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        },
    ),
)


def delete_confirmation(user: User) -> Literal["password", "email", "word"]:
    """Return what the user is asked for to confirm deleting the account.

    The current password, or the email address for users without one. Nobody knows the random address of Apple's
    "Hide My Email" by heart, so users who have one and no password are asked for a word (`DeleteAccountForm.WORDS`).
    """
    if user.has_usable_password():
        return "password"
    return "word" if user.email.casefold().endswith("@privaterelay.appleid.com") else "email"


class DeleteAccountForm(forms.Form):
    """Confirm deleting the account with what `delete_confirmation` says.

    Users who are asked for the word can still give their address: the iPhone app up to build 6 asks for it.
    """

    # The English and German word, casefolded; both count in every language.
    WORDS = ("delete", "löschen")

    confirmation = forms.CharField(strip=False)

    def __init__(self, *args: Any, user: User, **kwargs: Any):
        super().__init__(*args, **kwargs)
        self.user = user
        self.asks_for = delete_confirmation(user)
        field = self.fields["confirmation"]
        if self.asks_for == "password":
            field.label = _("Current password")
            field.widget = forms.PasswordInput(attrs={"autocomplete": "current-password"})
        elif self.asks_for == "word":
            field.label = _("Type DELETE to confirm")
            field.help_text = _("Your account has no password, and Apple hides your email address.")
            field.widget = forms.TextInput(attrs={"autocomplete": "off"})
        else:
            field.label = _("Your email address")
            field.help_text = _("Your account has no password. Type your email address to confirm.")
            field.widget = forms.EmailInput(attrs={"autocomplete": "off"})

    def clean_confirmation(self) -> str:
        """Accept only what the class describes. Surrounding spaces and upper or lower case matter only in a password."""
        value = self.cleaned_data["confirmation"]
        if self.asks_for == "password":
            if not self.user.check_password(value):
                raise forms.ValidationError(_("The password is not correct."))
            return value
        # iOS may send the "Ö" as two characters (decomposed Unicode).
        typed = unicodedata.normalize("NFC", value.strip()).casefold()
        if typed == self.user.email.casefold() or (self.asks_for == "word" and typed in self.WORDS):
            return value
        if self.asks_for == "word":
            raise forms.ValidationError(_("This is not the right word. Type DELETE to confirm."))
        raise forms.ValidationError(_("The email address does not match your account."))


class PlannedMealsForm(forms.Form):
    """Choose which meals of the day the planner and home page show; at least one is required."""

    meals = forms.MultipleChoiceField(
        choices=MealPlanEntry.Meal.choices,
        widget=forms.CheckboxSelectMultiple,
        error_messages={"required": _("Choose at least one meal.")},
    )


class NameForm(forms.Form):
    """Enter the optional name in the settings; an empty one is valid and deletes the stored name."""

    name = forms.CharField(
        label=_("Name"),
        required=False,
        max_length=150,  # as the column User.first_name
        help_text=_("Optional. It is shown in the menu instead of your email address. Only you and the operator of Mampio see it."),
    )
