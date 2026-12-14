"""Browser test: on a phone, tapping the favourite heart flips it in place, without a reload or a scroll jump."""

import pytest
from playwright.sync_api import expect

from mampio.models import Recipe
from mampio.services import create_recipe

PHONE = {"width": 390, "height": 844}


def _tap_heart_and_assert_no_reload(page, heart_container):
    page.evaluate("window.reloadMarker = 'still here'")
    scroll_before = page.evaluate("window.scrollY")
    assert scroll_before > 0
    heart_container.get_by_role("button", name="Add to favorites", exact=True).click()
    flipped = heart_container.get_by_role("button", name="Remove from favorites", exact=True)
    expect(flipped).to_have_attribute("aria-pressed", "true")
    expect(flipped).to_have_attribute("title", "Remove from favorites")
    expect(flipped.locator("i")).to_have_class("bi bi-heart-fill")
    assert page.evaluate("window.reloadMarker") == "still here"
    assert page.evaluate("window.scrollY") == scroll_before
    flipped.click()
    expect(heart_container.get_by_role("button", name="Add to favorites", exact=True)).to_have_attribute("aria-pressed", "false")
    assert page.evaluate("window.reloadMarker") == "still here"
    assert page.evaluate("window.scrollY") == scroll_before


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
def test_detail_heart_flips_without_reload_or_scroll_jump(authenticated_page, user, live_server):
    recipe = create_recipe(user, title="Long soup", steps=[{"text": f"Step number {n} of a long recipe."} for n in range(40)])
    page = authenticated_page
    page.set_viewport_size(PHONE)
    page.goto(f"{live_server.url}/recipes/{recipe.pk}/")
    picture = page.locator("header .recipe-card-actions")
    heart_top = page.get_by_role("button", name="Add to favorites", exact=True).bounding_box()["y"]
    page.evaluate(f"window.scrollTo(0, {heart_top - 10})")
    page.wait_for_function("window.scrollY > 0")

    _tap_heart_and_assert_no_reload(page, picture)

    expect(page).to_have_url(f"{live_server.url}/recipes/{recipe.pk}/")
    assert not Recipe.objects.get(pk=recipe.pk).is_favorite


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
def test_overview_heart_flips_without_reload_or_scroll_jump(authenticated_page, user, live_server):
    for n in range(6):
        create_recipe(user, title=f"Recipe {n}")
    page = authenticated_page
    page.set_viewport_size(PHONE)
    page.goto(f"{live_server.url}/recipes/")
    card = page.locator("#recipes article").nth(4)
    title = card.get_by_role("link").inner_text()
    heart_top = card.get_by_role("button", name="Add to favorites", exact=True).bounding_box()["y"]
    page.evaluate(f"window.scrollTo(0, {heart_top - 10})")
    page.wait_for_function("window.scrollY > 0")

    _tap_heart_and_assert_no_reload(page, card)

    assert not Recipe.objects.get(title=title).is_favorite
