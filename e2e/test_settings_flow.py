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
    saved = meals.get_by_text("Saved", exact=True)
    expect(saved).to_be_visible()
    first_saved = saved.element_handle()
    meals.get_by_label("Lunch", exact=True).uncheck()
    # The first "Saved" stays until the second response replaces the card.
    first_saved.wait_for_element_state("hidden")
    expect(saved).to_be_visible()
    expect(meals.get_by_label("Lunch", exact=True)).not_to_be_checked()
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


def _box(locator) -> dict[str, float]:
    box = locator.bounding_box()
    assert box is not None
    return box


@pytest.mark.parametrize("language", ["en", "de"])
@pytest.mark.parametrize("width", [768, 1280, 1600])
def test_meal_toggles_share_one_line_from_tablets_up(authenticated_page, live_server, width, language):
    page = authenticated_page
    page.context.add_cookies([{"name": "django_language", "value": language, "url": live_server.url}])
    page.set_viewport_size({"width": width, "height": 900})
    page.goto(f"{live_server.url}/settings/")

    card = _box(page.locator("#settings-meals"))
    meals = [_box(toggle) for toggle in page.locator(".settings-meal").all()]
    assert len(meals) == 3
    assert len({round(meal["y"]) for meal in meals}) == 1
    assert all(meal["x"] + meal["width"] <= card["x"] + card["width"] for meal in meals)


def test_meal_toggles_stack_in_full_width_rows_on_a_phone(authenticated_page, live_server):
    page = authenticated_page
    page.set_viewport_size({"width": 390, "height": 900})
    page.goto(f"{live_server.url}/settings/")

    meals = [_box(toggle) for toggle in page.locator(".settings-meal").all()]
    assert len({round(meal["y"]) for meal in meals}) == 3
    assert len({round(meal["width"]) for meal in meals}) == 1


@pytest.mark.parametrize("width", [1280, 1600])
def test_cards_in_a_row_are_equally_tall_with_their_actions_at_the_bottom(authenticated_page, live_server, width):
    page = authenticated_page
    page.set_viewport_size({"width": width, "height": 900})
    page.goto(f"{live_server.url}/settings/")

    for left, right in (("settings-meals-title", "settings-language-title"), ("settings-shopping-title", "settings-data-title")):
        cards = [page.locator(f'section[aria-labelledby="{title}"]') for title in (left, right)]
        boxes = [_box(card) for card in cards]
        assert boxes[0]["y"] == boxes[1]["y"]
        assert boxes[0]["height"] == boxes[1]["height"]
        assert boxes[0]["x"] < boxes[1]["x"]
        bottoms = [_box(card.locator(".settings-actions")) for card in cards]
        assert round(bottoms[0]["y"] + bottoms[0]["height"]) == round(bottoms[1]["y"] + bottoms[1]["height"])


def test_name_is_saved_in_place_shown_in_the_menu_and_deleted_again(authenticated_page, live_server, user):
    page = authenticated_page
    navigation = page.get_by_role("navigation").first
    page.goto(f"{live_server.url}/settings/")
    account = page.locator("#settings-account")
    name = account.get_by_label("Name", exact=True)
    saved = account.get_by_text("Saved", exact=True)
    expect(name).to_have_value("")

    name.fill("  Anna Ünal ")
    name.press("Enter")
    expect(saved).to_be_visible()
    # The field shows what is stored, and the rest of the page stays.
    expect(name).to_have_value("Anna Ünal")
    expect(page).to_have_url(f"{live_server.url}/settings/")
    expect(account.get_by_role("link", name="Delete account")).to_be_visible()
    # The menu follows without a reload and still opens.
    menu = navigation.get_by_role("button", name="Anna Ünal", exact=True)
    expect(menu).to_have_text("Anna Ünal")
    expect(navigation.get_by_role("button", name=user.email, exact=True)).to_have_count(0)
    menu.click()
    expect(navigation.get_by_role("link", name="Help", exact=True)).to_be_visible()
    menu.click()
    expect(navigation.get_by_role("link", name="Help", exact=True)).to_be_hidden()
    page.reload()
    expect(name).to_have_value("Anna Ünal")
    expect(saved).to_have_count(0)

    name.fill("")
    account.get_by_role("button", name="Save", exact=True).click()
    expect(navigation.get_by_role("button", name=user.email, exact=True)).to_be_visible()
    expect(saved).to_be_visible()
    user.refresh_from_db()
    assert user.get_full_name() == ""


@pytest.mark.parametrize("language", ["en", "de"])
@pytest.mark.parametrize("width", [390, 992, 1280])
def test_a_very_long_name_keeps_the_header_on_one_line(authenticated_page, live_server, user, width, language):
    page = authenticated_page
    page.context.add_cookies([{"name": "django_language", "value": language, "url": live_server.url}])
    page.set_viewport_size({"width": width, "height": 900})
    page.goto(f"{live_server.url}/settings/")
    header = page.locator("nav.navbar")
    height = _box(header)["height"]
    links = [_box(link)["height"] for link in header.locator("a.btn").all()]

    for name in ("W" * 150, "Wolfeschlegel " * 10):
        user.first_name = name.strip()
        user.save()
        page.reload()

        assert _box(header)["height"] == height
        assert [_box(link)["height"] for link in header.locator("a.btn").all()] == links
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        expect(header.get_by_role("button", name=name.strip(), exact=True)).to_be_visible()
