"""Browser tests of the live recipe search: results narrow while typing, without reloading the page."""

import pytest
from playwright.sync_api import expect

from mampio.services import create_recipe


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
def test_typing_narrows_the_recipes_without_reload_and_back_restores_them(authenticated_page, user, live_server):
    create_recipe(user, title="Red curry", ingredients=[{"name": "Smoked tofu"}])
    create_recipe(user, title="Tofu salad")
    create_recipe(user, title="Lentil soup")
    page = authenticated_page
    page.goto(f"{live_server.url}/recipes/")
    cards = page.locator("#recipes [data-list-id]")
    expect(cards).to_have_count(3)
    page.evaluate("window.loadedOnce = true")
    search = page.get_by_role("searchbox", name="Search recipes")

    search.press_sequentially("tofu", delay=30)

    expect(cards).to_have_count(2)
    expect(page.locator("#recipes")).not_to_contain_text("Lentil soup")
    expect(page).to_have_url(f"{live_server.url}/recipes/?q=tofu")
    expect(search).to_be_focused()
    expect(page.get_by_role("link", name="Reset filters", exact=True)).to_be_visible()
    assert page.evaluate("window.loadedOnce") is True

    search.press_sequentially("x", delay=30)
    expect(page.get_by_text("No matching recipes")).to_be_visible()
    expect(page.get_by_role("button", name="Edit", exact=True)).to_have_count(0)

    page.go_back()
    expect(page).to_have_url(f"{live_server.url}/recipes/?q=tofu")
    expect(cards).to_have_count(2)
    expect(search).to_have_value("tofu")


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
def test_repeating_a_search_after_back_narrows_the_recipes_again(authenticated_page, user, live_server):
    create_recipe(user, title="Tofu salad")
    create_recipe(user, title="Lentil soup")
    page = authenticated_page
    page.goto(f"{live_server.url}/recipes/")
    cards = page.locator("#recipes [data-list-id]")
    search = page.get_by_role("searchbox", name="Search recipes")
    search.fill("tofu")
    expect(cards).to_have_count(1)
    page.go_back()
    expect(page).to_have_url(f"{live_server.url}/recipes/")
    expect(cards).to_have_count(2)

    search.fill("tofu")

    expect(page).to_have_url(f"{live_server.url}/recipes/?q=tofu")
    expect(cards).to_have_count(1)
    expect(page.get_by_role("link", name="Reset filters", exact=True)).to_be_visible()
