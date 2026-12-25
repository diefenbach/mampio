"""Browser tests of the weekly planner: three meals per day saved at once from the recipe autocomplete,
closing an opened slot, the mobile layout, and building a shopping list.
"""

import re
from datetime import date

import pytest
from django.utils import timezone
from playwright.sync_api import Locator, Page, expect

from project.settings.base import SRC_DIR

from mampio.image_download import ImageDownloadError
from mampio.models import MealPlanEntry, ShoppingList
from mampio.services import create_recipe, week_start_for


def meal(page: Page, day: int, name: str) -> Locator:
    """The row of one meal (breakfast, lunch, dinner) of the nth day of the shown week."""
    return page.locator(".planner-day").nth(day).locator(f".planner-meal-{name}")


def open_search(row: Locator) -> Locator:
    """Open an empty meal's "+ Add", once planner.js has enhanced the page, and return its recipe search."""
    expect(row.page.locator(".planner-summary-text")).to_have_text(re.compile(r"\d+ of 21 meals planned"))
    row.locator("summary").click()
    search = row.locator("input.recipe-search")
    expect(search).to_be_focused()
    return search


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
def test_weekly_planning_saves_each_meal_at_once_and_builds_a_merged_list(authenticated_page, user, other_user):
    create_recipe(user, title="Onion soup", ingredients=[{"name": "Onion", "quantity": "2"}])
    create_recipe(user, title="Salad", ingredients=[{"name": "Onion", "quantity": "1"}])
    create_recipe(other_user, title="Private recipe")
    page = authenticated_page
    page.get_by_role("navigation").get_by_role("link", name="Meal planner", exact=True).click()
    expect(page.get_by_role("heading", name="Meal planner", exact=True)).to_be_visible()
    expect(page.get_by_text("0 of 21 meals planned", exact=True)).to_be_visible()
    dinner = meal(page, 0, "dinner")
    expect(dinner.get_by_role("button", name="Save plan", exact=True)).to_be_hidden()
    search = open_search(dinner)
    search.fill("sOuP")
    expect(dinner.get_by_role("option", name="Onion soup", exact=True)).to_be_visible()
    expect(page.get_by_role("option", name="Private recipe", exact=True)).to_have_count(0)
    search.press("ArrowDown")
    search.press("Enter")
    expect(dinner.get_by_role("link", name="Onion soup", exact=True)).to_be_visible()
    expect(dinner.locator(".planner-meal-picture")).to_have_attribute("src", "/static/mampio/recipe-placeholder.svg")
    expect(dinner.locator("input.recipe-search")).to_have_count(0)
    expect(page.get_by_text("1 of 21 meals planned", exact=True)).to_be_visible()

    lunch = meal(page, 1, "lunch")
    open_search(lunch).fill("sal")
    lunch.get_by_role("option", name="Salad", exact=True).click()
    expect(lunch.get_by_role("link", name="Salad", exact=True)).to_be_visible()
    assert {(entry.date.weekday(), entry.meal) for entry in MealPlanEntry.objects.filter(user=user)} == {
        (0, "dinner"),
        (1, "lunch"),
    }
    page.reload()
    expect(dinner.get_by_role("link", name="Onion soup", exact=True)).to_be_visible()
    expect(lunch.get_by_role("link", name="Salad", exact=True)).to_be_visible()
    expect(meal(page, 1, "dinner").locator("summary")).to_be_visible()

    page.get_by_role("button", name="Create shopping list from plan", exact=True).click()
    page.get_by_label("New list", exact=True).fill("Weekly shop")
    page.get_by_role("button", name="Create shopping list", exact=True).click()
    expect(page.get_by_role("heading", name="Weekly shop", exact=True)).to_be_visible()
    expect(page.locator(".shopping-item", has_text="Onion").locator(".item-quantity")).to_have_text("3")


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
def test_autocomplete_rejects_unselected_text_and_returns_after_clearing_a_meal(
    authenticated_page, user, live_server
):
    week = date(2026, 12, 28)
    create_recipe(user, title="Soup")
    create_recipe(user, title="Salad")
    page = authenticated_page
    page.goto(f"{live_server.url}/planner/?week={week.isoformat()}")
    dinner = meal(page, 0, "dinner")
    search = open_search(dinner)
    search.fill("Does not exist")
    search.press("Enter")
    expect(search).to_have_value("Does not exist")
    assert not MealPlanEntry.objects.filter(user=user, date=week).exists()

    search.fill("sou")
    search.press("ArrowDown")
    search.press("Enter")
    expect(dinner.get_by_role("link", name="Soup", exact=True)).to_be_visible()
    expect(search).to_have_count(0)
    page.reload()
    expect(dinner.get_by_role("link", name="Soup", exact=True)).to_be_visible()
    dinner.get_by_role("button", name="Remove Dinner from this day", exact=True).click()
    expect(dinner.get_by_text("Add dinner", exact=True)).to_be_visible()
    assert not MealPlanEntry.objects.filter(user=user, date=week).exists()
    search = open_search(dinner)
    expect(search).to_have_value("")
    search.fill("sal")
    dinner.get_by_role("option", name="Salad", exact=True).click()
    expect(dinner.get_by_role("link", name="Salad", exact=True)).to_be_visible()
    assert MealPlanEntry.objects.get(user=user, date=week).meal == "dinner"

    page.get_by_role("link", name="Next week", exact=True).click()
    expect(page).to_have_url(f"{live_server.url}/planner/?week=2027-01-04")
    page.get_by_role("link", name="Previous week", exact=True).click()
    expect(page).to_have_url(f"{live_server.url}/planner/?week=2026-12-28")


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
def test_an_opened_slot_closes_on_escape_outside_click_and_when_another_opens(authenticated_page, user):
    create_recipe(user, title="Soup")
    page = authenticated_page
    page.get_by_role("navigation").get_by_role("link", name="Meal planner", exact=True).click()
    breakfast, lunch = meal(page, 0, "breakfast"), meal(page, 0, "lunch")
    slot = breakfast.locator("details")

    search = open_search(breakfast)
    search.fill("sou")
    expect(breakfast.get_by_role("listbox")).to_be_visible()
    search.press("Escape")
    expect(slot).not_to_have_attribute("open", "")
    expect(search).to_be_hidden()
    expect(breakfast.locator("summary")).to_be_focused()

    open_search(breakfast)
    page.get_by_role("heading", name="Meal planner", exact=True).click()
    expect(slot).not_to_have_attribute("open", "")

    open_search(breakfast)
    # The open suggestions cover the next slot, so open it from the keyboard.
    lunch.locator("summary").press("Enter")
    expect(lunch.locator("input.recipe-search")).to_be_focused()
    expect(slot).not_to_have_attribute("open", "")
    expect(lunch.locator("details")).to_have_attribute("open", "")
    assert not MealPlanEntry.objects.exists()


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
def test_breakfast_planned_in_the_planner_shows_on_home_and_can_be_cleared(authenticated_page, user, live_server):
    today = timezone.localdate()
    create_recipe(user, title="Porridge")
    page = authenticated_page
    page.goto(f"{live_server.url}/planner/")
    breakfast = page.locator(f"#meal-{today.isoformat()}-breakfast")
    open_search(breakfast).fill("porr")
    breakfast.get_by_role("option", name="Porridge", exact=True).click()
    expect(breakfast.get_by_role("link", name="Porridge", exact=True)).to_be_visible()

    page.goto(f"{live_server.url}/")
    today_block = page.locator('section[aria-labelledby="home-today-title"]')
    expect(today_block.locator("article", has_text="Breakfast").get_by_role("link", name="Porridge")).to_be_visible()
    page.locator('section[aria-labelledby="home-week-title"] a[aria-current="date"]').click()
    expect(page).to_have_url(
        f"{live_server.url}/planner/?week={week_start_for(today).isoformat()}#day-{today.isoformat()}"
    )
    breakfast.get_by_role("button", name="Remove Breakfast from this day", exact=True).click()
    expect(breakfast.get_by_text("Add breakfast", exact=True)).to_be_visible()
    assert not MealPlanEntry.objects.filter(user=user).exists()

    page.goto(f"{live_server.url}/")
    expect(today_block.get_by_role("link", name="Porridge")).to_have_count(0)
    expect(today_block.get_by_role("link", name=re.compile("Breakfast"))).to_be_visible()


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
def test_mobile_planner_selects_a_recipe_without_horizontal_overflow(authenticated_page, user):
    recipe = create_recipe(user, title="A very long recipe title for an easy weekday dinner")
    page = authenticated_page
    page.set_viewport_size({"width": 390, "height": 844})
    page.get_by_role("navigation").get_by_role("link", name="Meal planner", exact=True).click()
    dinner = meal(page, 0, "dinner")
    open_search(dinner).fill("weekday")
    dinner.get_by_role("option", name=recipe.title, exact=True).click()
    expect(dinner.get_by_role("link", name=recipe.title, exact=True)).to_be_visible()
    expect(dinner.locator("input.recipe-search")).to_have_count(0)
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("width", [1280, 390])
def test_an_opened_slot_search_fills_the_meal_row(authenticated_page, user, width):
    create_recipe(user, title="Soup")
    page = authenticated_page
    page.set_viewport_size({"width": width, "height": 844})
    page.get_by_role("navigation").get_by_role("link", name="Meal planner", exact=True).click()
    dinner = meal(page, 0, "dinner")
    search = open_search(dinner)
    row_box = dinner.bounding_box()
    search_box = search.bounding_box()
    assert search_box["width"] >= row_box["width"] - 40
    assert row_box["x"] <= search_box["x"] and search_box["x"] + search_box["width"] <= row_box["x"] + row_box["width"]

    search.fill("sou")
    expect(dinner.get_by_role("option", name="Soup", exact=True)).to_be_visible()
    # The suggestions may be wider than a narrow day column, never narrower than the search.
    assert dinner.get_by_role("listbox").bounding_box()["width"] >= search_box["width"] - 1
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
def test_duplicate_titles_select_the_chosen_recipe_id(authenticated_page, user):
    first = create_recipe(user, title="Soup")
    second = create_recipe(user, title="Soup")
    page = authenticated_page
    page.get_by_role("navigation").get_by_role("link", name="Meal planner", exact=True).click()
    dinner = meal(page, 0, "dinner")
    open_search(dinner).fill("soup")
    choices = dinner.get_by_role("option", name="Soup", exact=True)
    expect(choices).to_have_count(2)
    choices.nth(1).click()
    expect(dinner.get_by_role("link", name="Soup", exact=True)).to_be_visible()
    entry = MealPlanEntry.objects.get(user=user)
    assert entry.recipe_id == max(first.pk, second.pk)


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
def test_planner_searches_titles_descriptions_and_ingredients(authenticated_page, user, other_user):
    recipe = create_recipe(
        user,
        title="Weeknight bowl",
        description="Cremiges Sommergericht",
        ingredients=[{"name": "Kichererbsen", "quantity": "200 g"}, {"name": "Räuchertofu"}],
        steps=[{"text": "Zuerst rösten, danach pürieren."}],
    )
    create_recipe(user, title="Kichererbsen Suppe")
    create_recipe(other_user, title="Private bowl", description="Geheime Zutat")
    page = authenticated_page
    page.get_by_role("navigation").get_by_role("link", name="Meal planner", exact=True).click()
    dinner = meal(page, 0, "dinner")
    search = open_search(dinner)
    bowl = dinner.get_by_role("option").filter(has_text=recipe.title)
    soup = dinner.get_by_role("option").filter(has_text="Kichererbsen Suppe")
    matched_ingredients = bowl.locator(".recipe-suggestion-ingredients")

    # Matches by title or description show no ingredient line.
    for query in ("BOWL", "  BOWL   weekNIGHT  ", "sommer"):
        search.fill(query)
        expect(bowl).to_be_visible()
        expect(matched_ingredients).to_have_count(0)
        expect(soup).to_have_count(0)

    # A match by ingredient names the matched ingredient below the title; the title match shows none.
    search.fill("KICHERERBSEN")
    expect(matched_ingredients).to_have_text("Kichererbsen")
    expect(soup).to_be_visible()
    expect(soup.locator(".recipe-suggestion-ingredients")).to_have_count(0)
    search.fill("bowl räuchertofu")
    expect(matched_ingredients).to_have_text("Räuchertofu")
    expect(soup).to_have_count(0)

    # Steps, quantities, other users' recipes, and words found nowhere do not match.
    for query in ("pÜrieren", "200", "bowl Erdbeeren", "Geheime Zutat"):
        search.fill(query)
        expect(dinner.get_by_role("option")).to_have_count(0)

    search.fill("weeknight räuchertofu")
    search.press("ArrowDown")
    search.press("Enter")
    expect(dinner.get_by_role("link", name=recipe.title, exact=True)).to_be_visible()
    assert MealPlanEntry.objects.get(user=user).recipe_id == recipe.pk


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("width", [1280, 390])
def test_recipe_suggestions_and_planned_meals_show_pictures_on_the_left(
    served_media, authenticated_page, user, live_server, width, fetch_image
):
    logo = (SRC_DIR / "mampio/static/mampio/logo.png").read_bytes()
    picture_url = "https://example.com/soup.png"

    def fetch(url: str) -> bytes:
        if url != picture_url:
            raise ImageDownloadError("unreachable")
        return logo
    fetch_image.side_effect = fetch
    title = "Soup with a picture and a long title for a relaxed weekday dinner"
    pictured_recipe = create_recipe(user, title=title, image_url=picture_url)
    create_recipe(user, title="Soup without a picture")
    create_recipe(user, title="Soup with a missing picture", image_url="https://example.com/missing.png")
    page = authenticated_page
    page.set_viewport_size({"width": width, "height": 844})
    page.get_by_role("navigation").get_by_role("link", name="Meal planner", exact=True).click()
    dinner = meal(page, 0, "dinner")
    open_search(dinner).fill("soup")
    pictured = dinner.get_by_role("option", name=title, exact=True)
    picture = pictured.locator("img")
    expect(picture).to_be_visible()
    # The stored download, never the external address.
    pictured_recipe.refresh_from_db()
    expect(picture).to_have_attribute("src", pictured_recipe.image.url)
    expect(picture).to_have_js_property("complete", True)
    assert picture.evaluate("image => image.naturalWidth > 0")
    picture_box = picture.bounding_box()
    assert abs(picture_box["width"] - 44) <= 1
    assert abs(picture_box["height"] - 44) <= 1
    title_box = pictured.get_by_text(title, exact=True).bounding_box()
    assert picture_box["x"] + picture_box["width"] < title_box["x"]

    for name in ("Soup without a picture", "Soup with a missing picture"):
        fallback = dinner.get_by_role("option", name=name, exact=True).locator("img")
        expect(fallback).to_have_attribute("src", "/static/mampio/recipe-placeholder.svg")
        expect(fallback).to_have_js_property("complete", True)
        assert fallback.evaluate("image => image.naturalWidth > 0")
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")

    picture.click()
    link = dinner.get_by_role("link", name=title, exact=True)
    expect(link).to_be_visible()
    selected_picture = dinner.locator(".planner-meal-picture")
    expect(selected_picture).to_be_visible()
    expect(selected_picture).to_have_attribute("src", pictured_recipe.image.url)
    assert selected_picture.bounding_box()["x"] < link.bounding_box()["x"]
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    # The whole meal card is a link to the recipe, its picture included.
    picture_box = selected_picture.bounding_box()
    page.mouse.click(picture_box["x"] + picture_box["width"] / 2, picture_box["y"] + picture_box["height"] / 2)
    expect(page.get_by_role("heading", name=title, exact=True)).to_be_visible()
    # Going back shows the week as saved, not a cached copy from before the meal was planned.
    page.go_back()
    expect(link).to_be_visible()
    link.click()
    expect(page.get_by_role("heading", name=title, exact=True)).to_be_visible()


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("width", [1280, 390])
def test_plan_list_modal_reopens_on_error_and_adds_to_existing_list(authenticated_page, user, live_server, width):
    week = date(2026, 12, 28)
    recipe = create_recipe(user, title="Soup", ingredients=[{"name": "Carrot", "quantity": "2"}])
    MealPlanEntry.objects.create(user=user, date=week, recipe=recipe)
    target = ShoppingList.objects.create(user=user, title="Existing weekly shop")
    page = authenticated_page
    page.set_viewport_size({"width": width, "height": 844})
    page.goto(f"{live_server.url}/planner/?week={week.isoformat()}")
    modal = page.get_by_role("dialog", name="Create shopping list from plan", exact=True)
    trigger = page.get_by_role("button", name="Create shopping list from plan", exact=True)
    heading_box = page.get_by_role("heading", name="Meal planner", exact=True).bounding_box()
    button_box = trigger.bounding_box()
    if width >= 768:
        # Title, week navigation and the button share one row.
        assert button_box["x"] > heading_box["x"] + heading_box["width"]
        assert button_box["y"] < heading_box["y"] + heading_box["height"]
    else:
        assert button_box["y"] >= heading_box["y"] + heading_box["height"]
    expect(modal).to_be_hidden()
    expect(page.get_by_label("New list", exact=True)).to_be_hidden()
    trigger.click()
    expect(modal).to_be_visible()
    modal.get_by_role("button", name="Cancel", exact=True).click()
    expect(modal).to_be_hidden()
    trigger.click()
    modal.get_by_role("button", name="Create shopping list", exact=True).click()
    expect(modal).to_be_visible()
    expect(modal.locator(".alert-danger")).to_be_visible()
    expect(modal.locator('input[name="week_start"]')).to_have_value(week.isoformat())
    expect(modal.locator("select")).to_be_focused()
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    modal.locator("select").select_option(str(target.pk))
    modal.get_by_role("button", name="Create shopping list", exact=True).click()
    expect(page.get_by_role("heading", name=target.title, exact=True)).to_be_visible()
    expect(page.locator(".shopping-item", has_text="Carrot").locator(".item-quantity")).to_have_text("2")


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
def test_a_recipe_created_after_the_page_loaded_can_be_planned_in_a_cleared_meal(authenticated_page, user, live_server):
    week = date(2026, 12, 28)
    soup = create_recipe(user, title="Soup")
    MealPlanEntry.objects.create(user=user, date=week, meal="dinner", recipe=soup)
    page = authenticated_page
    page.goto(f"{live_server.url}/planner/?week={week.isoformat()}")
    dinner = meal(page, 0, "dinner")
    expect(dinner.get_by_role("link", name="Soup", exact=True)).to_be_visible()
    curry = create_recipe(user, title="Late curry")

    dinner.get_by_role("button", name="Remove Dinner from this day", exact=True).click()
    search = open_search(dinner)
    expect(dinner.get_by_role("option")).to_have_count(2)
    search.fill("curry")
    option = dinner.get_by_role("option", name="Late curry", exact=True)
    expect(option.locator("img")).to_have_attribute("src", "/static/mampio/recipe-placeholder.svg")
    option.click()

    expect(dinner.get_by_role("link", name="Late curry", exact=True)).to_be_visible()
    assert MealPlanEntry.objects.get(user=user).recipe == curry
