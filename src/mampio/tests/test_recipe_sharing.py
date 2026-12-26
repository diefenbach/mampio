"""Sharing a recipe through a public link: ownership, state changes, the public page and its share tags."""

import re
from html.parser import HTMLParser
from urllib.parse import parse_qs, unquote, urlsplit

import pytest
from django.contrib.staticfiles import finders
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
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


@pytest.fixture
def pictured(user, recipe):
    """A recipe with an uploaded picture."""
    recipe.image = SimpleUploadedFile("mac.png", b"not checked here", content_type="image/png")
    recipe.save(update_fields=["image"])
    return recipe


def picture_box(html: str) -> str:
    """Return the tag of the checkbox "Share with the picture", or "" when it is not offered."""
    found = re.search(r'<input[^>]*name="share_picture"[^>]*>', html)
    return found.group() if found else ""


@pytest.mark.django_db
def test_the_picture_is_left_out_when_the_box_is_unchecked_on_creating_the_link(client, user, pictured):
    client.force_login(user)
    detail_url = reverse("mampio:recipe-detail", args=[pictured.pk])
    assert " checked" in picture_box(client.get(detail_url).content.decode())

    client.post(share_url(pictured), {"action": "share"})  # browsers send nothing for an unchecked box

    pictured.refresh_from_db()
    public = client.get(public_url(pictured))
    html = public.content.decode()
    assert pictured.image.name not in html
    assert "mampio/recipe-placeholder.svg" in html
    meta = parse(public).meta
    assert meta["og:image"] == meta["twitter:image"] == "http://testserver/static/mampio/share-image.png"
    assert meta["og:image:width"] == "1200"
    # The owner still sees the picture, but no share link (Pinterest) carries it.
    owner = client.get(detail_url).content.decode()
    assert owner.count(pictured.image.name) == 1
    assert picture_box(owner) and " checked" not in picture_box(owner)


@pytest.mark.django_db
def test_changing_the_picture_choice_keeps_the_link(client, user, pictured):
    client.force_login(user)
    client.post(share_url(pictured), {"action": "share", "share_picture": "on"})
    pictured.refresh_from_db()
    token = pictured.share_token
    assert pictured.image.name in client.get(public_url(pictured)).content.decode()

    for choice, shown in [({}, False), ({"share_picture": "on"}, True)]:
        response = client.post(
            share_url(pictured), {"action": "picture", **choice}, headers={"HX-Request": "true"}
        )

        panel = response.content.decode()
        assert f"http://testserver/r/{token}/" in panel
        assert (" checked" in picture_box(panel)) is shown
        assert (pictured.image.name in client.get(f"/r/{token}/").content.decode()) is shown


@pytest.mark.django_db
def test_changing_the_picture_choice_does_not_share_the_recipe(client, user, pictured):
    """For example from a tab that still shows the link after sharing was stopped in another one."""
    client.force_login(user)

    client.post(share_url(pictured), {"action": "picture", "share_picture": "on"})

    pictured.refresh_from_db()
    assert pictured.share_token is None


@pytest.mark.django_db
def test_another_user_cannot_change_the_picture_choice(client, user, other_user, pictured):
    share_recipe(user, recipe_id=pictured.pk)
    pictured.refresh_from_db()
    client.force_login(other_user)

    assert client.post(share_url(pictured), {"action": "picture"}).status_code == 404
    assert pictured.image.name in client.get(public_url(pictured)).content.decode()


@pytest.mark.django_db
def test_a_recipe_shared_without_a_picture_shows_one_added_later(client, user, recipe):
    client.force_login(user)
    assert not picture_box(client.get(reverse("mampio:recipe-detail", args=[recipe.pk])).content.decode())
    client.post(share_url(recipe), {"action": "share"})  # no picture yet, so no choice was offered
    recipe.refresh_from_db()

    recipe.image = SimpleUploadedFile("mac.png", b"not checked here", content_type="image/png")
    recipe.save(update_fields=["image"])

    assert recipe.image.name in client.get(public_url(recipe)).content.decode()


@pytest.mark.django_db(transaction=True)
def test_a_downloaded_picture_offers_no_choice(client, user, image_server):
    """It is never published, so a box "Share with the picture" would promise something untrue."""
    recipe = create_recipe(user, title="Soup", image_url="https://example.com/soup.jpg")
    client.force_login(user)

    assert not picture_box(client.get(reverse("mampio:recipe-detail", args=[recipe.pk])).content.decode())


def picture_notice(html: str) -> str:
    """Return the HTML of the warning that the picture checkbox names as its description, on one line."""
    described_by = re.search(r'aria-describedby="([^"]+)"', picture_box(html))
    assert described_by, "the checkbox has no description"
    notice = re.search(rf'<div id="{described_by.group(1)}" class="alert alert-warning[^>]*>.*?</div>', html, re.DOTALL)
    assert notice, "the description is not a warning in the page"
    return " ".join(notice.group().split())


UPLOADED_NOTICE = {
    "en": "Share the picture only if you are allowed to publish it, for example because you took it yourself. "
    "Other people's photos are usually protected by copyright.",
    "de": "Teile das Bild nur, wenn du es veröffentlichen darfst, zum Beispiel weil du es selbst fotografiert hast. "
    "Fremde Fotos sind meist urheberrechtlich geschützt.",
}
GENERATED_NOTICE = {
    "en": "This picture was generated with AI (Google Gemini). Anyone with the link can see it. It may infringe the "
    "rights of others, and then you must not publish it. Check it before you share it.",
    "de": "Dieses Bild wurde mit KI (Google Gemini) erzeugt. Mit dem Link kann es jeder sehen. Es kann Rechte anderer "
    "verletzen, dann darfst du es nicht veröffentlichen. Prüfe es, bevor du es teilst.",
}
PICTURE_POLICY = {
    "en": '<a href="https://mampio.com/privacy.html#recipe-pictures" target="_blank" rel="noopener">More about generated pictures</a>',
    "de": '<a href="https://mampio.com/de/datenschutz.html#rezeptbilder" target="_blank" rel="noopener">Mehr über erzeugte Bilder</a>',
}


def notices_before_and_while_sharing(client: Client, recipe: Recipe, language: str) -> list[str]:
    """Return the picture notice of the dialog before the link is created and while the recipe is shared."""
    detail_url = reverse("mampio:recipe-detail", args=[recipe.pk])
    with browser_language(client, language):
        before = client.get(detail_url).content.decode()
        client.post(share_url(recipe), {"action": "share", "share_picture": "on"})
        shared = client.get(detail_url).content.decode()
    assert "data-share-url" not in before and "data-share-url" in shared
    return [picture_notice(before), picture_notice(shared)]


@pytest.mark.django_db
@pytest.mark.parametrize("language", ["en", "de"])
def test_the_dialog_warns_that_an_uploaded_picture_may_be_protected(client, user, pictured, language):
    client.force_login(user)

    for notice in notices_before_and_while_sharing(client, pictured, language):
        assert UPLOADED_NOTICE[language] in notice
        assert "Google Gemini" not in notice


@pytest.mark.django_db
@pytest.mark.parametrize("language", ["en", "de"])
def test_the_dialog_warns_that_a_generated_picture_may_infringe_rights(client, user, gemini, language):
    recipe = generate_recipe_image(user, create_recipe(user, title="Soup").pk)
    client.force_login(user)

    for notice in notices_before_and_while_sharing(client, recipe, language):
        assert GENERATED_NOTICE[language] in notice
        assert PICTURE_POLICY[language] in notice
        assert UPLOADED_NOTICE[language] not in notice


@pytest.mark.django_db
def test_generating_a_picture_updates_the_open_page_s_share_dialog(client, user, recipe, gemini):
    client.force_login(user)

    response = client.post(
        reverse("mampio:recipe-generate-picture", args=[recipe.pk]), headers={"HX-Request": "true"}
    )

    html = response.content.decode()
    assert re.search(r'<div id="share-panel"[^>]*hx-swap-oob="true"', html)
    assert GENERATED_NOTICE["en"] in picture_notice(html)


@pytest.mark.django_db
def test_the_public_page_has_no_ai_mark_without_the_picture(client, user, gemini):
    recipe = generate_recipe_image(user, create_recipe(user, title="Soup").pk)
    client.force_login(user)
    client.post(share_url(recipe), {"action": "share"})
    recipe.refresh_from_db()

    html = client.get(public_url(recipe)).content.decode()

    assert "AI-generated" not in html
    assert recipe.image.name not in html


@pytest.mark.django_db
@pytest.mark.parametrize(("language", "label"), [("en", "Report recipe"), ("de", "Rezept melden")])
def test_the_public_page_offers_to_report_the_recipe_by_mail(client, user, recipe, language, label):
    share_recipe(user, recipe_id=recipe.pk)
    recipe.refresh_from_db()

    with browser_language(client, language):
        response = client.get(public_url(recipe))

    assert label in response.content.decode()
    mails = [link["href"] for link in parse(response).links if link.get("href", "").startswith("mailto:")]
    assert len(mails) == 1
    address, query = mails[0].removeprefix("mailto:").split("?", 1)
    assert address == "kai.diefenbach@mampio.com"  # the address of the website's legal notice
    fields = dict(field.split("=", 1) for field in query.split("&"))
    assert unquote(fields["subject"]) == label
    assert f"http://testserver{public_url(recipe)}" in unquote(fields["body"])
    assert "+" not in query  # mail programs show a plus as a plus, not as a space


@pytest.mark.django_db(transaction=True)
def test_the_migration_keeps_the_picture_of_shared_recipes(user):
    """Rows written before the migration, and by the old code while it is being deployed, share their picture."""
    before, after = [("shopping", "0010_renumber_recipe_lines")], [("shopping", "0011_recipe_share_picture")]
    executor = MigrationExecutor(connection)
    executor.migrate(before)
    try:
        old_recipe = executor.loader.project_state(before).apps.get_model("shopping", "Recipe")
        first = old_recipe.objects.create(user_id=user.pk, title="Soup", share_token="a" * 22)
        executor = MigrationExecutor(connection)
        executor.migrate(after)
        second = old_recipe.objects.create(user_id=user.pk, title="Stew", share_token="b" * 22)
        assert set(Recipe.objects.filter(pk__in=[first.pk, second.pk]).values_list("share_picture", flat=True)) == {True}
    finally:
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())
