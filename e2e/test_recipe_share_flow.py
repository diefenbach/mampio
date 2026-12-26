"""Browser test of sharing a recipe: create the public link, open it signed out, stop sharing."""

import re

import pytest
from playwright.sync_api import expect

from mampio.models import Recipe
from mampio.services import create_recipe, generate_recipe_image


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
def test_share_a_recipe_open_it_signed_out_and_stop_sharing(authenticated_page, browser, user, live_server):
    recipe = create_recipe(
        user, title="Lentil soup", ingredients=[{"name": "Red lentils", "quantity": "200 g"}], steps=[{"text": "Simmer"}]
    )
    page = authenticated_page
    page.goto(f"{live_server.url}/recipes/{recipe.pk}/")

    page.get_by_role("button", name="Share recipe").click()
    dialog = page.get_by_role("dialog", name="Share recipe")
    dialog.get_by_role("button", name="Create link").click()
    link = dialog.get_by_role("textbox", name="Public link")
    expect(link).to_have_value(re.compile(rf"^{re.escape(live_server.url)}/r/[A-Za-z0-9_-]{{22,}}/$"))
    expect(dialog.get_by_role("link", name="Share on WhatsApp")).to_have_attribute("href", re.compile(r"^https://wa\.me/\?text="))
    public_url = link.input_value()
    assert Recipe.objects.get(pk=recipe.pk).share_token in public_url

    visitor = browser.new_context()
    try:
        public = visitor.new_page()
        public.goto(public_url)
        expect(public.get_by_role("heading", name="Lentil soup")).to_be_visible()
        expect(public.get_by_text("Red lentils")).to_be_visible()
        expect(public.get_by_text("Simmer")).to_be_visible()
        expect(public.get_by_role("heading", name="Cook with Mampio")).to_be_visible()
        expect(public.get_by_text(user.email)).to_have_count(0)

        dialog.get_by_role("button", name="Stop sharing").click()
        expect(dialog.get_by_role("button", name="Create link")).to_be_visible()

        response = public.goto(public_url)
        assert response is not None and response.status == 404
    finally:
        visitor.close()
    assert Recipe.objects.get(pk=recipe.pk).share_token is None


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
def test_leave_the_generated_picture_out_and_put_it_back(authenticated_page, browser, user, live_server, gemini):
    recipe = generate_recipe_image(user, create_recipe(user, title="Lentil soup").pk)
    page = authenticated_page
    page.goto(f"{live_server.url}/recipes/{recipe.pk}/")
    page.get_by_role("button", name="Share recipe").click()
    dialog = page.get_by_role("dialog", name="Share recipe")
    box = dialog.get_by_role("checkbox", name="Share with the picture")
    expect(box).to_be_checked()
    expect(dialog.get_by_text("generated with AI (Google Gemini)")).to_be_visible()

    dialog.get_by_role("button", name="Create link").click()
    link = dialog.get_by_role("textbox", name="Public link")
    public_url = link.input_value()

    visitor = browser.new_context()
    try:
        public = visitor.new_page()
        for shown in (False, True):
            with page.expect_response(re.compile(r"/share/$")):
                box.click()
            expect(box).to_be_checked(checked=shown)
            expect(box).to_be_focused()
            expect(link).to_have_value(public_url)
            public.goto(public_url)
            expect(public.get_by_text("AI-generated")).to_have_count(int(shown))
            expect(public.locator(f'img[src*="{recipe.image.name}"]')).to_have_count(int(shown))
    finally:
        visitor.close()


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
def test_the_box_goes_back_when_the_change_is_not_saved(authenticated_page, user, live_server, gemini):
    """Otherwise the dialog would say that the picture is left out while everyone still sees it."""
    recipe = generate_recipe_image(user, create_recipe(user, title="Lentil soup").pk)
    page = authenticated_page
    page.goto(f"{live_server.url}/recipes/{recipe.pk}/")
    page.get_by_role("button", name="Share recipe").click()
    dialog = page.get_by_role("dialog", name="Share recipe")
    dialog.get_by_role("button", name="Create link").click()
    expect(dialog.get_by_role("textbox", name="Public link")).to_be_visible()
    page.route("**/share/", lambda route: route.abort())

    with page.expect_event("requestfailed"):
        dialog.get_by_role("checkbox", name="Share with the picture").click()

    expect(dialog.get_by_role("checkbox", name="Share with the picture")).to_be_checked()
