"""Generate recipe photos with Gemini and store them like uploads, or write them to a folder."""

from argparse import ArgumentParser
from pathlib import Path
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from accounts.models import User
from mampio.errors import ObjectNotFoundError, ServiceError
from mampio.image_download import ImageDownloadError, reencode_image
from mampio.image_generation import ImageGenerationError, generate_image, recipe_image_prompt
from mampio.models import Recipe
from mampio.services import get_owned_recipe, set_owned_recipe_image


class Command(BaseCommand):
    """Generate one image per recipe of one user; prints only recipe IDs, paths and counts.

    A recipe ID replaces that recipe's image, as an upload would; --missing only picks the user's
    recipes without an image. A failing recipe is reported and the others still run; the command
    exits with an error when any recipe failed.
    """

    help = "Generate recipe images with Gemini and store them (or write them to --output)."

    def add_arguments(self, parser: ArgumentParser) -> None:
        """Add the recipe selection, --user, --prompt and --output."""
        which = parser.add_mutually_exclusive_group(required=True)
        which.add_argument("recipe_id", nargs="?", type=int, help="Generate for this recipe; replaces its image.")
        which.add_argument("--missing", action="store_true", help="Generate for every recipe without an image.")
        parser.add_argument("--user", type=int, required=True, help="ID of the user whose recipes are used.")
        parser.add_argument("--prompt", default="", help="Extra hints appended to the prompt.")
        parser.add_argument("--output", type=Path, help="Write the images to this folder instead of storing them.")

    def handle(self, *args: Any, **options: Any) -> None:
        """Generate the images and store them or write them to the output folder."""
        if not settings.GEMINI_API_KEY:
            raise CommandError("GEMINI_API_KEY is not set.")
        user = User.objects.filter(pk=options["user"]).first()
        if user is None:
            raise CommandError(f"User {options['user']} not found.")
        recipes = self._recipes(user, options["recipe_id"])
        output: Path | None = options["output"]
        if output is not None:
            output.mkdir(parents=True, exist_ok=True)
        done, failed = 0, []
        for recipe in recipes:
            try:
                data = generate_image(recipe_image_prompt(recipe, options["prompt"]))
                if output is None:
                    set_owned_recipe_image(user, recipe_id=recipe.pk, data=data, ai_generated=True)
                    self.stdout.write(f"Recipe {recipe.pk}: image stored.")
                else:
                    path = output / f"recipe-{recipe.pk}.webp"
                    path.write_bytes(reencode_image(data))
                    self.stdout.write(f"Recipe {recipe.pk}: written to {path}")
                done += 1
            except (ImageGenerationError, ImageDownloadError, ServiceError) as error:
                self.stderr.write(f"Recipe {recipe.pk}: {error}")
                failed.append(recipe.pk)
        self.stdout.write(f"Generated {done} image(s); {len(failed)} failed.")
        if failed:
            raise CommandError("Failed recipe IDs: " + ", ".join(map(str, failed)))

    def _recipes(self, user: User, recipe_id: int | None) -> list[Recipe]:
        """Return the explicitly given recipe of the user, or the user's recipes without an image."""
        if recipe_id is not None:
            try:
                return [get_owned_recipe(user, recipe_id=recipe_id)]
            except ObjectNotFoundError:
                raise CommandError(f"Recipe {recipe_id} not found for user {user.pk}.") from None
        return list(user.recipes.filter(image="").prefetch_related("ingredients").order_by("pk"))
