"""Browser tests of the recipe image drop zone: choose, drop, remove, replace and clear an image.
"""

import base64
import io
import re

from PIL import Image
from playwright.sync_api import expect

from mampio.models import Recipe
from mampio.services import create_recipe


def png(color: str = "red") -> bytes:
    """A small PNG."""
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4), color).save(buffer, format="PNG")
    return buffer.getvalue()


def drop(page, data: bytes, name: str) -> bool:
    """Drag a file over the zone and drop it; return whether the zone was highlighted while over it."""
    return page.locator("[data-image-drop]").evaluate(
        """(zone, [encoded, name]) => {
            const bytes = Uint8Array.from(atob(encoded), (char) => char.charCodeAt(0));
            const transfer = new DataTransfer();
            transfer.items.add(new File([bytes], name, { type: "image/png" }));
            zone.dispatchEvent(new DragEvent("dragenter", { dataTransfer: transfer, bubbles: true, cancelable: true }));
            zone.dispatchEvent(new DragEvent("dragover", { dataTransfer: transfer, bubbles: true, cancelable: true }));
            const highlighted = zone.classList.contains("is-dragover");
            zone.dispatchEvent(new DragEvent("drop", { dataTransfer: transfer, bubbles: true, cancelable: true }));
            return highlighted && !zone.classList.contains("is-dragover");
        }""",
        [base64.b64encode(data).decode(), name],
    )


def test_a_dropped_image_is_previewed_and_uploaded_with_the_new_recipe(authenticated_page, user, live_server):
    page = authenticated_page
    page.goto(f"{live_server.url}/recipes/new/")
    zone = page.locator("[data-image-drop]")
    expect(zone).to_contain_text("Drag an image here or choose one")
    expect(page.get_by_label("Image", exact=True)).to_have_attribute("accept", "image/*")

    assert drop(page, png(), "dropped.png") is True

    expect(zone.locator("[data-image-preview]")).to_be_visible()
    expect(zone.locator("[data-image-preview-name]")).to_have_text("dropped.png")
    expect(zone.get_by_text("Drag an image here or choose one")).to_be_hidden()
    page.get_by_label("Title", exact=True).fill("Dropped soup")
    page.get_by_role("button", name="Create", exact=True).click()
    expect(page.get_by_role("heading", name="Dropped soup", exact=True)).to_be_visible()
    recipe = Recipe.objects.get(user=user, title="Dropped soup")
    assert recipe.image.name.endswith(".webp")


def test_dropping_something_other_than_an_image_changes_nothing(authenticated_page, live_server):
    page = authenticated_page
    page.goto(f"{live_server.url}/recipes/new/")

    page.locator("[data-image-drop]").evaluate("""zone => {
        const transfer = new DataTransfer();
        transfer.items.add(new File(["hello"], "notes.txt", { type: "text/plain" }));
        zone.dispatchEvent(new DragEvent("drop", { dataTransfer: transfer, bubbles: true, cancelable: true }));
    }""")

    assert page.get_by_label("Image", exact=True).evaluate("input => input.files.length") == 0
    expect(page.locator("[data-image-preview]")).to_be_hidden()


def test_a_chosen_image_can_be_removed_before_saving(authenticated_page, user, live_server):
    page = authenticated_page
    page.goto(f"{live_server.url}/recipes/new/")
    field = page.get_by_label("Image", exact=True)

    field.set_input_files({"name": "chosen.png", "mimeType": "image/png", "buffer": png()})
    expect(page.locator("[data-image-preview-name]")).to_have_text("chosen.png")
    page.get_by_role("button", name="Remove", exact=True).click()

    expect(page.locator("[data-image-preview]")).to_be_hidden()
    expect(field).to_be_focused()
    assert field.evaluate("input => input.files.length") == 0
    page.get_by_label("Title", exact=True).fill("Plain soup")
    page.get_by_role("button", name="Create", exact=True).click()
    expect(page.get_by_role("heading", name="Plain soup", exact=True)).to_be_visible()
    assert not Recipe.objects.get(user=user, title="Plain soup").image


def test_the_editor_replaces_the_current_image(authenticated_page, user, live_server):
    recipe = create_recipe(user, title="Soup")
    recipe.image.save("old.png", io.BytesIO(png("blue")))
    old = recipe.image.name
    page = authenticated_page
    page.goto(f"{live_server.url}/recipes/{recipe.pk}/edit/")
    zone = page.locator("[data-image-drop]")
    expect(zone.get_by_text("Current image")).to_be_visible()

    page.get_by_label("Image", exact=True).set_input_files({"name": "new.png", "mimeType": "image/png", "buffer": png()})

    expect(zone.get_by_text("Current image")).to_be_hidden()
    expect(zone.locator("[data-image-preview-name]")).to_have_text("new.png")
    page.get_by_role("button", name="Save", exact=True).first.click()
    expect(page.locator(".recipe-picture")).to_have_attribute("src", re.compile(r"^/media/recipes/[0-9a-f]{32}\.webp$"))
    recipe.refresh_from_db()
    assert recipe.image and recipe.image.name != old
    assert not recipe.image.storage.exists(old)


def test_the_editor_removes_the_current_image(authenticated_page, user, live_server):
    recipe = create_recipe(user, title="Soup")
    recipe.image.save("old.png", io.BytesIO(png("blue")))
    page = authenticated_page
    page.goto(f"{live_server.url}/recipes/{recipe.pk}/edit/")
    zone = page.locator("[data-image-drop]")

    zone.locator("label", has_text="Remove").click()

    expect(zone.get_by_text("The image will be removed when you save.")).to_be_visible()
    page.get_by_role("button", name="Save", exact=True).first.click()
    expect(page.locator(".recipe-picture")).to_have_attribute("src", "/static/mampio/recipe-placeholder.svg")
    recipe.refresh_from_db()
    assert not recipe.image


def test_a_chosen_image_is_still_previewed_after_a_validation_error(authenticated_page, user, live_server):
    recipe = create_recipe(user, title="Soup")
    page = authenticated_page
    page.goto(f"{live_server.url}/recipes/{recipe.pk}/edit/")
    page.get_by_label("Image", exact=True).set_input_files({"name": "kept.png", "mimeType": "image/png", "buffer": png()})
    page.get_by_label("Title", exact=True).fill("")
    page.locator("#recipe-editor-form").evaluate("form => { form.noValidate = true; }")

    page.get_by_role("button", name="Save", exact=True).first.click()

    expect(page.get_by_role("alert")).to_contain_text("Your changes have not been saved.")
    expect(page.locator("[data-image-preview-name]")).to_have_text("kept.png")


def test_the_image_field_is_reached_with_the_keyboard(authenticated_page, live_server):
    page = authenticated_page
    page.goto(f"{live_server.url}/recipes/new/")
    page.get_by_label("Preparation time (min)", exact=True).focus()

    page.keyboard.press("Tab")

    expect(page.get_by_label("Image", exact=True)).to_be_focused()
    border = page.locator("[data-image-drop]").evaluate("zone => getComputedStyle(zone).borderTopStyle")
    assert border == "solid"


def test_without_javascript_the_plain_file_input_and_url_are_shown(browser, live_server, user):
    context = browser.new_context(java_script_enabled=False)
    page = context.new_page()
    page.goto(f"{live_server.url}/accounts/login/")
    page.get_by_label("Email").fill(user.email)
    page.get_by_label("Password").fill("test-password")
    page.get_by_role("button", name="Sign in", exact=True).click()
    page.goto(f"{live_server.url}/recipes/new/")

    field = page.get_by_label("Image", exact=True)
    expect(field).to_be_visible()
    assert field.bounding_box()["width"] > 100  # the plain input, not the 1 px enhanced one
    expect(page.get_by_label("or paste an image URL", exact=True)).to_be_visible()
    context.close()
