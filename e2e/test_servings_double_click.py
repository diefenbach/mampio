"""Browser test: a fast double click on the servings buttons counts both clicks."""

import pytest
from playwright.sync_api import expect

from mampio.services import create_recipe


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize(
    ("button", "expected_servings", "expected_quantity"),
    [("More servings", "6", "600 g"), ("Fewer servings", "2", "200 g")],
)
def test_double_click_on_a_servings_button_changes_the_servings_by_two(
    authenticated_page, user, live_server, button, expected_servings, expected_quantity
):
    recipe = create_recipe(user, title="Curry", servings=4, ingredients=[{"name": "Tofu", "quantity": "400 g"}])
    page = authenticated_page
    page.goto(f"{live_server.url}/recipes/{recipe.pk}/")
    control = page.get_by_role("group", name="Servings", exact=True)

    control.get_by_role("link", name=button, exact=True).dblclick()

    expect(control.locator(".servings-count")).to_have_text(expected_servings)
    expect(page.locator("#ingredients")).to_contain_text(expected_quantity)
    expect(page).to_have_url(f"{live_server.url}/recipes/{recipe.pk}/?servings={expected_servings}")
