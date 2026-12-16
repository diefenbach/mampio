"""Browser test of sharing a recipe: create the public link, open it signed out, stop sharing."""

import re

import pytest
from playwright.sync_api import expect

from mampio.models import Recipe
from mampio.services import create_recipe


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
