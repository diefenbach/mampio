"""A shared recipe is public, but only through its secret link. A stranger guesses links, uses one after the owner
stopped sharing, and reads the page for traces of the owner or their other records."""

import pytest
from django.urls import reverse

from mampio.services import share_recipe, unshare_recipe
from mampio.tests.attacks.helpers import Records, database_snapshot

pytestmark = pytest.mark.django_db


@pytest.fixture
def shared_url(victim: Records) -> str:
    """The public link of the victim's recipe."""
    victim.recipe = share_recipe(victim.user, recipe_id=victim.recipe.pk)
    return reverse("recipe-public", args=[victim.recipe.share_token])


@pytest.mark.parametrize("guess", ["id", "token in other case", "start of the token"])
def test_a_guessed_link_is_not_found(client, victim, shared_url, guess):
    """Next to the shared recipe, the victim has one that is not shared."""
    private = victim.user.recipes.create(title=f"{victim.word} private")
    token = victim.recipe.share_token or ""
    guesses = {"id": str(private.pk), "token in other case": token.swapcase(), "start of the token": token[:10]}

    response = client.get(reverse("recipe-public", args=[guesses[guess]]))

    assert response.status_code == 404
    assert victim.word not in response.content.decode()


def test_the_link_is_dead_after_sharing_stopped_and_stays_dead(client, victim, shared_url):
    assert client.get(shared_url).status_code == 200

    unshare_recipe(victim.user, recipe_id=victim.recipe.pk)
    stopped = client.get(shared_url)
    share_recipe(victim.user, recipe_id=victim.recipe.pk)
    shared_again = client.get(shared_url)

    for response in (stopped, shared_again):
        assert response.status_code == 404
        assert victim.word not in response.content.decode()


def test_the_page_shows_nothing_about_the_owner(client, victim, shared_url):
    victim.user.first_name, victim.user.last_name = "Victoria", "Ownerson"
    victim.user.save()
    victim.user.recipes.create(title="Private stew")

    html = client.get(shared_url).content.decode()

    assert victim.recipe.title in html
    for private in (victim.user.email, "Victoria", "Ownerson", "Private stew", victim.shopping_list.title,
                    victim.item.name, victim.token.key):
        assert private not in html
    for name in ("mampio:recipe-detail", "mampio:recipe-update", "mampio:recipe-share"):
        assert reverse(name, args=[victim.recipe.pk]) not in html


@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
def test_the_link_changes_nothing(client, shared_url, method):
    before = database_snapshot()

    response = getattr(client, method)(shared_url, {"title": "hacked", "action": "unshare"})

    assert response.status_code == 405
    assert database_snapshot() == before
