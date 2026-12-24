"""No stored recipe picture keeps metadata such as the place a photo was taken, whichever way it came in."""

import base64
import io

import pytest
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from PIL import Image, ImageCms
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


@pytest.mark.parametrize(("data", "message"), [
    (b"x" * (5 * 1024 * 1024 + 1), "The image is too large."),
    (None, "The file is not a supported image (JPEG, PNG, WebP or GIF)."),
], ids=["too-large", "bmp"])
def test_the_form_refuses_what_the_api_refuses_and_saves_nothing(user, client, data, message):
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8)).save(buffer, "BMP")
    # Bytes after the picture make the file too large but still a picture.
    file = buffer.getvalue() if data is None else photo() + data
    client.force_login(user)

    response = client.post(reverse("mampio:recipe-create"), {"title": "Soup", "image": upload(file)})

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
