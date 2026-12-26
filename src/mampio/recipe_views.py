"""Web UI views for recipes: list, detail, editor, ingredients and steps, PDF, and adding a recipe
to the planner or a list.

Every view requires a login and only finds the signed-in user's recipes.
"""

from collections import Counter
from typing import Any, TypedDict
from urllib.parse import quote, urlencode

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db import transaction
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.templatetags.static import static
from django.urls import reverse
from django.utils.text import slugify
from django.utils.translation import gettext as _, ngettext
from django.views import View
from django.views.generic import CreateView, DeleteView

from .authentication import signed_in_user
from .forms import (
    AddRecipeToListForm, AddRecipeToPlannerForm, RecipeForm,
    RecipeIngredientEditorFormSet, RecipeStepEditorFormSet,
)
from .models import Recipe, RecipeIngredient, RecipeStep
from .errors import RecordLimitError, TooManyRequestsError
from .recipe_pdf import build_recipe_pdf
from .views import save_form_fields
from .workload import count_shared_page
from .services import (
    can_share_picture,
    check_new_recipe,
    check_recipe_lines_total,
    copy_recipe_to_list,
    delete_file_on_commit,
    generate_recipe_image,
    generated_pictures_left,
    match_step_ingredients,
    public_picture_url,
    recipe_servings,
    scaled_ingredients,
    search_recipes,
    ServiceError,
    reorder_recipes,
    set_meal_plan_recipe,
    set_owned_recipe_favorite,
    set_share_picture,
    share_recipe,
    unshare_recipe,
    sync_recipe_image,
    week_start_for,
)
from .validation import NAME_LIMIT, parse_json


class UserRecipeMixin(LoginRequiredMixin):
    """Limit recipe querysets to the signed-in user."""

    request: HttpRequest

    def get_queryset(self):
        """Return the signed-in user's recipes."""
        return Recipe.objects.filter(user=self.request.user)


class RecipeListView(LoginRequiredMixin, View):
    """Show every recipe of the signed-in user."""

    def get(self, request):
        """Show the user's recipes, filtered by every word of ?q= in title, description, or an ingredient and by
        ?favorites=1. A search is cut after NAME_LIMIT characters, because every word makes the query slower.
        """
        search_query = request.GET.get("q", "").strip()[:NAME_LIMIT]
        favorites_only = request.GET.get("favorites") == "1"
        recipes = Recipe.objects.filter(user=request.user).prefetch_related("ingredients")
        recipes = search_recipes(recipes, search_query)
        if favorites_only:
            recipes = recipes.filter(is_favorite=True)
        # Only the live search swaps the results alone; other HTMX requests (such as the editor's redirect
        # after saving) and history restores need the whole page.
        live_search = (request.headers.get("HX-Target") == "recipe-results"
                       and request.headers.get("HX-History-Restore-Request") != "true")
        return render(
            request,
            "mampio/recipes/overview.html#results" if live_search else "mampio/recipes/overview.html",
            {
                "recipes": recipes,
                "search_query": search_query,
                "favorites_only": favorites_only,
                "filters_active": bool(search_query or favorites_only),
                "live_search": live_search,
                "add_to_list_form": AddRecipeToListForm(user=request.user),
                "add_to_planner_form": AddRecipeToPlannerForm(auto_id="planner_%s"),
            },
        )


class RecipeFavoriteView(UserRecipeMixin, View):
    """Set the favorite state of an owned recipe.

    An HTMX request gets the re-rendered favourite button; a plain form post is redirected back to its
    originating page.
    """

    def post(self, request, pk):
        """Mark or unmark the recipe as favourite (is_favorite 0 or 1) and return to the detail page
        or the filtered list.
        """
        recipe = get_object_or_404(self.get_queryset(), pk=pk)
        value = request.POST.get("is_favorite")
        if value not in {"0", "1"}:
            return HttpResponseBadRequest(_("Invalid request."))
        set_owned_recipe_favorite(request.user, recipe_id=recipe.pk, is_favorite=value == "1")
        if request.headers.get("HX-Request") == "true":
            recipe.refresh_from_db(fields=["is_favorite"])
            return render(request, "mampio/components/favorite_button.html", {
                "recipe": recipe,
                "favorite_return_to": request.POST.get("return_to", ""),
                "search_query": request.POST.get("q", "").strip(),
            })
        if request.POST.get("return_to") == "detail":
            return redirect("mampio:recipe-detail", pk=recipe.pk)
        parameters = {}
        query = request.POST.get("q", "").strip()
        if query:
            parameters["q"] = query
        if request.POST.get("favorites") == "1":
            parameters["favorites"] = "1"
        url = reverse("mampio:recipes")
        if parameters:
            url = f"{url}?{urlencode(parameters)}"
        return redirect(url)


class RecipeReorderView(LoginRequiredMixin, View):
    """Save a new order for the signed-in user's recipes."""

    def post(self, request):
        """Save a new recipe order from a JSON body `{"recipe_ids": [...]}`; 204, or 400 for invalid
        input.
        """
        try:
            payload = parse_json(request.body)
            reorder_recipes(request.user, [int(value) for value in payload["recipe_ids"]])
        except (ValueError, KeyError, TypeError, OverflowError):  # int() of Infinity overflows
            return HttpResponseBadRequest(_("Invalid order."))
        return HttpResponse(status=204)


class RecipeCreateView(LoginRequiredMixin, CreateView):
    """Create a recipe owned by the signed-in user."""

    model = Recipe
    form_class = RecipeForm
    template_name = "mampio/recipes/form.html"

    def get_form_kwargs(self) -> dict[str, Any]:
        """Give the form a recipe that already has its owner, against whose limits an uploaded picture counts."""
        return {**super().get_form_kwargs(), "instance": Recipe(user=signed_in_user(self.request))}

    def form_valid(self, form):
        """Save the new recipe and confirm with a message; a user at the recipe limit gets the form again with an
        error.
        """
        try:
            check_new_recipe(signed_in_user(self.request))
        except RecordLimitError as error:
            form.add_error("title", str(error))
            return self.form_invalid(form)
        response = super().form_valid(form)
        messages.success(self.request, _("Recipe created."))
        assert self.object is not None, "saved by the create view"
        sync_recipe_image(self.object, previous_url="", uploaded=bool(self.request.FILES.get("image")))
        if self.object.image_download_error:
            messages.warning(self.request, self.object.image_download_error)
        return response

    def get_success_url(self):
        """Go to the new recipe."""
        assert self.object is not None, "set by the create view before redirecting"
        return reverse("mampio:recipe-detail", kwargs={"pk": self.object.pk})

    def get_context_data(self, **kwargs):
        """Add the cancel link back to the recipe list."""
        context = super().get_context_data(**kwargs)
        context["cancel_url"] = reverse("mampio:recipes")
        return context


class RecipeUpdateView(UserRecipeMixin, View):
    """Edit the whole recipe as a draft and save all sections atomically."""

    def get(self, request, pk):
        """Show the recipe editor."""
        recipe = get_object_or_404(self.get_queryset(), pk=pk)
        return self.render_editor(request, recipe)

    def post(self, request, pk):
        """Save the recipe with its ingredients and steps in their new order, then return to the
        recipe or the overview.

        Invalid input re-renders the editor with 422; HTMX requests get the target page directly.
        """
        recipe = get_object_or_404(self.get_queryset(), pk=pk)
        previous_url, previous_image = recipe.image_url, recipe.image
        form = RecipeForm(request.POST, request.FILES, instance=recipe)
        ingredients = RecipeIngredientEditorFormSet(request.POST, instance=recipe, prefix="ingredients")
        steps = RecipeStepEditorFormSet(request.POST, instance=recipe, prefix="steps")
        valid = [form.is_valid(), ingredients.is_valid(), steps.is_valid()]
        if all(valid):
            try:
                check_recipe_lines_total(signed_in_user(request), adding=ingredients.added_count() + steps.added_count())
            except RecordLimitError as error:
                form.add_error(None, str(error))
                valid.append(False)
        if all(valid):
            with transaction.atomic():
                save_form_fields(form)
                ingredients.save_ordered()
                steps.save_ordered()
                if previous_image.name != recipe.image.name:
                    delete_file_on_commit(previous_image)
                    recipe.image_ai_generated = False
                    recipe.save(update_fields=["image_ai_generated"])
                sync_recipe_image(recipe, previous_url=previous_url, uploaded=bool(request.FILES.get("image")))
            messages.success(request, _("Recipe updated."))
            if recipe.image_download_error:
                messages.warning(request, recipe.image_download_error)
            if request.headers.get("HX-Request") == "true":
                if request.GET.get("return_to") == "overview":
                    response = RecipeListView().get(request)
                else:
                    recipe = self.get_queryset().prefetch_related("ingredients", "steps").get(pk=pk)
                    response = render(request, "mampio/recipes/detail.html", RecipeDetailView()._context(request, recipe))
                response["HX-Push-Url"] = self.return_url(request, recipe)
                return response
            return redirect(self.return_url(request, recipe))
        return self.render_editor(request, recipe, form=form, ingredients=ingredients, steps=steps, status=422)

    def return_url(self, request, recipe):
        """Return the recipe list when ?return_to=overview, otherwise the recipe."""
        if request.GET.get("return_to") == "overview":
            return reverse("mampio:recipes")
        return reverse("mampio:recipe-detail", args=[recipe.pk])

    def render_editor(self, request, recipe, *, form=None, ingredients=None, steps=None, status=200):
        """Render the recipe editor with its ingredient and step formsets."""
        if form is None:
            form = RecipeForm(instance=recipe)
        for field in form.fields.values():
            if not isinstance(field.widget, forms.CheckboxInput):
                field.widget.attrs["class"] = "form-control"
        response = render(request, "mampio/recipes/editor.html", {
            "recipe": recipe, "form": form,
            "ingredient_formset": ingredients if ingredients is not None else RecipeIngredientEditorFormSet(instance=recipe, prefix="ingredients"),
            "step_formset": steps if steps is not None else RecipeStepEditorFormSet(instance=recipe, prefix="steps"),
            "cancel_url": self.return_url(request, recipe),
            "articles": signed_in_user(request).articles.select_related("department"),
        }, status=status)
        response["X-Recipe-Editor"] = "true"
        return response


class RecipeDeleteView(UserRecipeMixin, DeleteView):
    """Delete one recipe belonging to the signed-in user."""

    model = Recipe
    template_name = "mampio/recipes/confirm_delete.html"

    def form_valid(self, form):
        """Delete the recipe and confirm with a message."""
        response = super().form_valid(form)
        messages.success(self.request, _("Recipe deleted."))
        return response

    def get_success_url(self):
        """Go back to the recipe list."""
        return reverse("mampio:recipes")


class RecipePdfView(UserRecipeMixin, View):
    """Download one recipe as a PDF in the active UI language."""

    def get(self, request, pk):
        """Return the recipe as a PDF download named after its title."""
        recipe = get_object_or_404(
            self.get_queryset().prefetch_related("ingredients", "steps"), pk=pk
        )
        pdf_bytes = build_recipe_pdf(recipe)
        filename = f"{slugify(recipe.title) or 'recipe'}.pdf"
        response = HttpResponse(pdf_bytes, content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        return response


class StepChip(TypedDict):
    """An ingredient shown with a step: index (to strike it everywhere), the ingredient, and what to show."""

    index: int
    ingredient: RecipeIngredient
    quantity: str
    partly: bool


def _step_ingredients(ingredients: list[RecipeIngredient], steps: list[RecipeStep]) -> list[list[StepChip]]:
    """Per step, the ingredients it mentions.

    The quantity is the step's own when its text gives one; otherwise the full quantity, marked as partly used
    when the ingredient appears in more than one step.
    """
    matches = match_step_ingredients(
        [i.name for i in ingredients], [s.text for s in steps], [i.quantity for i in ingredients]
    )
    uses = Counter(match["index"] for step in matches for match in step)
    return [
        [
            {
                "index": match["index"],
                "ingredient": ingredients[match["index"]],
                "quantity": match["quantity"] or ingredients[match["index"]].quantity,
                "partly": not match["quantity"] and uses[match["index"]] > 1,
            }
            for match in step
        ]
        for step in matches
    ]


class RecipeDetailView(UserRecipeMixin, View):
    """Show one recipe and the form that copies its ingredients to a list."""

    def get(self, request, pk):
        """Show the recipe with its ingredients, steps, and the planner and list forms."""
        recipe = get_object_or_404(
            self.get_queryset().prefetch_related("ingredients", "steps"), pk=pk
        )
        servings = self._chosen_servings(request, recipe)
        context = self._context(request, recipe, servings=servings)
        if request.headers.get("HX-Target") == "ingredients-section":
            # The servings control swaps only the ingredients and updates the servings sent to a list.
            return HttpResponse(
                render_to_string("mampio/recipes/detail.html#ingredients", context, request)
                + render_to_string("mampio/recipes/detail.html#servings_input", context, request)
            )
        return render(request, "mampio/recipes/detail.html", context)

    @staticmethod
    def _chosen_servings(request: HttpRequest, recipe: Recipe) -> int | None:
        """Return the servings asked for in `?servings=`; missing or invalid values fall back to the recipe's."""
        if recipe.servings is None:
            return None
        try:
            return recipe_servings(recipe, request.GET.get("servings") or None)
        except ServiceError:
            return recipe.servings

    def _context(
        self,
        request: HttpRequest,
        recipe: Recipe,
        add_to_list_form: AddRecipeToListForm | None = None,
        add_to_planner_form: AddRecipeToPlannerForm | None = None,
        servings: int | None = None,
    ) -> dict[str, object]:
        """Return the page context; `step_rows` lets wide screens lay the steps out top to bottom in two columns."""
        servings = servings or recipe.servings
        ingredients = list(recipe.ingredients.all())
        steps = list(recipe.steps.all())
        return {
            **_share_context(request, recipe),
            **_generate_picture_context(request, recipe),
            "servings": servings,
            "step_lines": list(zip(steps, _step_ingredients(ingredients, steps))),
            "step_rows": (len(steps) + 1) // 2,
            "ingredients": scaled_ingredients(recipe, servings),
            "add_to_planner_form": (
                add_to_planner_form if add_to_planner_form is not None
                else AddRecipeToPlannerForm(auto_id="planner_%s")
            ),
            "add_to_list_form": (
                add_to_list_form if add_to_list_form is not None
                else AddRecipeToListForm(user=request.user, initial={"servings": servings})
            ),
        }


# The share picture of recipes without their own: 1200x630, the size Open Graph previews show uncropped.
SHARE_IMAGE = "mampio/share-image.png"


def _share_image_url(request: HttpRequest, recipe: Recipe) -> str:
    """Return the absolute URL of the recipe's public picture, or of the Mampio share picture when it has none."""
    return request.build_absolute_uri(public_picture_url(recipe) or static(SHARE_IMAGE))


class ShareLink(TypedDict):
    """One button in the share dialog that opens a social network's share page."""

    network: str
    label: str
    icon: str
    url: str


def _share_links(request: HttpRequest, recipe: Recipe, share_url: str) -> list[ShareLink]:
    """Return the share pages of the social networks, prefilled with the public link, the title and the picture."""
    title = recipe.title
    return [
        {"network": "facebook", "label": _("Share on Facebook"), "icon": "facebook",
         "url": "https://www.facebook.com/sharer/sharer.php?" + urlencode({"u": share_url})},
        {"network": "linkedin", "label": _("Share on LinkedIn"), "icon": "linkedin",
         "url": "https://www.linkedin.com/sharing/share-offsite/?" + urlencode({"url": share_url})},
        {"network": "x", "label": _("Share on X"), "icon": "twitter-x",
         "url": "https://x.com/intent/post?" + urlencode({"url": share_url, "text": title})},
        {"network": "whatsapp", "label": _("Share on WhatsApp"), "icon": "whatsapp",
         "url": "https://wa.me/?" + urlencode({"text": f"{title} {share_url}"})},
        {"network": "telegram", "label": _("Share on Telegram"), "icon": "telegram",
         "url": "https://t.me/share/url?" + urlencode({"url": share_url, "text": title})},
        {"network": "pinterest", "label": _("Share on Pinterest"), "icon": "pinterest",
         "url": "https://pinterest.com/pin/create/button/?" + urlencode({
             "url": share_url, "media": _share_image_url(request, recipe), "description": title,
         })},
    ]


def _share_context(request: HttpRequest, recipe: Recipe) -> dict[str, object]:
    """Return the context of the share panel: the recipe, whether it has a picture to share and, while shared, its
    absolute public link and the share pages of the social networks.
    """
    context: dict[str, object] = {"recipe": recipe, "can_share_picture": can_share_picture(recipe)}
    if not recipe.share_token:
        return {**context, "share_url": "", "share_links": []}
    share_url = request.build_absolute_uri(reverse("recipe-public", args=[recipe.share_token]))
    return {**context, "share_url": share_url, "share_links": _share_links(request, recipe, share_url)}


def _generate_picture_context(request: HttpRequest, recipe: Recipe) -> dict[str, object]:
    """Return whether to offer generating a picture (a key is set up and the recipe has no picture of the user's
    own) and how many the user has left today.
    """
    if not settings.GEMINI_API_KEY or (recipe.image and not recipe.image_ai_generated):
        return {"can_generate_picture": False}
    return {"can_generate_picture": True, "pictures_left": generated_pictures_left(signed_in_user(request))}


class RecipeGeneratePictureView(UserRecipeMixin, View):
    """Generate an AI picture for an owned recipe.

    An HTMX request gets the re-rendered picture, with the reason when it failed, and the share panel, which
    offers to share the new picture; a plain form post goes back to the recipe page.
    """

    def post(self, request: HttpRequest, pk: int) -> HttpResponse:
        """Generate and store the picture; other recipes than the user's answer 404."""
        recipe = get_object_or_404(self.get_queryset(), pk=pk)
        error_message = ""
        try:
            recipe = generate_recipe_image(signed_in_user(request), recipe.pk)
        except ServiceError as error:
            error_message = str(error)
        if request.headers.get("HX-Request") == "true":
            context = {
                **_share_context(request, recipe), **_generate_picture_context(request, recipe),
                "picture_error": error_message, "share_panel_oob": True,
            }
            return HttpResponse(
                render_to_string("mampio/recipes/detail.html#picture", context, request)
                + render_to_string("mampio/recipes/detail.html#share_panel", context, request)
            )
        if error_message:
            messages.error(request, error_message)
        return redirect("mampio:recipe-detail", pk=recipe.pk)


class RecipeShareView(UserRecipeMixin, View):
    """Start (`action=share`) or stop (`action=unshare`) sharing an owned recipe through a public link, or change
    whether the public page shows its picture (`action=picture`).

    `share_picture` is the checkbox for the picture; it counts only when the recipe has a picture to share.
    An HTMX request gets the re-rendered share panel; a plain form post goes back to the recipe page.
    """

    def post(self, request: HttpRequest, pk: int) -> HttpResponse:
        """Change the sharing of the recipe; other recipes than the user's answer 404, other actions 400."""
        recipe = get_object_or_404(self.get_queryset(), pk=pk)
        action = request.POST.get("action")
        share_picture = "share_picture" in request.POST
        if action == "share":
            recipe = share_recipe(
                signed_in_user(request), recipe_id=recipe.pk,
                share_picture=share_picture if can_share_picture(recipe) else None,
            )
        elif action == "picture":
            recipe = set_share_picture(signed_in_user(request), recipe_id=recipe.pk, share_picture=share_picture)
        elif action == "unshare":
            recipe = unshare_recipe(signed_in_user(request), recipe_id=recipe.pk)
        else:
            return HttpResponseBadRequest(_("Invalid request."))
        if request.headers.get("HX-Request") == "true":
            return render(request, "mampio/recipes/detail.html#share_panel", _share_context(request, recipe))
        return redirect("mampio:recipe-detail", pk=recipe.pk)


# The contact address of the website's legal notice, where its terms of use ask to report content.
REPORT_EMAIL = "kai.diefenbach@mampio.com"


def _report_url(page_url: str) -> str:
    """Return a mailto link that reports the shared recipe at `page_url` to the operator."""
    # Not urlencode's default quoting: mail programs would show its plus signs instead of spaces.
    return f"mailto:{REPORT_EMAIL}?" + urlencode({"subject": _("Report recipe"), "body": page_url}, quote_via=quote)


class RecipePublicView(View):
    """The public read-only page of a shared recipe, found only by its share token; no login needed.

    Shows nothing about the owner. Unknown or revoked tokens answer 404.
    """

    def get(self, request: HttpRequest, token: str) -> HttpResponse:
        """Show the shared recipe with its Open Graph tags; a client over the rate limit gets a short 429 page."""
        try:
            count_shared_page(request)
        except TooManyRequestsError as error:
            return HttpResponse(
                str(error), status=429, content_type="text/plain; charset=utf-8",
                headers={"Retry-After": str(error.retry_after)},
            )
        try:
            recipe = Recipe.objects.prefetch_related("ingredients", "steps").get(share_token=token)
        except Recipe.DoesNotExist:
            raise Http404
        ingredients = list(recipe.ingredients.all())
        steps = list(recipe.steps.all())
        image = _share_image_url(request, recipe)
        return render(request, "mampio/recipes/public.html", {
            "recipe": recipe,
            "picture_url": public_picture_url(recipe),
            "servings": recipe.servings,
            "ingredients": scaled_ingredients(recipe, recipe.servings),
            "step_lines": list(zip(steps, _step_ingredients(ingredients, steps))),
            "step_rows": (len(steps) + 1) // 2,
            "share_image": image,
            "page_url": request.build_absolute_uri(),
            "report_url": _report_url(request.build_absolute_uri(request.path)),
        })


class RecipeCookView(UserRecipeMixin, View):
    """Cooking mode: the steps of an owned recipe as a carousel of cards, with the ingredients at hand."""

    def get(self, request: HttpRequest, pk: int) -> HttpResponse:
        """Show all steps, starting at `?step=n` (1-based, clamped to the recipe's steps).

        Other recipes than the user's answer 404.
        """
        recipe = get_object_or_404(
            self.get_queryset().prefetch_related("ingredients", "steps"), pk=pk
        )
        steps = list(recipe.steps.all())
        ingredients = list(recipe.ingredients.all())
        number = self._step_number(request, len(steps))
        context = {
            "recipe": recipe,
            "ingredients": ingredients,
            "steps": steps,
            "step_cards": list(zip(steps, _step_ingredients(ingredients, steps))),
            "step_number": number,
            "step_count": len(steps),
            "previous_step": number - 1 if number > 1 else None,
            "next_step": number + 1 if number < len(steps) else None,
        }
        return render(request, "mampio/recipes/cook.html", context)

    @staticmethod
    def _step_number(request: HttpRequest, step_count: int) -> int:
        """Return `?step=` clamped to 1..step_count; missing or invalid values mean the first step."""
        try:
            number = int(request.GET.get("step", "1"))
        except ValueError:
            number = 1
        return max(1, min(number, max(step_count, 1)))


class RecipeAddToPlannerView(UserRecipeMixin, View):
    """Plan an owned recipe for the chosen date and meal and show that week."""

    def post(self, request, pk):
        """Plan the recipe for the chosen day and meal and go to that week of the planner; invalid input
        answers 422.
        """
        recipe = get_object_or_404(
            self.get_queryset().prefetch_related("ingredients", "steps"), pk=pk
        )
        form = AddRecipeToPlannerForm(request.POST, auto_id="planner_%s")
        if not form.is_valid():
            return render(
                request,
                "mampio/recipes/detail.html",
                RecipeDetailView()._context(request, recipe, add_to_planner_form=form),
                status=422,
            )
        day = form.cleaned_data["date"]
        set_meal_plan_recipe(request.user, day, recipe, form.cleaned_data["meal"])
        return redirect(f"{reverse('mampio:planner')}?week={week_start_for(day).isoformat()}")


class RecipeAddToListView(LoginRequiredMixin, View):
    """Copy a recipe's ingredients onto an existing list or a new one."""

    def post(self, request, pk):
        """Add the recipe's ingredients to an existing or a new list and go to that list.

        A recipe without ingredients, invalid input, or an overflowing quantity answers 422.
        """
        recipe = get_object_or_404(
            Recipe.objects.filter(user=request.user).prefetch_related("ingredients"),
            pk=pk,
        )
        form = AddRecipeToListForm(request.POST, user=request.user)
        if form.is_valid() and not recipe.ingredients.exists():
            form.add_error(None, _("This recipe has no ingredients."))
        if not form.is_valid():
            return render(
                request,
                "mampio/recipes/detail.html",
                RecipeDetailView()._context(request, recipe, add_to_list_form=form),
                status=422,
            )
        title = form.cleaned_data["title"]
        try:
            shopping_list = copy_recipe_to_list(
                recipe,
                title=title,
                shopping_list=form.cleaned_data["shopping_list"],
                servings=form.cleaned_data["servings"],
            )
        except ServiceError as error:
            form.add_error(None, str(error))
            return render(
                request, "mampio/recipes/detail.html",
                RecipeDetailView()._context(request, recipe, add_to_list_form=form), status=422,
            )
        count = recipe.ingredients.count()
        messages.success(
            request,
            ngettext(
                'Added %(count)d ingredient to "%(title)s".',
                'Added %(count)d ingredients to "%(title)s".',
                count,
            )
            % {"count": count, "title": shopping_list.title},
        )
        return redirect("mampio:detail", pk=shopping_list.pk)
