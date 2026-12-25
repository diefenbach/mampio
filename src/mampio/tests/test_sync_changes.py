"""The app's change feed GET /api/v1/sync/changes/ (docs/sync.md): a full first sync, then only the records changed
since the cursor, every way a record can change, and tombstones for deletions."""

import datetime
import json

import pytest
from django.utils import timezone

from accounts.models import DeviceToken
from mampio.models import (
    Article,
    Department,
    MealPlanEntry,
    Recipe,
    ShoppingItem,
    ShoppingList,
    Tombstone,
)
from mampio.services import (
    create_item,
    create_recipe,
    create_shopping_list,
    delete_account,
    remember_article,
    save_departments,
    set_meal_plan_recipe,
)

pytestmark = pytest.mark.django_db

URL = "/api/v1/sync/changes/"
DAY = datetime.date(2026, 12, 19)
SYNCED_MODELS = (ShoppingList, ShoppingItem, Department, Article, Recipe, MealPlanEntry)


@pytest.fixture
def token(user):
    return DeviceToken.issue(user, "iPhone")


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def changes(client, token: str, since: str | None = None):
    response = client.get(URL, {"since": since} if since is not None else {}, headers=auth(token))
    assert response.status_code == 200, response.content
    return response.json()


def ids(feed: dict, kind: str) -> set[int]:
    return {record["id"] for record in feed[kind]}


def deleted(feed: dict) -> set[tuple[str, int]]:
    return {(record["type"], record["id"]) for record in feed["deleted"]}


def age_everything(hours: int = 1) -> None:
    """Pretend every record was last changed an hour ago, so a sync now sees nothing new."""
    past = timezone.now() - datetime.timedelta(hours=hours)
    for model in SYNCED_MODELS:
        model.objects.update(updated_at=past)
    Tombstone.objects.update(deleted_at=past)


def nothing_changed(feed: dict) -> bool:
    kinds = ("shopping_lists", "shopping_items", "departments", "articles", "recipes", "meal_plan_entries", "deleted")
    return all(feed[kind] == [] for kind in kinds)


@pytest.fixture
def account(user, other_user):
    """One of every synced record for the user, and some for another user."""
    shopping_list = create_shopping_list(user, title="Saturday")
    milk = create_item(shopping_list, name="Milk", quantity="1 l", department="dairy")
    bread = create_item(shopping_list, name="Bread")
    recipe = create_recipe(user, title="Soup", ingredients=[{"name": "Carrot", "quantity": "2"}], steps=["Cook"])
    entry = set_meal_plan_recipe(user, DAY, recipe, MealPlanEntry.Meal.DINNER)
    remember_article(user, "Butter", "dairy")
    theirs = create_shopping_list(other_user, title="Theirs")
    create_item(theirs, name="Theirs")
    create_recipe(other_user, title="Their soup")
    return {"list": shopping_list, "milk": milk, "bread": bread, "recipe": recipe, "entry": entry}


def test_the_first_sync_returns_every_record_of_the_user_and_nothing_else(client, user, token, account):
    feed = changes(client, token)

    assert feed["full"] is True
    assert feed["deleted"] == []
    assert ids(feed, "shopping_lists") == {account["list"].pk}
    assert ids(feed, "shopping_items") == {account["milk"].pk, account["bread"].pk}
    assert ids(feed, "recipes") == {account["recipe"].pk}
    assert ids(feed, "meal_plan_entries") == {account["entry"].pk}
    assert ids(feed, "departments") == set(user.departments.values_list("pk", flat=True))
    assert ids(feed, "articles") == set(user.articles.values_list("pk", flat=True))


def test_records_have_the_shapes_of_the_contract(client, user, token, account):
    feed = changes(client, token)

    shopping_list = feed["shopping_lists"][0]
    assert shopping_list["title"] == "Saturday"
    assert "items" not in shopping_list
    milk = next(item for item in feed["shopping_items"] if item["name"] == "Milk")
    assert milk["list_id"] == account["list"].pk
    assert milk["department"] == "dairy"
    assert milk["quantity"] == "1 l"
    assert milk["checked"] is False
    assert {"position", "created_at", "updated_at"} <= milk.keys()
    recipe = feed["recipes"][0]
    assert [line["name"] for line in recipe["ingredients"]] == ["Carrot"]
    assert [line["text"] for line in recipe["steps"]] == ["Cook"]
    assert feed["meal_plan_entries"] == [{
        "id": account["entry"].pk, "date": "2026-12-19", "meal": "dinner", "recipe_id": account["recipe"].pk,
        "updated_at": account["entry"].updated_at.isoformat(),
    }]
    dairy = next(department for department in feed["departments"] if department["code"] == "dairy")
    assert {"id", "name", "label", "position", "updated_at"} <= dairy.keys()
    butter = next(article for article in feed["articles"] if article["name"] == "Butter")
    assert butter["department"] == "dairy"
    assert "updated_at" in butter


def test_a_sync_with_the_cursor_returns_only_what_changed(client, user, token, account):
    age_everything()
    cursor = changes(client, token)["cursor"]

    client.patch(f"/api/v1/shopping-items/{account['milk'].pk}/", json.dumps({"checked": True}),
                 content_type="application/json", headers=auth(token))
    feed = changes(client, token, cursor)

    assert feed["full"] is False
    assert [item["id"] for item in feed["shopping_items"]] == [account["milk"].pk]
    assert feed["shopping_items"][0]["checked"] is True
    assert feed["shopping_lists"] == [] and feed["recipes"] == [] and feed["deleted"] == []


def test_without_changes_the_next_sync_is_empty(client, user, token, account):
    age_everything()
    cursor = changes(client, token)["cursor"]

    feed = changes(client, token, cursor)

    assert nothing_changed(feed)


def test_a_change_saved_just_before_the_cursor_comes_again(client, user, token, account):
    """A write whose transaction committed after the previous sync read the data must not be lost."""
    age_everything()
    cursor = changes(client, token)["cursor"]
    late = datetime.datetime.fromisoformat(cursor) - datetime.timedelta(seconds=30)
    ShoppingItem.objects.filter(pk=account["bread"].pk).update(updated_at=late)

    feed = changes(client, token, cursor)

    assert ids(feed, "shopping_items") == {account["bread"].pk}


def test_deletions_come_as_tombstones(client, user, token, account, other_user):
    age_everything()
    cursor = changes(client, token)["cursor"]
    their_list = other_user.shopping_lists.get()

    client.delete(f"/api/v1/shopping-items/{account['milk'].pk}/", headers=auth(token))
    client.delete(f"/api/v1/recipes/{account['recipe'].pk}/", headers=auth(token))
    their_list.delete()
    feed = changes(client, token, cursor)

    assert deleted(feed) == {
        ("shopping_item", account["milk"].pk),
        ("recipe", account["recipe"].pk),
        ("meal_plan_entry", account["entry"].pk),
    }
    assert all(record["deleted_at"] for record in feed["deleted"])


def test_deleting_a_list_also_reports_its_items(client, user, token, account):
    age_everything()
    cursor = changes(client, token)["cursor"]

    client.delete(f"/api/v1/shopping-lists/{account['list'].pk}/", headers=auth(token))
    feed = changes(client, token, cursor)

    assert deleted(feed) == {
        ("shopping_list", account["list"].pk),
        ("shopping_item", account["milk"].pk),
        ("shopping_item", account["bread"].pk),
    }


def test_deleting_checked_items_reports_them(client, user, token, account):
    ShoppingItem.objects.filter(pk=account["bread"].pk).update(checked=True)
    age_everything()
    cursor = changes(client, token)["cursor"]

    client.post(f"/api/v1/shopping-lists/{account['list'].pk}/delete-completed/", headers=auth(token))
    feed = changes(client, token, cursor)

    assert deleted(feed) == {("shopping_item", account["bread"].pk)}


def test_clearing_a_meal_reports_the_entry(client, user, token, account):
    age_everything()
    cursor = changes(client, token)["cursor"]

    client.delete(f"/api/v1/meal-planner/{DAY.isoformat()}/?meal=dinner", headers=auth(token))
    feed = changes(client, token, cursor)

    assert deleted(feed) == {("meal_plan_entry", account["entry"].pk)}


def test_deleting_a_department_reports_it_and_the_items_and_articles_that_lose_it(client, user, token, account):
    dairy = user.departments.get(code="dairy")
    butter = user.articles.get(name="Butter")
    age_everything()
    cursor = changes(client, token)["cursor"]

    save_departments(user, [], [dairy.pk])
    feed = changes(client, token, cursor)

    assert deleted(feed) == {("department", dairy.pk)}
    assert ids(feed, "shopping_items") == {account["milk"].pk}
    assert feed["shopping_items"][0]["department"] == ""
    assert butter.pk in ids(feed, "articles")


def test_renaming_a_department_reports_it(client, user, token, account):
    dairy = user.departments.get(code="dairy")
    age_everything()
    cursor = changes(client, token)["cursor"]

    client.patch(f"/api/v1/departments/{dairy.pk}/", json.dumps({"name": "Milk products"}),
                 content_type="application/json", headers=auth(token))
    feed = changes(client, token, cursor)

    assert [department["name"] for department in feed["departments"]] == ["Milk products"]


def test_reordering_items_reports_the_moved_items(client, user, token, account):
    age_everything()
    cursor = changes(client, token)["cursor"]

    client.post(f"/api/v1/shopping-lists/{account['list'].pk}/reorder/",
                json.dumps({"item_ids": [account["bread"].pk, account["milk"].pk]}),
                content_type="application/json", headers=auth(token))
    feed = changes(client, token, cursor)

    positions = {item["id"]: item["position"] for item in feed["shopping_items"]}
    assert positions == {account["bread"].pk: 1, account["milk"].pk: 2}


def test_a_new_list_reports_the_lists_it_moved_down(client, user, token, account):
    age_everything()
    cursor = changes(client, token)["cursor"]

    created = client.post("/api/v1/shopping-lists/", json.dumps({"title": "Sunday"}),
                          content_type="application/json", headers=auth(token)).json()
    feed = changes(client, token, cursor)

    positions = {record["id"]: record["position"] for record in feed["shopping_lists"]}
    assert positions == {created["id"]: 1, account["list"].pk: 2}


def test_importing_lists_reports_the_lists_it_moved_down(client, user, token, account):
    age_everything()
    cursor = changes(client, token)["cursor"]

    client.post("/api/v1/shopping-lists/import_json/", json.dumps({"lists": [{"title": "Imported"}]}),
                content_type="application/json", headers=auth(token))
    feed = changes(client, token, cursor)

    assert account["list"].pk in ids(feed, "shopping_lists")


def test_reordering_lists_and_recipes_reports_them(client, user, token, account):
    other_recipe = create_recipe(user, title="Salad")
    age_everything()
    cursor = changes(client, token)["cursor"]

    client.post("/api/v1/recipes/reorder/", json.dumps({"recipe_ids": [account["recipe"].pk, other_recipe.pk]}),
                content_type="application/json", headers=auth(token))
    feed = changes(client, token, cursor)

    assert ids(feed, "recipes") == {account["recipe"].pk, other_recipe.pk}


@pytest.mark.parametrize("path, body", [
    ("reorder-steps", None),
    ("reorder-ingredients", None),
    ("favorite", {"is_favorite": True}),
])
def test_changing_a_recipes_parts_reports_the_whole_recipe(client, user, token, account, path, body):
    recipe = account["recipe"]
    recipe.steps.create(text="Serve", position=2)
    recipe.ingredients.create(name="Salt", position=2)
    age_everything()
    cursor = changes(client, token)["cursor"]
    if body is None:
        lines = recipe.steps if path == "reorder-steps" else recipe.ingredients
        body = {"line_ids": list(reversed(lines.values_list("pk", flat=True)))}

    response = client.post(f"/api/v1/recipes/{recipe.pk}/{path}/", json.dumps(body),
                           content_type="application/json", headers=auth(token))
    feed = changes(client, token, cursor)

    assert response.status_code == 200, response.content
    assert ids(feed, "recipes") == {recipe.pk}


def test_replacing_a_recipes_ingredients_reports_it(client, user, token, account):
    age_everything()
    cursor = changes(client, token)["cursor"]

    client.patch(f"/api/v1/recipes/{account['recipe'].pk}/", json.dumps({"ingredients": [{"name": "Leek"}]}),
                 content_type="application/json", headers=auth(token))
    feed = changes(client, token, cursor)

    assert [line["name"] for line in feed["recipes"][0]["ingredients"]] == ["Leek"]


def test_planning_a_meal_reports_the_entry(client, user, token, account):
    age_everything()
    cursor = changes(client, token)["cursor"]

    client.put(f"/api/v1/meal-planner/{DAY.isoformat()}/", json.dumps({"recipe_id": account["recipe"].pk,
                                                                       "meal": "lunch"}),
               content_type="application/json", headers=auth(token))
    feed = changes(client, token, cursor)

    assert [(entry["meal"], entry["recipe_id"]) for entry in feed["meal_plan_entries"]] == [
        ("lunch", account["recipe"].pk)
    ]


def test_deleting_the_account_leaves_no_tombstones(user, account):
    delete_account(user)

    assert not Tombstone.objects.exists()


def test_a_cursor_older_than_the_tombstones_answers_410(client, user, token, account, mocker):
    long_ago = timezone.now() - datetime.timedelta(days=91)
    mocker.patch("django.utils.timezone.now", return_value=long_ago)
    cursor = changes(client, token)["cursor"]
    mocker.stopall()

    response = client.get(URL, {"since": cursor}, headers=auth(token))

    assert response.status_code == 410
    assert response.json()["code"] == "cursor_expired"


def test_tombstones_older_than_90_days_are_removed(client, user, token, account):
    client.delete(f"/api/v1/shopping-items/{account['milk'].pk}/", headers=auth(token))
    client.delete(f"/api/v1/shopping-items/{account['bread'].pk}/", headers=auth(token))
    Tombstone.objects.filter(object_id=account["milk"].pk).update(
        deleted_at=timezone.now() - datetime.timedelta(days=91)
    )

    changes(client, token)

    assert list(Tombstone.objects.values_list("object_id", flat=True)) == [account["bread"].pk]


@pytest.mark.parametrize("since", ["", "yesterday", "2026-12-17T10:00:00", "9999-99-99T00:00:00+00:00"])
def test_a_malformed_cursor_answers_400(client, user, token, since):
    response = client.get(URL, {"since": since}, headers=auth(token))

    assert response.status_code == 400
    assert response.json()["code"] == "invalid_cursor"


def test_a_cursor_from_the_future_answers_400(client, user, token):
    future = (timezone.now() + datetime.timedelta(days=1)).isoformat()

    response = client.get(URL, {"since": future}, headers=auth(token))

    assert response.status_code == 400
    assert response.json()["code"] == "invalid_cursor"


def test_the_feed_needs_a_token(client, user):
    assert client.get(URL).status_code == 401


def test_the_personal_token_and_the_web_session_may_sync_too(client, user, account):
    client.force_login(user)

    assert client.get(URL).status_code == 200


# The conflict rule (docs/sync.md): field by field, the last write to arrive wins; deleting wins.


def test_two_devices_changing_different_fields_both_keep_their_change(client, user, token, account):
    web = DeviceToken.issue(user, "Browser")
    path = f"/api/v1/shopping-items/{account['milk'].pk}/"

    client.patch(path, json.dumps({"quantity": "2 l"}), content_type="application/json", headers=auth(web))
    client.patch(path, json.dumps({"checked": True}), content_type="application/json", headers=auth(token))

    account["milk"].refresh_from_db()
    assert (account["milk"].quantity, account["milk"].checked) == ("2 l", True)


def test_a_change_to_a_deleted_item_answers_404_and_changes_nothing(client, user, token, account):
    path = f"/api/v1/shopping-items/{account['milk'].pk}/"
    client.delete(path, headers=auth(token))

    response = client.patch(path, json.dumps({"checked": True}), content_type="application/json", headers=auth(token))

    assert response.status_code == 404
    assert response.json()["code"] == "not_found"
    assert not ShoppingItem.objects.filter(pk=account["milk"].pk).exists()
