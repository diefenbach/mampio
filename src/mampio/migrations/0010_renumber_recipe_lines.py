"""Number every recipe's ingredients and steps from 1 without gaps or duplicates.

Position 0 used to count as missing when a recipe was written, so two lines could share position 1.
"""

from django.db import migrations
from django.utils import timezone


def renumber_recipe_lines(apps, schema_editor):
    """Store positions 1..n in the order shown today (position, id); safe to run again.

    A recipe with changed lines gets a new updated_at, so that synced apps fetch it again; others stay untouched.
    """
    Recipe = apps.get_model("shopping", "Recipe")
    line_models = [apps.get_model("shopping", name) for name in ("RecipeIngredient", "RecipeStep")]
    for recipe_id in list(Recipe.objects.order_by("pk").values_list("pk", flat=True)):
        # Lock the recipe like the services do, as the site may still be in use while this runs.
        if not Recipe.objects.select_for_update().filter(pk=recipe_id).exists():
            continue
        renumbered = False
        for model in line_models:
            changed = []
            for position, line in enumerate(model.objects.filter(recipe_id=recipe_id).order_by("position", "pk"), start=1):
                if line.position != position:
                    line.position = position
                    changed.append(line)
            model.objects.bulk_update(changed, ["position"])
            renumbered = renumbered or bool(changed)
        if renumbered:
            Recipe.objects.filter(pk=recipe_id).update(updated_at=timezone.now())


class Migration(migrations.Migration):
    """Data only; nothing to undo when reversed."""

    dependencies = [("shopping", "0009_generated_pictures")]

    operations = [migrations.RunPython(renumber_recipe_lines, migrations.RunPython.noop)]
