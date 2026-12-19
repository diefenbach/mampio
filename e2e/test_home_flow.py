"""Browser tests of the home page: its actions, today's meals, and the week strip."""

import re

import pytest
from django.utils import timezone
from playwright.sync_api import expect

from mampio.models import MealPlanEntry
from mampio.services import (
    create_item,
    create_recipe,
    create_shopping_list,
    set_meal_plan_recipe,
    week_start_for,
)


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("width", [1280, 390])
def test_home_actions_stay_grouped_at_right(authenticated_page, width):
    page = authenticated_page
    page.set_viewport_size({"width": width, "height": 844})
    main = page.locator("main")
    for heading, create, navigation in [
        ("Shopping lists", "New list", "See all lists"),
        ("Recipes", "New recipe", "See all recipes"),
        ("This week", "Meal planner", "Next week"),
    ]:
        title = main.get_by_role("heading", name=heading, exact=True)
        nav = title.locator("xpath=ancestor::section").get_by_role("link", name=navigation, exact=True)
        expect(nav).to_have_class(re.compile(r"btn btn-sm btn-outline-secondary"))
        title_box, nav_box = title.bounding_box(), nav.bounding_box()
        section_box = title.locator("xpath=ancestor::section").bounding_box()
        assert abs(nav_box["x"] + nav_box["width"] - section_box["x"] - section_box["width"]) < 2
        assert title_box["y"] < nav_box["y"] + nav_box["height"]
        assert nav_box["y"] < title_box["y"] + title_box["height"]
        if create:
            action = main.get_by_role("link", name=create, exact=True)
            action_box = action.bounding_box()
            assert action_box["x"] > title_box["x"] + title_box["width"]
            assert abs(nav_box["x"] - action_box["x"] - action_box["width"] - 8) < 2
            assert abs(action_box["y"] - nav_box["y"]) < 2
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    main.get_by_role("link", name="See all recipes", exact=True).click()
    expect(page).to_have_url(re.compile(r"/recipes/$"))


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
def test_breakfast_planned_from_a_recipe_shows_today_and_links_to_the_planner(authenticated_page, user, live_server):
    page = authenticated_page
    today = timezone.localdate()
    monday = week_start_for(today)
    recipe = create_recipe(user, title="Porridge")
    page.goto(f"{live_server.url}/recipes/{recipe.pk}/")
    page.get_by_role("button", name="Plan recipe", exact=True).click()
    modal = page.get_by_role("dialog", name="Add to meal planner", exact=True)
    modal.get_by_label("Date", exact=True).fill(today.isoformat())
    modal.get_by_label("Meal", exact=True).select_option("breakfast")
    modal.get_by_role("button", name="Add to planner", exact=True).click()
    expect(page).to_have_url(f"{live_server.url}/planner/?week={monday.isoformat()}")

    page.goto(f"{live_server.url}/")
    today_block = page.locator('section[aria-labelledby="home-today-title"]')
    breakfast = today_block.locator("article", has_text="Breakfast")
    expect(breakfast.get_by_role("link", name="Porridge", exact=True)).to_be_visible()
    assert MealPlanEntry.objects.get(user=user, date=today).meal == "breakfast"
    week = page.locator('section[aria-labelledby="home-week-title"]')
    today_tile = week.locator('a[aria-current="date"]')
    expect(today_tile.get_by_role("img", name="Breakfast: Porridge", exact=True)).to_be_visible()
    today_block.get_by_role("link", name=re.compile("Lunch")).click()
    expect(page).to_have_url(f"{live_server.url}/planner/?week={monday.isoformat()}#meal-{today.isoformat()}-lunch")
    page.go_back()
    today_tile.click()
    expect(page).to_have_url(
        f"{live_server.url}/planner/?week={monday.isoformat()}#day-{today.isoformat()}"
    )


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("width", [1280, 390, 360])
def test_brand_name_shows_next_to_the_logo_without_crowding_the_navigation(authenticated_page, width):
    page = authenticated_page
    page.set_viewport_size({"width": width, "height": 844})
    word = page.locator(".navbar-brand .brand-word")
    expect(word).to_be_visible()
    word_box = word.bounding_box()
    first_nav_button = page.locator(".navbar .btn").first.bounding_box()
    assert word_box["x"] + word_box["width"] < first_nav_button["x"]
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("width", [1280, 992, 991, 768, 390])
def test_navigation_buttons_keep_icon_and_label_on_one_line(authenticated_page, settings, width):
    """German labels are the longest; between tablet and desktop widths they used to wrap under their icons."""
    settings.LANGUAGE_CODE = "de"
    page = authenticated_page
    page.set_viewport_size({"width": width, "height": 844})
    page.reload()
    buttons = page.locator(".navbar .btn")
    heights = {round(button.bounding_box()["height"]) for button in buttons.all()}
    assert len(heights) == 1
    labels = page.locator(".navbar .btn span:visible")
    expect(labels).to_have_count(5 if width >= 992 else 0)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("width", [1280, 820, 390])
def test_todays_list_preview_shows_every_item_in_full(authenticated_page, user, live_server, width):
    """Beside three planned meals the card grows with its preview instead of clipping an item mid-line."""
    today = timezone.localdate()
    for meal, title in [("breakfast", "Porridge"), ("lunch", "Lentil soup"), ("dinner", "Pasta")]:
        set_meal_plan_recipe(user, today, create_recipe(user, title=title), meal)
    shopping_list = create_shopping_list(user, title="Market", date=today)
    names = [
        "Beer",
        "Gluten-free spelt wholemeal bread from the organic bakery around the corner",
        "Milk",
        "Tomatoes from the greenhouse in the neighbourhood",
        "Butter",
        "Cheese",
        "Apples",
    ]
    for name in names:
        create_item(shopping_list, name=name, quantity="1")
    page = authenticated_page
    page.set_viewport_size({"width": width, "height": 900})
    page.goto(f"{live_server.url}/")

    card = page.locator(".home-today-list")
    items = card.locator(".home-list-preview li")
    expect(items).to_have_count(5)
    expect(card.get_by_text("+ 2 more", exact=True)).to_be_visible()
    expect(card.get_by_role("link", name="Go shopping")).to_be_visible()
    card_box = card.bounding_box()
    for index in range(5):
        item = items.nth(index)
        expect(item).to_contain_text(names[index])
        box = item.bounding_box()
        assert card_box["y"] <= box["y"] and box["y"] + box["height"] <= card_box["y"] + card_box["height"]
    clipped = card.evaluate(
        "card => [card, ...card.querySelectorAll('.card-body, .home-list-preview, li')]"
        ".filter(element => element.scrollHeight > element.clientHeight + 1 || element.scrollWidth > element.clientWidth + 1)"
        ".map(element => element.className || element.tagName)"
    )
    assert clipped == []
