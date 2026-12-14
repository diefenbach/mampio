"""Cooking mode: one owned recipe's steps as cards, the start card from ?step=, and the link from the recipe page."""

import re

import pytest
from django.urls import reverse

from mampio.services import create_recipe


@pytest.fixture
def recipe(user):
    return create_recipe(
        user,
        title="Curry",
        ingredients=[{"name": "Tofu", "quantity": "200 g"}, {"name": "Spinach", "quantity": ""}],
        steps=["Fry the tofu.", "Add the spinach.", "Serve."],
    )


def cook_url(recipe, query=""):
    return reverse("mampio:recipe-cook", args=[recipe.pk]) + query


def nav_link(html, marker):
    """Return the opening tag of the Previous, Next, or Done link."""
    return re.search(rf"<a [^>]*{marker}[^>]*>", html).group(0)


def test_owner_sees_every_step_in_order_and_the_ingredients(client, user, recipe):
    client.force_login(user)

    html = client.get(cook_url(recipe)).content.decode()

    texts = re.findall(r'<div class="cook-step-text">(.*?)</div>', html)
    assert texts == ["Fry the tofu.", "Add the spinach.", "Serve."]
    assert re.findall(r'id="step-(\d+)"', html) == ["1", "2", "3"]
    assert "200 g" in html and "Tofu" in html and "Spinach" in html
    assert 'data-cook-start="1"' in html


def test_other_users_recipe_is_not_found(client, other_user, recipe):
    client.force_login(other_user)

    response = client.get(cook_url(recipe))

    assert response.status_code == 404
    assert "Fry the tofu." not in response.content.decode()


def test_anonymous_visitor_is_sent_to_the_login(client, recipe):
    response = client.get(cook_url(recipe))

    assert response.status_code == 302
    assert response["Location"].startswith(reverse("account_login"))


@pytest.mark.parametrize(
    ("query", "start"),
    [("", 1), ("?step=2", 2), ("?step=0", 1), ("?step=-4", 1), ("?step=99", 3), ("?step=two", 1)],
)
def test_step_parameter_is_clamped_to_the_recipes_steps(client, user, recipe, query, start):
    client.force_login(user)

    html = client.get(cook_url(recipe, query)).content.decode()

    assert f'data-cook-start="{start}"' in html


def test_middle_step_links_to_its_neighbours_and_hides_done(client, user, recipe):
    client.force_login(user)

    html = client.get(cook_url(recipe, "?step=2")).content.decode()

    assert 'href="?step=1#step-1"' in nav_link(html, "data-cook-prev")
    assert 'href="?step=3#step-3"' in nav_link(html, "data-cook-next")
    assert " hidden" in nav_link(html, "data-cook-done")


def test_first_step_disables_previous_and_last_step_offers_done(client, user, recipe):
    client.force_login(user)

    first = client.get(cook_url(recipe, "?step=1")).content.decode()
    last = client.get(cook_url(recipe, "?step=3")).content.decode()

    previous = nav_link(first, "data-cook-prev")
    assert 'aria-disabled="true"' in previous and "href=" not in previous
    following = nav_link(last, "data-cook-next")
    assert 'aria-disabled="true"' in following and "href=" not in following
    done = nav_link(last, "data-cook-done")
    assert " hidden" not in done
    assert f'href="{reverse("mampio:recipe-detail", args=[recipe.pk])}"' in done


def test_recipe_without_steps_shows_a_message_and_the_ingredients(client, user):
    recipe = create_recipe(user, title="Salad", ingredients=[{"name": "Lettuce", "quantity": "1"}], steps=[])
    client.force_login(user)

    html = client.get(cook_url(recipe)).content.decode()

    assert "This recipe has no steps yet." in html
    assert "Lettuce" in html
    assert "data-cook-track" not in html


def test_steps_are_read_in_german(client, user, recipe, settings):
    settings.LANGUAGE_CODE = "de"
    client.force_login(user)

    html = client.get(cook_url(recipe, "?step=2"), headers={"accept-language": "de"}).content.decode()

    label = re.search(r'<p class="cook-step-label">(.*?)</p>', html, re.S).group(1)
    assert re.sub(r"<[^>]+>|\s+", " ", label).split() == ["Schritt", "1", "von", "3"]
    assert 'aria-label="Zurück"' in nav_link(html, "data-cook-prev")
    assert 'aria-label="Weiter"' in nav_link(html, "data-cook-next")


def test_recipe_page_links_to_the_cooking_mode(client, user, recipe):
    client.force_login(user)

    html = client.get(reverse("mampio:recipe-detail", args=[recipe.pk])).content.decode()

    assert f'href="{cook_url(recipe)}"' in html


@pytest.mark.parametrize(("language", "cook_key", "done_key", "cook_title"), [("en", "C", "D", "Cook (C)"), ("de", "K", "F", "Kochen (K)")])
def test_shortcut_keys_follow_the_language(client, user, recipe, settings, language, cook_key, done_key, cook_title):
    settings.LANGUAGE_CODE = language
    client.force_login(user)

    detail = client.get(reverse("mampio:recipe-detail", args=[recipe.pk])).content.decode()
    cook = client.get(cook_url(recipe, "?step=3")).content.decode()

    cook_link = re.search(r"<a [^>]*data-cook-shortcut[^>]*>", detail).group(0)
    assert f'data-cook-shortcut="{cook_key}"' in cook_link
    assert f'aria-keyshortcuts="{cook_key}"' in cook_link
    assert f'title="{cook_title}"' in cook_link
    assert f'data-cook-shortcut="{done_key}"' in nav_link(cook, "data-cook-done")
