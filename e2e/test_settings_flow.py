"""Browser tests of the settings page: choosing the planned meals saves at once, the planner follows, and the
last meal cannot be switched off.
"""

import re

import pytest
from playwright.sync_api import expect

from accounts.models import User

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]


def test_meal_choice_saves_at_once_and_shapes_the_planner(authenticated_page, user):
    page = authenticated_page
    page.get_by_role("button", name=user.email, exact=True).click()
    page.get_by_role("link", name="Settings", exact=True).click()
    expect(page.get_by_role("heading", name="Settings", exact=True)).to_be_visible()
    meals = page.locator("#settings-meals")
    # The no-JS save button stays hidden; each change is saved by HTMX.
    expect(meals.get_by_role("button", name="Save", exact=True)).to_have_count(0)

    meals.get_by_label("Breakfast", exact=True).uncheck()
    expect(meals.get_by_text("Saved", exact=True)).to_be_visible()
    meals.get_by_label("Lunch", exact=True).uncheck()
    expect(meals.get_by_label("Lunch", exact=True)).not_to_be_checked()
    expect(meals.get_by_text("Saved", exact=True)).to_be_visible()
    user.refresh_from_db()
    assert user.planned_meals == ["dinner"]

    # The last meal cannot be switched off: the error shows and the box comes back checked.
    meals.get_by_label("Dinner", exact=True).uncheck()
    expect(meals.get_by_text("Choose at least one meal.", exact=True)).to_be_visible()
    expect(meals.get_by_label("Dinner", exact=True)).to_be_checked()
    assert User.objects.get(pk=user.pk).planned_meals == ["dinner"]

    page.get_by_role("navigation").get_by_role("link", name="Meal planner", exact=True).click()
    expect(page.get_by_text(re.compile(r"^0 of 7 meals planned$"))).to_be_visible()
    expect(page.locator(".planner-meal-breakfast, .planner-meal-lunch")).to_have_count(0)
    expect(page.locator(".planner-meal-dinner")).to_have_count(7)


@pytest.mark.parametrize("width", [390, 1280])
def test_settings_page_fits_a_phone_and_a_wide_screen(authenticated_page, live_server, width):
    page = authenticated_page
    page.set_viewport_size({"width": width, "height": 844})
    page.goto(f"{live_server.url}/settings/")

    for title in ("Meals", "Language", "Shopping", "Data", "Account"):
        expect(page.get_by_role("heading", name=title, exact=True)).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
