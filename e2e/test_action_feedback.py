"""Browser tests that a failed action tells the user: loads, saves, servings and warnings."""

import pytest
from playwright.sync_api import expect

from editor_page import discard_button, save_button
from mampio.models import ShoppingItem, ShoppingList
from mampio.services import create_recipe

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]

SAVE_FAILED = "Your changes could not be saved. Please try again."
LOAD_FAILED = "This could not be loaded. Please try again."


def fail(route, failure):
    if failure == "offline":
        route.abort()
    else:
        route.fulfill(status=failure, body="Failed")


@pytest.mark.parametrize("failure", [500, "offline"])
def test_an_editor_that_does_not_open_says_so_until_a_retry_works(authenticated_page, user, live_server, failure):
    shopping_list = ShoppingList.objects.create(user=user, title="Market")
    page = authenticated_page
    page.goto(f"{live_server.url}/lists/{shopping_list.pk}/")
    page.route("**/edit/", lambda route: fail(route, failure))
    edit = page.get_by_role("link", name="Edit list", exact=True)

    edit.click()

    expect(page.get_by_role("alert")).to_contain_text(LOAD_FAILED)
    page.unroute("**/edit/")
    edit.click()
    expect(page.get_by_label("Title", exact=True)).to_have_value("Market")
    expect(page.get_by_role("alert")).to_have_count(0)


def test_a_failed_discard_says_so_and_keeps_the_draft(authenticated_page, user, live_server):
    shopping_list = ShoppingList.objects.create(user=user, title="Market")
    page = authenticated_page
    page.goto(f"{live_server.url}/lists/{shopping_list.pk}/edit/")
    page.get_by_label("Title", exact=True).fill("Draft")
    page.route(f"**/lists/{shopping_list.pk}/**", lambda route: route.abort())

    discard_button(page).click()

    expect(page.get_by_role("alert")).to_contain_text(LOAD_FAILED)
    expect(page.get_by_label("Title", exact=True)).to_have_value("Draft")


def test_a_failed_save_far_down_the_page_is_seen_and_can_be_dismissed(authenticated_page, user, live_server):
    shopping_list = ShoppingList.objects.create(user=user, title="Market")
    ShoppingItem.objects.bulk_create(
        ShoppingItem(shopping_list=shopping_list, name=f"Item {number}", position=number) for number in range(60)
    )
    page = authenticated_page
    page.goto(f"{live_server.url}/lists/{shopping_list.pk}/edit/")
    page.route("**/edit/", lambda route: route.abort())
    page.locator("#list-editor-form input").last.scroll_into_view_if_needed()
    page.evaluate("window.scrollTo(0, document.body.scrollHeight)")

    page.locator("#list-editor-form").evaluate("form => form.requestSubmit()")

    alert = page.get_by_role("alert")
    expect(alert).to_contain_text(SAVE_FAILED)
    assert page.evaluate("window.scrollY") > 500
    expect(alert).to_be_in_viewport(ratio=1)
    alert.get_by_role("button", name="Close").click()
    expect(alert).to_have_count(0)
    page.locator("#list-editor-form").evaluate("form => form.requestSubmit()")
    expect(alert).to_be_in_viewport(ratio=1)


def test_a_failed_save_stays_visible_when_another_action_succeeds(authenticated_page, user, live_server):
    recipe = create_recipe(user, title="Curry", servings=4)
    page = authenticated_page
    page.goto(f"{live_server.url}/recipes/{recipe.pk}/")
    page.route("**/share/", lambda route: route.abort())
    page.get_by_role("button", name="Share recipe").click()
    dialog = page.get_by_role("dialog", name="Share recipe")
    dialog.get_by_role("button", name="Create link").click()
    alert = page.get_by_role("alert")
    expect(alert).to_contain_text(SAVE_FAILED)
    # The dialog and its backdrop must not cover the message.
    assert alert.evaluate(
        "node => { const box = node.getBoundingClientRect();"
        " return node.contains(document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2)); }"
    )
    dialog.get_by_role("button", name="Close").click()
    expect(dialog).to_be_hidden()

    page.get_by_role("link", name="More servings").click()

    expect(page.locator(".servings-count")).to_have_text("5")
    expect(alert).to_contain_text(SAVE_FAILED)


def test_a_failed_live_search_stays_quiet(authenticated_page, user, live_server):
    create_recipe(user, title="Curry")
    page = authenticated_page
    page.goto(f"{live_server.url}/recipes/")
    page.route("**/recipes/?q=*", lambda route: route.abort())

    with page.expect_event("requestfailed"):
        page.locator("#recipe-search").press_sequentially("cu")

    page.wait_for_timeout(200)
    expect(page.get_by_role("alert")).to_have_count(0)


@pytest.mark.parametrize("failure", [500, "offline"])
def test_failed_servings_request_does_not_count(authenticated_page, user, live_server, failure):
    recipe = create_recipe(user, title="Curry", servings=4, ingredients=[{"name": "Tofu", "quantity": "400 g"}])
    page = authenticated_page
    page.goto(f"{live_server.url}/recipes/{recipe.pk}/")
    page.route("**/?servings=*", lambda route: fail(route, failure))
    more = page.get_by_role("link", name="More servings", exact=True)
    more.click()
    expect(page.get_by_role("alert")).to_contain_text(LOAD_FAILED)
    expect(page.locator(".servings-count")).to_have_text("4")
    page.unroute("**/?servings=*")

    more.click()

    expect(page.locator(".servings-count")).to_have_text("5")
    expect(page.locator("#ingredients")).to_contain_text("500 g")
    expect(page.get_by_role("alert")).to_have_count(0)


def test_a_warning_stays_until_dismissed_while_the_success_message_goes(authenticated_page, live_server):
    page = authenticated_page
    page.goto(f"{live_server.url}/recipes/new/")
    page.get_by_label("Title", exact=True).fill("Soup")
    page.get_by_label("or paste an image URL").fill("https://example.com/soup.jpg")
    save_button(page, "Create").click()
    warning = page.get_by_role("alert").filter(has_text="The image could not be downloaded")
    success = page.get_by_role("alert").filter(has_text="Recipe created.")
    expect(warning).to_be_visible()

    expect(success).to_have_count(0, timeout=6000)

    expect(warning).to_be_visible()
    page.set_viewport_size({"width": 1280, "height": 400})
    page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
    expect(warning).to_be_in_viewport(ratio=1)
    warning.get_by_role("button", name="Close").click()
    expect(warning).to_have_count(0)
