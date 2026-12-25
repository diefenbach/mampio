"""Sharing a recipe through a public link: ownership, state changes, the public page and its share tags."""

import re
from html.parser import HTMLParser
from urllib.parse import parse_qs, urlsplit

import pytest
from django.contrib.staticfiles import finders
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse
from PIL import Image

from mampio.models import Recipe, ShoppingList
from mampio.services import create_recipe, generate_recipe_image, share_recipe
from mampio.tests.language import browser_language

TOKEN = re.compile(r"^[A-Za-z0-9_-]{22,}$")


class _Page(HTMLParser):
    """Collect the meta tags, links and scripts of an HTML page."""

    def __init__(self) -> None:
        super().__init__()
        self.meta: dict[str, str] = {}
        self.links: list[dict[str, str]] = []
        self.scripts: list[str] = []
        self.form_actions: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {name: value or "" for name, value in attrs}
        if tag == "meta" and ("property" in values or "name" in values):
            self.meta[values.get("property") or values["name"]] = values.get("content", "")
        elif tag == "a":
            self.links.append(values)
        elif tag == "script":
            self.scripts.append(values.get("src", "inline"))
        elif tag == "form":
            self.form_actions.append(values.get("action", ""))


def parse(response) -> _Page:
    page = _Page()
    page.feed(response.content.decode())
    return page


def share_url(recipe: Recipe) -> str:
    return reverse("mampio:recipe-share", args=[recipe.pk])


def public_url(recipe: Recipe) -> str:
    assert recipe.share_token
    return reverse("recipe-public", args=[recipe.share_token])


@pytest.fixture
def recipe(user):
    return create_recipe(
        user,
        title="Mac & Cheese #1?",
        description="Creamy and quick",
        ingredients=[{"name": "Macaroni", "quantity": "250 g"}, {"name": "Cheddar", "quantity": "150 g"}],
        steps=[{"text": "Boil the macaroni"}, {"text": "Stir in the cheddar"}],
    )


@pytest.mark.django_db
def test_owner_shares_and_stops_sharing_a_recipe(client, user, recipe):
    client.force_login(user)

    response = client.post(share_url(recipe), {"action": "share"})

    assert response.status_code == 302
    assert response.url == reverse("mampio:recipe-detail", args=[recipe.pk])
    recipe.refresh_from_db()
    token = recipe.share_token
    assert token and TOKEN.match(token)
    assert client.get(public_url(recipe)).status_code == 200
    detail = client.get(reverse("mampio:recipe-detail", args=[recipe.pk])).content.decode()
    assert f'value="http://testserver/r/{token}/"' in detail

    client.post(share_url(recipe), {"action": "share"})
    recipe.refresh_from_db()
    assert recipe.share_token == token

    response = client.post(share_url(recipe), {"action": "unshare"})

    assert response.status_code == 302
    recipe.refresh_from_db()
    assert recipe.share_token is None
    assert client.get(reverse("recipe-public", args=[token])).status_code == 404
    assert f"/r/{token}/" not in client.get(reverse("mampio:recipe-detail", args=[recipe.pk])).content.decode()


@pytest.mark.django_db
def test_sharing_with_htmx_answers_the_share_panel(client, user, recipe):
    client.force_login(user)

    response = client.post(share_url(recipe), {"action": "share"}, headers={"HX-Request": "true"})

    assert response.status_code == 200
    recipe.refresh_from_db()
    html = response.content.decode()
    assert html.lstrip().startswith('<div id="share-panel"')
    assert f"http://testserver/r/{recipe.share_token}/" in html
    assert "Stop sharing" in html

    response = client.post(share_url(recipe), {"action": "unshare"}, headers={"HX-Request": "true"})

    assert "Create link" in response.content.decode()
    assert "/r/" not in response.content.decode()


@pytest.mark.django_db
def test_share_tokens_are_long_random_and_unique(user):
    recipes = [Recipe.objects.create(user=user, title=f"Recipe {number}") for number in range(20)]

    tokens = [share_recipe(user, recipe_id=recipe.pk).share_token for recipe in recipes]

    assert all(token and TOKEN.match(token) for token in tokens)
    assert len(set(tokens)) == len(tokens)
    assert not any(str(recipe.pk) == token for recipe, token in zip(recipes, tokens))


@pytest.mark.django_db
def test_another_user_cannot_share_stop_sharing_or_see_the_share_state(client, user, other_user, recipe):
    shared = share_recipe(user, recipe_id=Recipe.objects.create(user=user, title="Shared soup").pk)
    token = shared.share_token
    client.force_login(other_user)

    assert client.post(share_url(recipe), {"action": "share"}).status_code == 404
    assert client.post(share_url(shared), {"action": "unshare"}).status_code == 404
    assert client.post(share_url(shared), {"action": "share"}, headers={"HX-Request": "true"}).status_code == 404
    assert client.get(reverse("mampio:recipe-detail", args=[shared.pk])).status_code == 404

    recipe.refresh_from_db()
    shared.refresh_from_db()
    assert recipe.share_token is None
    assert shared.share_token == token


@pytest.mark.django_db
def test_anonymous_visitors_cannot_share(client, recipe):
    response = client.post(share_url(recipe), {"action": "share"})

    assert response.status_code == 302
    assert response.url.startswith(reverse("account_login"))
    recipe.refresh_from_db()
    assert recipe.share_token is None


@pytest.mark.django_db
def test_get_does_not_change_the_share_state(client, user, recipe):
    client.force_login(user)

    assert client.get(share_url(recipe), {"action": "share"}).status_code == 405
    recipe.refresh_from_db()
    assert recipe.share_token is None

    share_recipe(user, recipe_id=recipe.pk)
    assert client.get(share_url(recipe), {"action": "unshare"}).status_code == 405
    recipe.refresh_from_db()
    assert recipe.share_token


@pytest.mark.django_db
def test_sharing_needs_the_csrf_token(user, recipe):
    client = Client(enforce_csrf_checks=True)
    client.force_login(user)

    assert client.post(share_url(recipe), {"action": "share"}).status_code == 403
    recipe.refresh_from_db()
    assert recipe.share_token is None


@pytest.mark.django_db
def test_unknown_share_action_is_rejected(client, user, recipe):
    client.force_login(user)

    assert client.post(share_url(recipe), {"action": "publish"}).status_code == 400
    assert client.post(share_url(recipe)).status_code == 400
    recipe.refresh_from_db()
    assert recipe.share_token is None


@pytest.mark.django_db
@pytest.mark.parametrize("token", ["doesnotexist", "x" * 22, "../1", ""])
def test_unknown_tokens_answer_404(client, user, token):
    Recipe.objects.create(user=user, title="Not shared")

    assert client.get(f"/r/{token}/").status_code == 404


@pytest.mark.django_db
def test_public_page_shows_the_recipe_without_login(client, recipe, user):
    share_recipe(user, recipe_id=recipe.pk)
    recipe.refresh_from_db()

    response = client.get(public_url(recipe))

    assert response.status_code == 200
    html = response.content.decode()
    for text in ["Mac &amp; Cheese #1?", "Creamy and quick", "Macaroni", "250 g", "Cheddar", "Boil the macaroni",
                 "Stir in the cheddar", "Cook with Mampio"]:
        assert text in html
    assert reverse("account_signup") in html


@pytest.mark.django_db
@pytest.mark.parametrize("signed_in", ["nobody", "owner", "other"])
def test_public_page_shows_nothing_else_from_any_account(client, user, other_user, recipe, signed_in):
    share_recipe(user, recipe_id=recipe.pk)
    recipe.refresh_from_db()
    Recipe.objects.create(user=user, title="Secret family stew")
    ShoppingList.objects.create(user=user, title="Birthday party shopping")
    Recipe.objects.create(user=other_user, title="Other user's pie")
    if signed_in == "owner":
        client.force_login(user)
    elif signed_in == "other":
        client.force_login(other_user)

    response = client.get(public_url(recipe))

    html = response.content.decode()
    for private in [user.email, other_user.email, "Secret family stew", "Birthday party shopping",
                    "Other user's pie", "Log out"]:
        assert private not in html
    hrefs = {link.get("href", "") for link in parse(response).links}
    for app_page in [reverse("mampio:list"), reverse("mampio:recipes"), reverse("mampio:recipe-detail", args=[recipe.pk]),
                     reverse("mampio:recipe-update", args=[recipe.pk]), share_url(recipe)]:
        assert app_page not in hrefs
    assert reverse("mampio:recipe-update", args=[recipe.pk]) not in html
    assert share_url(recipe) not in html


@pytest.mark.django_db
def test_public_page_is_read_only(client, user, recipe):
    share_recipe(user, recipe_id=recipe.pk)
    recipe.refresh_from_db()

    response = client.get(public_url(recipe))

    html = response.content.decode()
    # The only form is the footer's language switch, which changes no data.
    assert parse(response).form_actions == [reverse("set_language")]
    for attribute in ["hx-post", "hx-get", "hx-delete", "hx-put", "hx-patch", "contenteditable", "data-share-"]:
        assert attribute not in html
    assert client.post(public_url(recipe), {"title": "Changed"}).status_code == 405
    recipe.refresh_from_db()
    assert recipe.title == "Mac & Cheese #1?"


@pytest.mark.django_db
def test_public_page_carries_share_tags_with_absolute_urls(client, user, recipe):
    share_recipe(user, recipe_id=recipe.pk)
    recipe.refresh_from_db()

    meta = parse(client.get(public_url(recipe))).meta

    page = f"http://testserver/r/{recipe.share_token}/"
    assert meta["og:url"] == page
    assert meta["og:title"] == "Mac & Cheese #1?"
    assert meta["og:description"] == "Creamy and quick"
    assert meta["og:type"] == "article"
    assert meta["og:image"] == "http://testserver/static/mampio/share-image.png"
    assert meta["og:image:width"] == "1200"
    assert meta["og:image:height"] == "630"
    assert meta["twitter:card"] == "summary_large_image"
    assert meta["twitter:title"] == "Mac & Cheese #1?"
    assert meta["twitter:image"] == meta["og:image"]
    assert meta["robots"] == "noindex, nofollow"


@pytest.mark.django_db
def test_public_page_shares_the_recipe_picture(client, user, recipe):
    recipe.image = SimpleUploadedFile("mac.png", b"not checked here", content_type="image/png")
    recipe.save(update_fields=["image"])
    share_recipe(user, recipe_id=recipe.pk)
    recipe.refresh_from_db()

    meta = parse(client.get(public_url(recipe))).meta

    assert meta["og:image"] == f"http://testserver{recipe.image.url}"
    assert "og:image:width" not in meta


@pytest.mark.django_db(transaction=True)
def test_a_picture_downloaded_from_an_image_url_is_not_published(client, user, image_server):
    """It is usually someone else's photo: the owner sees it, the public page and the share links do not."""
    recipe = create_recipe(user, title="Soup", image_url="https://example.com/soup.jpg")
    recipe.refresh_from_db()
    assert recipe.image.name.startswith("recipes/downloaded/")
    recipe = share_recipe(user, recipe_id=recipe.pk)
    client.force_login(user)

    public = client.get(public_url(recipe))
    owner = client.get(reverse("mampio:recipe-detail", args=[recipe.pk])).content.decode()

    assert recipe.image.name not in public.content.decode()
    assert "mampio/recipe-placeholder.svg" in public.content.decode()
    assert parse(public).meta["og:image"] == "http://testserver/static/mampio/share-image.png"
    assert f'src="{recipe.image.url}"' in owner
    assert owner.count(recipe.image.name) == 1  # not in the Pinterest link either


@pytest.mark.django_db
def test_a_generated_picture_is_published_and_marked(client, user, gemini):
    recipe = generate_recipe_image(user, create_recipe(user, title="Soup").pk)
    recipe = share_recipe(user, recipe_id=recipe.pk)

    content = client.get(public_url(recipe)).content.decode()

    assert f'src="{recipe.image.url}"' in content
    assert "AI-generated" in content


@pytest.mark.django_db
def test_recipe_without_description_gets_a_generic_share_description(client, user):
    recipe = share_recipe(user, recipe_id=Recipe.objects.create(user=user, title="Plain rice").pk)

    meta = parse(client.get(public_url(recipe))).meta

    assert meta["og:description"] == "A recipe on Mampio"


def test_fallback_share_image_is_1200_by_630():
    path = finders.find("mampio/share-image.png")

    assert path, "mampio/share-image.png is missing"
    with Image.open(path) as image:
        assert image.format == "PNG"
        assert image.size == (1200, 630)


@pytest.mark.django_db
def test_share_buttons_link_to_the_networks_with_encoded_parameters(client, user, recipe):
    share_recipe(user, recipe_id=recipe.pk)
    recipe.refresh_from_db()
    client.force_login(user)

    page = parse(client.get(reverse("mampio:recipe-detail", args=[recipe.pk])))

    link = f"http://testserver/r/{recipe.share_token}/"
    title = "Mac & Cheese #1?"
    image = "http://testserver/static/mampio/share-image.png"
    expected = {
        "www.facebook.com/sharer/sharer.php": {"u": [link]},
        "www.linkedin.com/sharing/share-offsite/": {"url": [link]},
        "x.com/intent/post": {"url": [link], "text": [title]},
        "wa.me/": {"text": [f"{title} {link}"]},
        "t.me/share/url": {"url": [link], "text": [title]},
        "pinterest.com/pin/create/button/": {"url": [link], "media": [image], "description": [title]},
    }
    buttons = [values for values in page.links if "share-network" in values.get("class", "")]
    found = {}
    for button in buttons:
        url = urlsplit(button["href"])
        assert url.scheme == "https"
        assert button["target"] == "_blank"
        assert set(button["rel"].split()) == {"noopener", "noreferrer"}
        assert " " not in button["href"] and "&amp;" not in button["href"]
        found[url.netloc + url.path] = parse_qs(url.query)
    assert found == expected


@pytest.mark.django_db
def test_share_pages_load_no_third_party_scripts(client, user, recipe):
    share_recipe(user, recipe_id=recipe.pk)
    recipe.refresh_from_db()
    client.force_login(user)
    detail = client.get(reverse("mampio:recipe-detail", args=[recipe.pk]))
    client.logout()
    public = client.get(public_url(recipe))

    for response in [detail, public]:
        html = response.content.decode()
        assert "<iframe" not in html
        assert all(src == "inline" or src.startswith("/static/") for src in parse(response).scripts)


@pytest.mark.django_db
def test_sharing_is_translated_into_german(client, user, recipe):
    share_recipe(user, recipe_id=recipe.pk)
    recipe.refresh_from_db()
    client.force_login(user)

    with browser_language(client, "de"):
        detail = client.get(reverse("mampio:recipe-detail", args=[recipe.pk])).content.decode()
        client.logout()
        public = client.get(public_url(recipe)).content.decode()

    assert "Rezept teilen" in detail
    assert "Nicht mehr teilen" in detail
    assert "Link kopieren" in detail
    assert "Koche mit Mampio" in public
    assert "Zutaten" in public
