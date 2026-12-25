"""Download and store the images of recipes that have an image URL but no stored image."""

from argparse import ArgumentParser
from typing import Any

from django.core.management.base import BaseCommand

from mampio.models import Recipe
from mampio.services import download_recipe_image


class Command(BaseCommand):
    """Fetch each missing recipe image once; prints only counts and recipe IDs."""

    help = "Download the images of recipes that have an image URL but no stored image."

    def add_arguments(self, parser: ArgumentParser) -> None:
        """Add --dry-run and --user."""
        parser.add_argument("--dry-run", action="store_true", help="Only count the recipes.")
        parser.add_argument("--user", type=int, help="Only recipes of the user with this ID.")

    def handle(self, *args: Any, **options: Any) -> None:
        """Download the images, or with --dry-run only report how many recipes would be tried."""
        recipes = Recipe.objects.filter(image="").exclude(image_url="").order_by("pk")
        if options["user"] is not None:
            recipes = recipes.filter(user_id=options["user"])
        if options["dry_run"]:
            self.stdout.write(f"{recipes.count()} recipe(s) would be downloaded.")
            return
        downloaded, failed = 0, []
        for recipe in recipes.iterator():
            if download_recipe_image(recipe, for_user=False):
                failed.append(recipe.pk)
            else:
                downloaded += 1
        self.stdout.write(f"Downloaded {downloaded} image(s); {len(failed)} failed.")
        if failed:
            self.stdout.write("Failed recipe IDs: " + ", ".join(map(str, failed)))
