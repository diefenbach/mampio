"""Find stored recipe pictures with GPS data and stored files no recipe refers to, without changing anything."""

from collections.abc import Iterator
from typing import Any

from django.core.files.storage import default_storage
from django.core.management.base import BaseCommand
from PIL import Image

from mampio.models import Recipe

_GPS_IFD = 0x8825


class Command(BaseCommand):
    """Read every stored picture once; prints only counts, sizes and recipe IDs, never names or coordinates."""

    help = "Report recipe pictures with GPS data and files no recipe refers to. Read-only."

    def handle(self, *args: Any, **options: Any) -> None:
        """Print the report."""
        # List the files before reading the recipes, so a picture saved in between is not reported as an orphan.
        files = set(_stored_files())
        pictures = list(Recipe.objects.exclude(image="").order_by("pk").values_list("pk", "image"))
        with_gps, unreadable = [], []
        for pk, name in pictures:
            try:
                if _has_gps_data(name):
                    with_gps.append(pk)
            except _UNREADABLE:
                unreadable.append(pk)
        self.stdout.write(f"Checked {len(pictures)} recipe picture(s).")
        self._report("With GPS data", with_gps)
        self._report("Missing or unreadable", unreadable)

        orphans = files - {name for _pk, name in pictures}
        size = orphans_with_gps = 0
        for name in orphans:
            size += default_storage.size(name)
            try:
                orphans_with_gps += _has_gps_data(name)
            except _UNREADABLE:
                pass  # not a picture; it still counts as a file no recipe refers to
        self.stdout.write(
            f"Files no recipe refers to: {len(orphans)} ({size} bytes), {orphans_with_gps} of them with GPS data"
        )

    def _report(self, label: str, recipe_ids: list[int]) -> None:
        """Print a count and, unless it is zero, the recipe IDs."""
        self.stdout.write(f"{label}: {len(recipe_ids)}")
        if recipe_ids:
            self.stdout.write("  Recipe IDs: " + ", ".join(map(str, recipe_ids)))


# What Pillow and the storage raise for a missing file, other data and damaged pictures.
_UNREADABLE = (OSError, ValueError, SyntaxError, Image.DecompressionBombError)


def _stored_files(folder: str = "") -> Iterator[str]:
    """Yield the names of all files in media storage, including subfolders."""
    try:
        folders, files = default_storage.listdir(folder)
    except FileNotFoundError:
        return  # no picture was ever stored
    prefix = f"{folder}/" if folder else ""
    for name in files:
        yield f"{prefix}{name}"
    for name in folders:
        yield from _stored_files(f"{prefix}{name}")


def _has_gps_data(name: str) -> bool:
    """Tell whether the picture has GPS data in its EXIF or XMP metadata; raises one of _UNREADABLE."""
    with default_storage.open(name) as file, Image.open(file) as image:
        gps = image.getexif().get_ifd(_GPS_IFD)  # also reads metadata a PNG has after its pixels
        xmp = image.info.get("xmp", b"")
        return bool(gps) or b"GPSLatitude" in (xmp.encode() if isinstance(xmp, str) else xmp)
