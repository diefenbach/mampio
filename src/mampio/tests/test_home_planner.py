"""The home page: today's meals and shopping list, the strip of this week's days, the user's data only."""

from datetime import date, timedelta

import pytest
from django.urls import reverse

from mampio.models import MealPlanEntry, Recipe
from mampio.services import create_item, create_shopping_list
from mampio.tests.language import browser_language

TODAY = date(2027, 1, 1)  # A Friday; its week starts on Monday, 2026-12-28.
MONDAY = date(2026, 12, 28)
PLANNER = reverse("mampio:planner")


@pytest.fixture(autouse=True)
def today(mocker):
    mocker.patch("mampio.views.timezone.localdate", return_value=TODAY)


def _section(content: str, title_id: str) -> str:
    return content.split(f'aria-labelledby="{title_id}"')[1].split("</section>")[0]


def _home(client) -> str:
    response = client.get(reverse("mampio:home"))
    assert response.status_code == 200
    return response.content.decode()


@pytest.mark.django_db
def test_today_shows_the_planned_meals_and_links_empty_ones_to_the_planner(client, user, other_user):
    porridge = Recipe.objects.create(user=user, title="Porridge", image_url="https://example.com/porridge.jpg")
    soup = Recipe.objects.create(user=user, title="Soup")
    private = Recipe.objects.create(user=other_user, title="Private lunch")
    MealPlanEntry.objects.create(user=user, date=TODAY, meal="breakfast", recipe=porridge)
    MealPlanEntry.objects.create(user=user, date=TODAY, meal="dinner", recipe=soup)
    MealPlanEntry.objects.create(user=user, date=TODAY + timedelta(days=1), meal="lunch", recipe=soup)
    MealPlanEntry.objects.create(user=other_user, date=TODAY, meal="lunch", recipe=private)
    client.force_login(user)

    today = _section(_home(client), "home-today-title")

    assert "Friday" in today
    assert f'href="{reverse("mampio:recipe-detail", args=[porridge.pk])}"' in today
    assert f'href="{reverse("mampio:recipe-detail", args=[soup.pk])}"' in today
    assert today.index("Porridge") < today.index("Soup")
    assert "Private lunch" not in today
    assert f'href="{PLANNER}?week={MONDAY.isoformat()}#meal-{TODAY.isoformat()}-lunch"' in today
    assert f"#meal-{TODAY.isoformat()}-breakfast" not in today
    # Only stored images are shown; a bare image URL is never loaded from the foreign server.
    assert "https://example.com/porridge.jpg" not in today
    assert "mampio/recipe-placeholder.svg" in today


@pytest.mark.django_db
def test_today_shows_the_progress_and_open_items_of_todays_list(client, user, other_user):
    shopping_list = create_shopping_list(user, title="Market", date=TODAY)
    create_item(shopping_list, name="Milk", checked=True)
    create_item(shopping_list, name="Bread", quantity="1")
    create_item(shopping_list, name="Eggs", quantity="6")
    create_shopping_list(user, title="Yesterday", date=TODAY - timedelta(days=1))
    create_shopping_list(other_user, title="Private today", date=TODAY)
    client.force_login(user)

    today = _section(_home(client), "home-today-title")

    assert "Market" in today
    assert "1 of 3 done" in today
    assert 'aria-valuenow="1"' in today
    assert "Bread" in today
    assert "Eggs" in today
    assert "Milk" not in today
    assert f'href="{reverse("mampio:detail", args=[shopping_list.pk])}"' in today
    assert "Yesterday" not in today
    assert "Private today" not in today


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("open_count", "checked_count", "more"),
    [(8, 2, "+ 3 more"), (6, 0, "+ 1 more"), (5, 3, None), (4, 0, None)],
)
def test_today_previews_five_open_items_and_counts_the_other_open_ones(
    client, user, open_count, checked_count, more
):
    """The card shows up to five open items in full and counts the rest.

    Checked items are neither shown nor counted; with no open item left over there is no count line.
    """
    shopping_list = create_shopping_list(user, title="Market", date=TODAY)
    for number in range(checked_count):
        create_item(shopping_list, name=f"Done {number}", checked=True)
    for number in range(open_count):
        create_item(shopping_list, name=f"Open {number}")
    client.force_login(user)

    today = _section(_home(client), "home-today-title")

    for number in range(min(open_count, 5)):
        assert f"Open {number}" in today
    assert "Open 5" not in today
    assert "Done 0" not in today
    if more:
        assert more in today
    else:
        assert "more</p>" not in today


@pytest.mark.django_db
@pytest.mark.parametrize(("open_count", "more"), [(6, "+ 1 weiterer"), (7, "+ 2 weitere")])
def test_today_counts_the_other_open_items_in_german(client, user, open_count, more):
    shopping_list = create_shopping_list(user, title="Markt", date=TODAY)
    for number in range(open_count):
        create_item(shopping_list, name=f"Offen {number}")
    client.force_login(user)
    with browser_language(client, "de"):
        today = _section(_home(client), "home-today-title")

    assert more in today


@pytest.mark.django_db
def test_today_offers_to_create_a_list_when_there_is_none(client, user, other_user):
    create_shopping_list(other_user, title="Private today", date=TODAY)
    client.force_login(user)

    today = _section(_home(client), "home-today-title")

    assert "No shopping list for today." in today
    assert f'href="{reverse("mampio:create")}"' in today
    assert "Private today" not in today


@pytest.mark.django_db
def test_today_shows_the_newest_of_several_lists_dated_today(client, user):
    create_shopping_list(user, title="Morning list", date=TODAY)
    newest = create_shopping_list(user, title="Evening list", date=TODAY, position=99)
    client.force_login(user)

    today = _section(_home(client), "home-today-title")

    assert "Evening list" in today
    assert f'href="{reverse("mampio:detail", args=[newest.pk])}"' in today
    assert "Morning list" not in today


@pytest.mark.django_db
def test_todays_list_is_not_repeated_among_the_newest_lists(client, user):
    create_shopping_list(user, title="Older list", date=TODAY - timedelta(days=3))
    create_shopping_list(user, title="Market", date=TODAY)
    client.force_login(user)

    lists = _section(_home(client), "home-lists-title")

    assert "Older list" in lists
    assert "Market" not in lists


@pytest.mark.django_db
def test_week_strip_shows_planned_meals_per_day_and_links_each_day(client, user, other_user):
    porridge = Recipe.objects.create(user=user, title="Porridge")
    soup = Recipe.objects.create(user=user, title="Soup")
    private = Recipe.objects.create(user=other_user, title="Private dinner")
    MealPlanEntry.objects.create(user=user, date=MONDAY, meal="dinner", recipe=soup)
    MealPlanEntry.objects.create(user=user, date=MONDAY, meal="breakfast", recipe=porridge)
    MealPlanEntry.objects.create(user=user, date=MONDAY - timedelta(days=1), meal="dinner", recipe=soup)
    MealPlanEntry.objects.create(user=user, date=MONDAY + timedelta(days=7), meal="dinner", recipe=soup)
    MealPlanEntry.objects.create(user=other_user, date=MONDAY + timedelta(days=2), meal="dinner", recipe=private)
    client.force_login(user)

    week = _section(_home(client), "home-week-title")

    assert week.count('<a class="home-week-day') == 7
    for offset in range(7):
        day = (MONDAY + timedelta(days=offset)).isoformat()
        assert f'href="{PLANNER}?week={MONDAY.isoformat()}#day-{day}"' in week
    assert week.index('alt="Breakfast: Porridge"') < week.index('alt="Dinner: Soup"')
    assert week.count("Soup") == 2  # alt and title of Monday's thumbnail only
    assert "Private dinner" not in week
    today_tile = week.split('aria-current="date"')[0].rsplit("<a ", 1)[1]
    assert f"#day-{TODAY.isoformat()}" in today_tile
    assert f'href="{PLANNER}?week={(MONDAY + timedelta(days=7)).isoformat()}"' in week


@pytest.mark.django_db
def test_an_empty_week_invites_to_plan_it(client, user, other_user):
    private = Recipe.objects.create(user=other_user, title="Private dinner")
    MealPlanEntry.objects.create(user=other_user, date=MONDAY, meal="dinner", recipe=private)
    client.force_login(user)

    week = _section(_home(client), "home-week-title")

    assert "home-week-strip" not in week
    assert "Plan your week" in week
    assert f'href="{PLANNER}"' in week


@pytest.mark.django_db
def test_home_today_and_week_are_translated(client, user):
    client.force_login(user)
    with browser_language(client, "de"):
        content = _home(client)

    today = _section(content, "home-today-title")
    assert "Heute" in today
    assert "Frühstück" in today
    assert "Mittagessen" in today
    assert "Abendessen" in today
    assert "Für heute gibt es noch keine Einkaufsliste." in today
    week = _section(content, "home-week-title")
    assert "Diese Woche" in week
    assert "Woche planen" in week
