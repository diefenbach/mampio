"""No stored recipe picture keeps metadata such as the place a photo was taken, whichever way it came in; and the
operator's read-only check finds the pictures stored before that, and files no recipe refers to."""

import base64
import io
from pathlib import Path

import pytest
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.urls import reverse
from PIL import Image, ImageCms
from PIL.PngImagePlugin import PngInfo
from rest_framework.authtoken.models import Token

from mampio import mcp_server as server
from mampio.models import Recipe
from mampio.services import create_recipe, generate_recipe_image, share_recipe
from mampio.tests.gemini import image_answer
from mampio.tests.test_mcp import authorization_context
from mampio.tests.test_recipe_editor import editor_data

pytestmark = pytest.mark.django_db(transaction=True)

GPS_IFD = 0x8825
ORIENTATION = 0x0112
XMP = b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:Description exif:GPSLatitude="52,31.2N"/></x:xmpmeta>'


def photo(size: tuple[int, int] = (64, 48)) -> bytes:
    """A phone photo: taken upright (EXIF orientation 6), with GPS coordinates in EXIF and XMP and a colour profile."""
    exif = Image.Exif()
    exif[0x010F] = "Phone maker"
    exif[ORIENTATION] = 6
    exif.get_ifd(GPS_IFD).update({1: "N", 2: (52.0, 31.0, 12.0), 3: "E", 4: (13.0, 24.0, 18.0)})
    buffer = io.BytesIO()
    profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    Image.new("RGB", size, "orange").save(buffer, "JPEG", exif=exif, xmp=XMP, icc_profile=profile)
    data = buffer.getvalue()
    with Image.open(io.BytesIO(data)) as image:
        assert image.getexif().get_ifd(GPS_IFD) and image.info["xmp"], "the test photo carries GPS data"
    return data


def upload(data: bytes, name: str = "IMG_1234.jpg") -> SimpleUploadedFile:
    return SimpleUploadedFile(name, data, "image/jpeg")


def by_new_recipe_form(user, client, fetch_image, gemini) -> None:
    client.force_login(user)
    assert client.post(reverse("mampio:recipe-create"), {"title": "Soup", "image": upload(photo())}).status_code == 302


def by_editor(user, client, fetch_image, gemini) -> None:
    recipe = create_recipe(user, title="Soup")
    client.force_login(user)
    url = reverse("mampio:recipe-update", args=[recipe.pk])
    assert client.post(url, editor_data(recipe, image=upload(photo()))).status_code == 302


def by_image_url(user, client, fetch_image, gemini) -> None:
    fetch_image.side_effect = None
    fetch_image.return_value = photo()
    create_recipe(user, title="Soup", image_url="https://example.com/soup.jpg")


def by_mcp(user, client, fetch_image, gemini) -> None:
    recipe = create_recipe(user, title="Soup")
    context = authorization_context(Token.objects.create(user=user))
    server.set_recipe_image(recipe.pk, base64.b64encode(photo()).decode(), context)


def by_generation(user, client, fetch_image, gemini) -> None:
    gemini.answers.append(image_answer(photo()))
    generate_recipe_image(user, create_recipe(user, title="Soup").pk)


@pytest.mark.parametrize("store", [by_new_recipe_form, by_editor, by_image_url, by_mcp, by_generation])
def test_a_stored_picture_has_no_metadata_and_stands_upright(user, client, fetch_image, gemini, store):
    store(user, client, fetch_image, gemini)

    recipe = Recipe.objects.get(user=user)
    with default_storage.open(recipe.image.name) as file:
        data = file.read()
    assert b"GPSLatitude" not in data and b"Phone maker" not in data
    with Image.open(io.BytesIO(data)) as image:
        assert not dict(image.getexif())
        assert not {"exif", "xmp", "icc_profile"} & set(image.info)
        assert (image.format, image.size) == ("WEBP", (48, 64))


def test_a_shared_recipe_does_not_publish_the_name_of_the_uploaded_file(user, client):
    by_new_recipe_form(user, client, None, None)
    recipe = Recipe.objects.get(user=user)
    share_recipe(user, recipe_id=recipe.pk)
    recipe.refresh_from_db()

    page = client.get(reverse("recipe-public", args=[recipe.share_token])).content.decode()

    assert recipe.image.url in page
    assert "IMG_1234" not in page


MEGABYTE = 1024 * 1024


def padded(data: bytes, size: int) -> bytes:
    """The picture with bytes after its end, up to `size`: a large file that is still a picture."""
    return data + b"\0" * (size - len(data))


def bitmap(size: tuple[int, int], image_format: str) -> bytes:
    """A black and white picture: many pixels in a small file."""
    buffer = io.BytesIO()
    Image.new("1", size).save(buffer, image_format)
    return buffer.getvalue()


@pytest.mark.parametrize("entry", ["new", "editor"])
def test_the_form_accepts_a_large_phone_photo_and_stores_it_scaled_down_without_metadata(user, client, entry):
    buffer = io.BytesIO()
    exif = Image.Exif()
    exif.get_ifd(GPS_IFD).update({1: "N", 2: (52.0, 31.0, 12.0)})
    Image.effect_noise((4032, 3024), 120).convert("RGB").save(buffer, "JPEG", quality=95, exif=exif, xmp=XMP)
    data = buffer.getvalue()
    assert 5 * MEGABYTE < len(data) < 20 * MEGABYTE
    client.force_login(user)

    if entry == "new":
        response = client.post(reverse("mampio:recipe-create"), {"title": "Soup", "image": upload(data)})
    else:
        recipe = create_recipe(user, title="Soup")
        response = client.post(
            reverse("mampio:recipe-update", args=[recipe.pk]), editor_data(recipe, image=upload(data))
        )

    assert response.status_code == 302, response.context["form"].errors
    with default_storage.open(Recipe.objects.get(user=user).image.name) as file, Image.open(file) as image:
        assert (image.format, image.size) == ("WEBP", (1600, 1200))
        assert not dict(image.getexif()) and "xmp" not in image.info


@pytest.mark.parametrize("image_format", ["JPEG", "PNG"])
def test_the_form_accepts_a_48_megapixel_photo_and_stores_it_scaled_down(user, client, image_format):
    size = (8064, 6048)
    data = photo(size) if image_format == "JPEG" else bitmap(size, "PNG")
    client.force_login(user)

    response = client.post(reverse("mampio:recipe-create"), {"title": "Soup", "image": upload(data)})

    assert response.status_code == 302, response.context["form"].errors
    with default_storage.open(Recipe.objects.get(user=user).image.name) as file, Image.open(file) as image:
        # The phone photo is turned upright.
        assert (image.format, image.size) == ("WEBP", (1200, 1600) if image_format == "JPEG" else (1600, 1200))


@pytest.mark.parametrize(("data", "message"), [
    (padded(photo(), 20 * MEGABYTE + 1), "The image is too large."),
    (bitmap((8200, 6200), "PNG"), "The image is too large."),
    (bitmap((8, 8), "BMP"), "The file is not a supported image (JPEG, PNG, WebP or GIF)."),
], ids=["over-20-mb", "over-50-megapixels", "bmp"])
def test_the_form_refuses_too_large_and_other_files_and_saves_nothing(user, client, data, message):
    client.force_login(user)

    response = client.post(reverse("mampio:recipe-create"), {"title": "Soup", "image": upload(data)})

    assert response.context["form"].errors["image"] == [message]
    assert not Recipe.objects.filter(user=user).exists()


def test_the_admin_cannot_store_a_picture_as_it_is(user, client, admin_client):
    by_editor(user, client, None, None)
    recipe = Recipe.objects.get(user=user)
    lines = {f"{prefix}-{name}_FORMS": "0" for prefix in ("ingredients", "steps") for name in ("TOTAL", "INITIAL")}

    response = admin_client.post(reverse("admin:shopping_recipe_change", args=[recipe.pk]), {
        "user": user.pk, "title": "Stew", "position": recipe.position, "servings": recipe.servings or "",
        "image": upload(photo(), "home.jpg"), **lines,
    })

    assert response.status_code == 302, response.context["adminform"].form.errors
    stored = recipe.image.name
    recipe.refresh_from_db()
    assert (recipe.title, recipe.image.name) == ("Stew", stored)


# The operator's check of the pictures already stored


def stored_recipe(user, name: str, data: bytes) -> Recipe:
    """A recipe with `data` stored as it is, as the editor did before it re-encoded uploads."""
    recipe = Recipe.objects.create(user=user, title="Private title")
    recipe.image.save(name, ContentFile(data))
    return recipe


def png(xmp: bytes | None = None) -> bytes:
    """A PNG, optionally with XMP metadata."""
    info = PngInfo()
    if xmp:
        info.add_itxt("XML:com.adobe.xmp", xmp.decode())
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8)).save(buffer, "PNG", pnginfo=info)
    return buffer.getvalue()


def test_the_check_reports_gps_pictures_unreadable_ones_and_orphans_without_names_and_changes_nothing(
    user, other_user, media_folder
):
    with_exif = stored_recipe(user, "home.jpg", photo())
    with_xmp = stored_recipe(other_user, "garden.png", png(XMP))
    stored_recipe(user, "clean.png", png())
    broken = stored_recipe(user, "broken.png", b"no picture")
    missing = stored_recipe(user, "missing.png", png())
    default_storage.delete(missing.image.name)
    Recipe.objects.create(user=user, title="No picture")
    default_storage.save("recipes/old-home.jpg", ContentFile(photo()))
    default_storage.save("recipes/downloaded/old.png", ContentFile(png()))
    before = contents(media_folder)
    out = io.StringIO()

    call_command("check_recipe_pictures", stdout=out)

    size = default_storage.size("recipes/old-home.jpg") + default_storage.size("recipes/downloaded/old.png")
    assert out.getvalue().splitlines() == [
        "Checked 5 recipe picture(s).",
        "With GPS data: 2",
        f"  Recipe IDs: {with_exif.pk}, {with_xmp.pk}",
        "Missing or unreadable: 2",
        f"  Recipe IDs: {broken.pk}, {missing.pk}",
        f"Files no recipe refers to: 2 ({size} bytes), 1 of them with GPS data",
    ]
    assert contents(media_folder) == before


def contents(folder: Path) -> dict[Path, bytes]:
    """Every file below the folder with its content."""
    return {path: path.read_bytes() for path in folder.rglob("*") if path.is_file()}


def test_the_check_runs_on_an_empty_media_folder(db, media_folder):
    media_folder.rmdir()  # production creates it with the first picture
    out = io.StringIO()

    call_command("check_recipe_pictures", stdout=out)

    assert "Files no recipe refers to: 0 (0 bytes), 0 of them with GPS data" in out.getvalue()
