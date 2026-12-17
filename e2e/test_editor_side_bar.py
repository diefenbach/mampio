"""Browser tests of the editor actions: the side bar beside every editor from 992 px, the change
pill below that, and the change state they share (Save quiet until a change, Discard resets in place, leaving asks
only with changes).
"""

import re

import pytest
from playwright.sync_api import Page, expect

from mampio.models import Article, ShoppingList
from mampio.services import create_recipe

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]

WIDE, PHONE = 1440, 390


def setup_editor(kind, user):
    """Create what the editor `kind` edits; return its path, the field to change, and the save button's name."""
    shopping_list = ShoppingList.objects.create(user=user, title="Market")
    if kind == "articles":
        Article.objects.create(user=user, name="Bread")
        return f"/articles/?list={shopping_list.pk}", ("Article", "Bread"), "Save"
    if kind == "departments":
        return f"/departments/?list={shopping_list.pk}", ("Department", None), "Save"
    if kind == "recipe":
        recipe = create_recipe(user, title="Soup")
        return f"/recipes/{recipe.pk}/edit/", ("Title", "Soup"), "Save"
    if kind == "list":
        return f"/lists/{shopping_list.pk}/edit/", ("Title", "Market"), "Save"
    if kind == "new-recipe":
        return "/recipes/new/", ("Title", ""), "Create"
    return "/lists/new/", ("Title", None), "Create"


EDITORS = ["articles", "departments", "recipe", "list", "new-recipe", "new-list"]


def change_field(page: Page, label: str):
    """The first field with `label`, the first row's for the row editors."""
    return page.get_by_label(label, exact=True).first


def open_editor(page: Page, live_server, user, kind, width):
    path, (label, value), save = setup_editor(kind, user)
    page.set_viewport_size({"width": width, "height": 844})
    page.goto(live_server.url + path)
    field = change_field(page, label)
    original = field.input_value() if value is None else value
    expect(field).to_have_value(original)
    return path, field, original, save


def collect_dialogs(page: Page):
    dialogs = []

    def handle(dialog):
        # Stay on the page for a confirm; let a reload go on (a dismissed beforeunload would block it).
        dialogs.append(dialog.type)
        if dialog.type == "beforeunload":
            dialog.accept()
        else:
            dialog.dismiss()

    page.on("dialog", handle)
    return dialogs


@pytest.mark.parametrize("kind", EDITORS)
def test_side_bar_saves_only_after_a_change_and_discards_in_place(authenticated_page, user, live_server, kind):
    page = authenticated_page
    path, field, original, save_name = open_editor(page, live_server, user, kind, WIDE)
    side = page.locator(".editor-side-actions")
    expect(side).to_be_visible()
    # The side bar is its own column right of the editor.
    form_box = page.locator("main form").first.bounding_box()
    assert side.bounding_box()["x"] >= form_box["x"] + form_box["width"]
    save = side.get_by_role("button", name=save_name, exact=True)
    expect(save).to_be_disabled()
    # Unchanged, nothing in the action area leaves the page: no Cancel, no Discard.
    expect(side.get_by_role("link")).to_have_count(0)
    # The static buttons give way to the side bar.
    expect(page.locator(".editor-static-actions:visible, #editor-actions:visible")).to_have_count(0)

    field.fill("Changed")
    expect(save).to_be_enabled()
    discard = side.get_by_role("link", name="Discard", exact=True)
    expect(discard).to_be_visible()
    discard.click()
    expect(page).to_have_url(live_server.url + path)
    expect(change_field(page, field_label(kind))).to_have_value(original)
    expect(page.locator(".editor-side-actions").get_by_role("button", name=save_name, exact=True)).to_be_disabled()
    expect(page.locator(".editor-side-actions").get_by_role("link")).to_have_count(0)


def field_label(kind):
    return {"articles": "Article", "departments": "Department"}.get(kind, "Title")


@pytest.mark.parametrize("kind", EDITORS)
def test_change_pill_slides_in_below_992_px_and_discards_in_place(authenticated_page, user, live_server, kind):
    page = authenticated_page
    path, field, original, save_name = open_editor(page, live_server, user, kind, PHONE)
    pill = page.locator(".editor-change-pill")
    expect(page.locator(".editor-side-actions")).to_be_hidden()
    expect(pill).to_be_hidden()
    expect(page.locator(".editor-static-actions:visible, #editor-actions:visible")).to_have_count(0)
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")

    field.fill("Changed")
    expect(pill).to_be_visible()
    expect(pill).to_have_css("transform", "none")
    box = pill.bounding_box()
    assert abs(box["y"] + box["height"] - 844) <= 1 and box["width"] >= PHONE - 1
    expect(pill.get_by_role("button", name=save_name, exact=True)).to_be_enabled()
    pill.get_by_role("button", name="Discard", exact=True).click()
    expect(page).to_have_url(live_server.url + path)
    expect(change_field(page, field_label(kind))).to_have_value(original)
    expect(page.locator(".editor-change-pill")).to_be_hidden()


@pytest.mark.parametrize("width", [WIDE, PHONE])
def test_saving_from_the_side_bar_or_pill_saves_the_list(authenticated_page, user, live_server, width):
    shopping_list = ShoppingList.objects.create(user=user, title="Market")
    page = authenticated_page
    page.set_viewport_size({"width": width, "height": 844})
    page.goto(f"{live_server.url}/lists/{shopping_list.pk}/edit/")
    page.get_by_label("Title", exact=True).fill("Weekly market")
    area = page.locator(".editor-side-actions" if width == WIDE else ".editor-change-pill")
    area.get_by_role("button", name="Save", exact=True).click()
    expect(page).to_have_url(f"{live_server.url}/lists/{shopping_list.pk}/")
    expect(page.get_by_role("heading", name="Weekly market", exact=True)).to_be_visible()
    shopping_list.refresh_from_db()
    assert shopping_list.title == "Weekly market"


@pytest.mark.parametrize("width", [WIDE, PHONE])
def test_create_pages_create_from_the_side_bar_or_pill_without_asking(authenticated_page, user, live_server, width):
    page = authenticated_page
    dialogs = collect_dialogs(page)
    page.set_viewport_size({"width": width, "height": 844})
    page.goto(f"{live_server.url}/lists/new/")
    page.get_by_label("Title", exact=True).fill("Party")
    area = page.locator(".editor-side-actions" if width == WIDE else ".editor-change-pill")
    area.get_by_role("button", name="Create", exact=True).click()
    expect(page.get_by_role("heading", name="Party", exact=True)).to_be_visible()
    assert user.shopping_lists.filter(title="Party").exists()
    assert dialogs == []


@pytest.mark.parametrize("kind", ["recipe", "new-list"])
def test_back_link_asks_only_with_changes(authenticated_page, user, live_server, kind):
    page = authenticated_page
    dialogs = collect_dialogs(page)
    path, field, _, _ = open_editor(page, live_server, user, kind, WIDE)
    back = page.locator(".list-back-button")

    field.fill("Changed")
    back.click()
    expect(page).to_have_url(live_server.url + path)
    expect(field).to_have_value("Changed")
    assert dialogs == ["confirm"]

    page.locator(".editor-side-actions").get_by_role("link", name="Discard", exact=True).click()
    expect(page.locator(".editor-side-actions").get_by_role("link")).to_have_count(0)
    page.locator(".list-back-button").click()
    expect(page).not_to_have_url(live_server.url + path)
    assert dialogs == ["confirm"]


@pytest.mark.parametrize("kind", ["list", "new-recipe"])
def test_reload_asks_only_with_changes(authenticated_page, user, live_server, kind):
    page = authenticated_page
    dialogs = collect_dialogs(page)
    path, field, _, _ = open_editor(page, live_server, user, kind, WIDE)
    field.click()
    page.reload()
    assert dialogs == []

    change_field(page, "Title").fill("Changed")
    page.reload()
    assert dialogs == ["beforeunload"]


@pytest.mark.parametrize("kind", ["recipe", "list"])
def test_editor_delete_sits_in_the_side_bar_and_below_the_editor_on_phones(
    authenticated_page, user, live_server, kind
):
    obj = create_recipe(user, title="Soup") if kind == "recipe" else ShoppingList.objects.create(user=user, title="Market")
    label = "Delete recipe" if kind == "recipe" else "Delete list"
    page = authenticated_page
    for width in [WIDE, PHONE]:
        page.set_viewport_size({"width": width, "height": 844})
        page.goto(f"{live_server.url}/{kind}s/{obj.pk}/edit/")
        delete = page.get_by_role("button", name=label, exact=True).locator("visible=true")
        expect(delete).to_have_count(1)
        area = ".editor-side-actions" if width == WIDE else ".editor-delete-below"
        assert delete.evaluate("(button, area) => button.closest(area) !== null", area)
    delete.click()
    page.locator(".modal.show").get_by_role("button", name="Delete permanently", exact=True).click()
    expect(page).not_to_have_url(re.compile(r"/edit/$"))
    assert not type(obj).objects.filter(pk=obj.pk).exists()


@pytest.mark.parametrize("width", [WIDE, PHONE])
def test_without_javascript_the_editors_keep_plain_save_and_cancel(browser, live_server, user, width):
    context = browser.new_context(java_script_enabled=False, viewport={"width": width, "height": 844})
    page = context.new_page()
    page.goto(f"{live_server.url}/accounts/login/")
    page.get_by_label("Email").fill(user.email)
    page.get_by_label("Password").fill("test-password")
    page.get_by_role("button", name="Sign in", exact=True).click()
    page.goto(f"{live_server.url}/lists/new/")
    expect(page.locator(".editor-change-pill")).to_be_hidden()
    area = page.locator(".editor-side-actions" if width == WIDE else ".editor-static-actions")
    expect(area.get_by_role("link", name="Cancel", exact=True)).to_be_visible()
    page.get_by_label("Title", exact=True).fill("Plain")
    area.get_by_role("button", name="Create", exact=True).click()
    expect(page.get_by_role("heading", name="Plain", exact=True)).to_be_visible()
    assert user.shopping_lists.filter(title="Plain").exists()
    context.close()
