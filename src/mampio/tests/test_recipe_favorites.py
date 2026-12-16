"""Recipe favourites and search: combined filters, persistence, ownership, and German labels."""

from urllib.parse import parse_qs, urlsplit

import pytest
from django.test import Client
from django.urls import reverse

from mampio.models import Recipe
from mampio.services import create_recipe
from mampio.tests.language import browser_language


@pytest.mark.django_db
@pytest.mark.parametrize(("query", "favorites", "expected"), [
    (" SOUP ", "", ["Tomato soup"]),
    ("summer", "", ["Tomato soup", "Green salad"]),
    ("SUMMER tomato", "", ["Tomato soup"]),
    ("tomato summer", "1", ["Tomato soup"]),
    ("", "1", ["Tomato soup"]),
    ("salad", "1", []),
    ("secret ingredient", "", ["Green salad"]),
    ("secret step", "", []),
    ("", "", ["Tomato soup", "Green salad"]),
])
def test_recipe_search_and_favorites_are_combined_and_scoped(client, user, other_user, query, favorites, expected):
    soup = create_recipe(user, title="Tomato soup", description="A summer dinner")
    soup.is_favorite = True
    soup.save(update_fields=["is_favorite"])
    create_recipe(user, title="Green salad", description="Summer lunch", ingredients=[{"name": "secret ingredient"}], steps=[{"text": "secret step"}])
    Recipe.objects.create(user=other_user, title="Private summer tomato soup", is_favorite=True)
    client.force_login(user)

    response = client.get(reverse("mampio:recipes"), {"q": query, "favorites": favorites})

    assert response.status_code == 200
    assert sorted(recipe.title for recipe in response.context["recipes"]) == sorted(expected)
    assert response.context["search_query"] == query.strip()
    assert response.context["favorites_only"] == (favorites == "1")
    if not expected:
        assert "No matching recipes" in response.content.decode()
        assert "No recipes yet" not in response.content.decode()
    if query.strip() or favorites == "1":
        assert "data-card-reorder=" not in response.content.decode()


@pytest.mark.django_db
def test_favorite_changes_persist_preserve_filters_and_are_idempotent(client, user):
    recipe = Recipe.objects.create(user=user, title="Soup")
    assert recipe.is_favorite is False
    client.force_login(user)
    url = reverse("mampio:recipe-favorite", args=[recipe.pk])
    data = {"is_favorite": "1", "q": "Soup & lunch", "favorites": "1", "return_to": "overview"}
    for _ in range(2):
        response = client.post(url, data)
        assert response.status_code == 302
    recipe.refresh_from_db()
    assert recipe.is_favorite is True
    assert urlsplit(response.url).path == reverse("mampio:recipes")
    assert parse_qs(urlsplit(response.url).query) == {"q": ["Soup & lunch"], "favorites": ["1"]}
    response = client.post(url, {"is_favorite": "0", "return_to": "detail"})
    recipe.refresh_from_db()
    assert recipe.is_favorite is False
    assert response.url == reverse("mampio:recipe-detail", args=[recipe.pk])
    response = client.post(url, {"is_favorite": "1", "return_to": "https://example.com"})
    assert urlsplit(response.url).path == reverse("mampio:recipes")


@pytest.mark.django_db
def test_favorites_require_authentication_ownership_post_and_csrf(client, user, other_user):
    recipe = Recipe.objects.create(user=user, title="Soup")
    foreign = Recipe.objects.create(user=other_user, title="Private")
    url = reverse("mampio:recipe-favorite", args=[recipe.pk])
    assert client.post(url, {"is_favorite": "1"}).status_code == 302
    client.force_login(user)
    assert client.get(url).status_code == 405
    assert client.post(reverse("mampio:recipe-favorite", args=[foreign.pk]), {"is_favorite": "1"}).status_code == 404
    for value in ("", "true", "wrong"):
        assert client.post(url, {"is_favorite": value}).status_code == 400
    secured = Client(enforce_csrf_checks=True)
    secured.force_login(user)
    assert secured.post(url, {"is_favorite": "1"}).status_code == 403
    recipe.refresh_from_db()
    foreign.refresh_from_db()
    assert not recipe.is_favorite and not foreign.is_favorite


@pytest.mark.django_db
def test_favorites_and_filters_have_german_labels(client, user):
    Recipe.objects.create(user=user, title="Soup")
    client.force_login(user)
    with browser_language(client, "de"):
        response = client.get(reverse("mampio:recipes"))
    content = response.content.decode()
    assert "Nur Favoriten" in content
    assert "Zu Favoriten hinzufügen" in content
    assert "Titel und Zutaten durchsuchen" in content


@pytest.mark.django_db
@pytest.mark.parametrize("return_to", ["detail", "overview"])
def test_htmx_favorite_answers_with_the_flipped_button_only(client, user, return_to):
    recipe = Recipe.objects.create(user=user, title="Soup")
    client.force_login(user)
    url = reverse("mampio:recipe-favorite", args=[recipe.pk])

    response = client.post(url, {"is_favorite": "1", "return_to": return_to, "q": "soup"}, headers={"HX-Request": "true"})

    assert response.status_code == 200
    content = response.content.decode()
    assert content.lstrip().startswith("<form")
    assert "<html" not in content
    assert 'aria-pressed="true"' in content
    assert 'aria-label="Remove from favorites"' in content
    assert 'title="Remove from favorites"' in content
    assert 'name="is_favorite" value="0"' in content
    assert f'name="return_to" value="{return_to}"' in content
    assert 'name="q" value="soup"' in content
    assert "bi-heart-fill" in content
    recipe.refresh_from_db()
    assert recipe.is_favorite is True

    response = client.post(url, {"is_favorite": "0", "return_to": return_to}, headers={"HX-Request": "true"})

    content = response.content.decode()
    assert 'aria-pressed="false"' in content
    assert 'aria-label="Add to favorites"' in content
    assert 'name="is_favorite" value="1"' in content
    recipe.refresh_from_db()
    assert recipe.is_favorite is False


@pytest.mark.django_db
def test_htmx_favorite_of_another_users_recipe_is_not_found(client, user, other_user):
    foreign = Recipe.objects.create(user=other_user, title="Private")
    client.force_login(user)

    response = client.post(reverse("mampio:recipe-favorite", args=[foreign.pk]), {"is_favorite": "1"}, headers={"HX-Request": "true"})

    assert response.status_code == 404
    foreign.refresh_from_db()
    assert foreign.is_favorite is False


@pytest.mark.django_db
def test_favorite_without_htmx_still_redirects(client, user):
    recipe = Recipe.objects.create(user=user, title="Soup")
    client.force_login(user)

    response = client.post(reverse("mampio:recipe-favorite", args=[recipe.pk]), {"is_favorite": "1", "return_to": "detail"})

    assert response.status_code == 302
    assert response.url == reverse("mampio:recipe-detail", args=[recipe.pk])


@pytest.mark.django_db
@pytest.mark.parametrize(("favorites", "posts_with_htmx"), [("", True), ("1", False)])
def test_overview_hearts_post_with_htmx_except_in_favorites_only(client, user, favorites, posts_with_htmx):
    """With "favorites only" the heart keeps the full form post, so the unfavourited card leaves the list."""
    Recipe.objects.create(user=user, title="Soup", is_favorite=True)
    client.force_login(user)

    content = client.get(reverse("mampio:recipes"), {"favorites": favorites}).content.decode()

    assert ("hx-post=" in content) is posts_with_htmx
