"""Browser test of changing the servings on a recipe page and adding the scaled ingredients to a list."""

import pytest
from playwright.sync_api import expect

from mampio.models import ShoppingList
from mampio.services import create_recipe


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
def test_servings_scale_the_ingredients_and_the_shopping_list(authenticated_page, user, live_server):
    recipe = create_recipe(
        user,
        title="Curry",
        servings=2,
        ingredients=[{"name": "Tofu", "quantity": "200 g"}, {"name": "Salz", "quantity": "½ TL"}],
    )
    page = authenticated_page
    page.goto(f"{live_server.url}/recipes/{recipe.pk}/")
    ingredients = page.locator("#ingredients")
    control = page.get_by_role("group", name="Servings", exact=True)
    expect(control.locator(".servings-count")).to_have_text("2")
    expect(ingredients).to_contain_text("200 g")

    control.get_by_role("link", name="More servings", exact=True).click()
    # Wait for the swap: a second click on the old link would ask for ?servings=3 again.
    expect(control.locator(".servings-count")).to_have_text("3")
    control.get_by_role("link", name="More servings", exact=True).click()
    expect(control.locator(".servings-count")).to_have_text("4")
    expect(ingredients).to_contain_text("400 g")
    expect(ingredients).to_contain_text("1 TL")
    expect(page).to_have_url(f"{live_server.url}/recipes/{recipe.pk}/?servings=4")

    control.get_by_role("link", name="Fewer servings", exact=True).click()
    expect(control.locator(".servings-count")).to_have_text("3")
    expect(ingredients).to_contain_text("300 g")

    page.get_by_role("button", name="Add to a shopping list", exact=True).first.click()
    modal = page.get_by_role("dialog", name="Add to a shopping list", exact=True)
    modal.get_by_label("New list", exact=True).fill("Einkauf")
    modal.get_by_role("button", name="Add to list", exact=True).click()
    expect(page.get_by_role("heading", name="Einkauf")).to_be_visible()
    items = {item.name: item.quantity for item in ShoppingList.objects.get(user=user, title="Einkauf").items.all()}
    assert items == {"Tofu": "300 g", "Salz": "¾ TL"}

    page.go_back()
    # Under load go_back() can return before the traversal has left the list; reloading then reloads the list.
    page.wait_for_url(f"{live_server.url}/recipes/{recipe.pk}/?servings=3")
    page.reload()
    expect(page.get_by_role("group", name="Servings", exact=True).locator(".servings-count")).to_have_text("3")
