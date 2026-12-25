"""Browser tests of the cooking mode: stepping through the card carousel, keyboard shortcuts, ingredients, and the
layout on phones and wide screens."""

import re

import pytest
from playwright.sync_api import expect

from mampio.services import create_recipe

STEPS = ["Fry the tofu.", "Add the spinach.", "Serve with parsley."]


@pytest.fixture
def recipe(user):
    return create_recipe(
        user,
        title="Curry",
        ingredients=[{"name": f"Spice {n}", "quantity": f"{n} tsp"} for n in range(1, 21)],
        steps=STEPS,
    )


def expect_step(page, number):
    """The URL names the step, its card fills the track, and that card's progress bar marks it as current."""
    expect(page).to_have_url(re.compile(rf"\?step={number}$"))
    card = page.locator(f"#step-{number}")
    track = page.locator("[data-cook-track]")
    expect(card).to_be_in_viewport(ratio=0.9)
    assert abs(card.bounding_box()["x"] - track.bounding_box()["x"]) < 2
    expect(card.locator(".cook-progress .is-done")).to_have_count(number - 1)
    expect(card.locator(".cook-progress span").nth(number - 1)).to_have_class("is-current")


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
def test_buttons_and_arrow_keys_step_through_the_recipe(authenticated_page, live_server, recipe):
    page = authenticated_page
    page.set_viewport_size({"width": 1280, "height": 900})
    page.goto(f"{live_server.url}/recipes/{recipe.pk}/")
    page.locator("#recipe-actions").get_by_role("link", name="Cook", exact=True).click()

    expect(page.get_by_role("heading", name="Curry")).to_be_visible()
    expect(page).to_have_url(f"{live_server.url}/recipes/{recipe.pk}/cook/")
    previous = page.get_by_role("link", name="Previous", exact=True)
    following = page.get_by_role("link", name="Next", exact=True)
    done = page.get_by_role("link", name="Done", exact=True)
    expect(previous).to_have_attribute("aria-disabled", "true")
    expect(done).to_be_hidden()

    following.click()
    expect_step(page, 2)
    expect(previous).not_to_have_attribute("aria-disabled", "true")

    page.keyboard.press("ArrowRight")
    expect_step(page, 3)
    expect(following).to_be_hidden()
    expect(done).to_be_visible()

    page.keyboard.press("ArrowLeft")
    expect_step(page, 2)
    expect(done).to_be_hidden()
    expect(following).to_be_visible()

    previous.click()
    expect_step(page, 1)
    expect(previous).to_have_attribute("aria-disabled", "true")

    # A reload keeps the step.
    following.click()
    expect_step(page, 2)
    page.reload()
    expect_step(page, 2)

    page.keyboard.press("ArrowRight")
    done.click()
    expect(page).to_have_url(f"{live_server.url}/recipes/{recipe.pk}/")


@pytest.fixture
def long_recipe(user):
    return create_recipe(user, title="Stew", ingredients=[], steps=[f"Do part {n}." for n in range(1, 7)])


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
def test_a_double_click_moves_two_steps(authenticated_page, live_server, long_recipe):
    """The second click arrives while the track is still scrolling to the first one's step, and must count too."""
    page = authenticated_page
    page.goto(f"{live_server.url}/recipes/{long_recipe.pk}/cook/")

    page.get_by_role("link", name="Next", exact=True).dblclick()
    expect_step(page, 3)

    page.get_by_role("link", name="Previous", exact=True).dblclick()
    expect_step(page, 1)


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
def test_quick_arrow_keys_each_move_one_step(authenticated_page, live_server, long_recipe):
    page = authenticated_page
    page.goto(f"{live_server.url}/recipes/{long_recipe.pk}/cook/")

    for _ in range(3):
        page.keyboard.press("ArrowRight")
    expect_step(page, 4)

    for _ in range(2):
        page.keyboard.press("ArrowLeft")
    expect_step(page, 2)


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
def test_next_continues_from_the_step_reached_by_swiping(authenticated_page, live_server, long_recipe):
    page = authenticated_page
    page.goto(f"{live_server.url}/recipes/{long_recipe.pk}/cook/")
    page.get_by_role("link", name="Next", exact=True).click()
    expect_step(page, 2)

    # Scrolling the track itself is what a swipe does; the buttons are not involved.
    page.locator("[data-cook-track]").evaluate(
        "track => track.scrollTo({left: track.children[3].offsetLeft, behavior: 'instant'})"
    )
    expect_step(page, 4)

    page.get_by_role("link", name="Next", exact=True).click()
    expect_step(page, 5)


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
def test_tapping_an_ingredient_strikes_it_through(authenticated_page, live_server, recipe):
    page = authenticated_page
    page.goto(f"{live_server.url}/recipes/{recipe.pk}/cook/")
    page.get_by_text("Ingredients").click()
    ingredient = page.get_by_role("button", name="3 tsp Spice 3", exact=True)

    ingredient.click()
    expect(ingredient).to_have_attribute("aria-pressed", "true")
    expect(ingredient).to_have_css("text-decoration-line", "line-through")
    expect(page.get_by_role("button", name="1 tsp Spice 1", exact=True)).to_have_attribute("aria-pressed", "false")

    ingredient.click()
    expect(ingredient).to_have_attribute("aria-pressed", "false")
    expect(ingredient).to_have_css("text-decoration-line", "none")


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
def test_tapping_what_a_step_needs_strikes_that_ingredient_everywhere(authenticated_page, live_server, user):
    recipe = create_recipe(
        user,
        title="Tofu",
        ingredients=[{"name": "Tofu", "quantity": "400 g"}, {"name": "Sojasoße", "quantity": "1 EL"}],
        steps=["400 g Tofu mit ½ EL Sojasoße mischen.", "Den Tofu braten.", "Mit ½ EL Sojasoße ablöschen."],
    )
    page = authenticated_page
    page.goto(f"{live_server.url}/recipes/{recipe.pk}/cook/")
    first_card = page.locator("#step-1")
    # The chips sit in the step card's footer; "You need" is only for screen readers there.
    needed = first_card.locator("footer.cook-needed")
    expect(needed).to_contain_text("You need")
    chip = needed.get_by_role("button", name="½ EL Sojasoße", exact=True)

    chip.click()

    struck = page.locator('[data-cook-ingredient="1"]')
    expect(struck).to_have_count(3)
    for index in range(3):
        expect(struck.nth(index)).to_have_attribute("aria-pressed", "true")
    expect(chip).to_have_css("text-decoration-line", "line-through")
    tofu = page.locator('[data-cook-ingredient="0"]')
    for index in range(3):
        expect(tofu.nth(index)).to_have_attribute("aria-pressed", "false")

    chip.click()
    for index in range(3):
        expect(struck.nth(index)).to_have_attribute("aria-pressed", "false")


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
def test_phone_keeps_the_steps_navigation_at_the_bottom(authenticated_page, live_server, recipe):
    """With the long ingredient list open, the navigation still sits at the bottom of the screen and works."""
    page = authenticated_page
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(f"{live_server.url}/recipes/{recipe.pk}/cook/")
    page.get_by_text("Ingredients").click()
    nav = page.locator(".cook-nav")

    for scroll in (0, 10_000):
        page.evaluate(f"window.scrollTo(0, {scroll})")
        box = nav.bounding_box()
        assert abs(box["y"] + box["height"] - 844) < 1
        expect(page.get_by_role("link", name="Next", exact=True)).to_be_in_viewport()

    # Scrolled to the end, the step card ends above the navigation instead of behind it.
    page.evaluate("window.scrollTo(0, document.documentElement.scrollHeight)")
    card = page.locator("#step-1").bounding_box()
    assert card["y"] + card["height"] <= nav.bounding_box()["y"]

    page.get_by_role("link", name="Next", exact=True).click()
    expect(page).to_have_url(re.compile(r"\?step=2$"))


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("step", [1, 3])
def test_desktop_buttons_sit_right_below_the_card(authenticated_page, live_server, recipe, step):
    """On wide screens the cards do not stretch to the bottom of the screen: the buttons follow right below them,
    on the right, and on the last step Done takes the place of Next."""
    page = authenticated_page
    page.set_viewport_size({"width": 1280, "height": 900})
    page.goto(f"{live_server.url}/recipes/{recipe.pk}/cook/?step={step}")

    card = page.locator(f"#step-{step}").bounding_box()
    nav = page.locator(".cook-nav").bounding_box()
    last_button = page.locator(".cook-nav-button:visible").last.bounding_box()
    assert 0 <= nav["y"] - (card["y"] + card["height"]) <= 24
    assert nav["y"] + nav["height"] < 900 - 100
    assert abs((last_button["x"] + last_button["width"]) - (card["x"] + card["width"])) < 2
    if step == 3:
        expect(page.get_by_role("link", name="Done", exact=True)).to_be_visible()
        expect(page.locator("[data-cook-next]")).to_be_hidden()
    else:
        expect(page.get_by_role("link", name="Next", exact=True)).to_be_visible()
        expect(page.locator("[data-cook-prev]")).to_have_attribute("aria-disabled", "true")


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
def test_escape_leaves_the_cooking_mode(authenticated_page, live_server, recipe):
    page = authenticated_page
    page.goto(f"{live_server.url}/recipes/{recipe.pk}/cook/?step=2")
    expect(page.locator("#step-2")).to_be_in_viewport()

    page.keyboard.press("Escape")

    expect(page).to_have_url(f"{live_server.url}/recipes/{recipe.pk}/")


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize(("language", "cook_key", "other_key"), [("en", "c", "k"), ("de", "k", "c")])
def test_cook_key_on_the_recipe_page_opens_the_cooking_mode(
    authenticated_page, live_server, recipe, settings, language, cook_key, other_key
):
    """The key follows the language (C for Cook, K for Kochen) and does nothing while a dialog is open."""
    settings.LANGUAGE_CODE = language
    page = authenticated_page
    page.goto(f"{live_server.url}/recipes/{recipe.pk}/")
    page.locator("#recipe-actions [data-cook-shortcut]").wait_for()

    page.keyboard.press(other_key)
    page.locator("#recipe-actions").get_by_role("button").first.click()
    dialog = page.get_by_role("dialog")
    expect(dialog).to_be_visible()
    page.keyboard.press(cook_key)
    page.wait_for_timeout(300)
    expect(page).to_have_url(f"{live_server.url}/recipes/{recipe.pk}/")

    page.keyboard.press("Escape")
    expect(dialog).to_be_hidden()
    page.keyboard.press(cook_key)
    expect(page).to_have_url(f"{live_server.url}/recipes/{recipe.pk}/cook/")


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
def test_done_key_finishes_only_on_the_last_step(authenticated_page, live_server, recipe):
    page = authenticated_page
    page.goto(f"{live_server.url}/recipes/{recipe.pk}/cook/?step=2")
    expect(page.locator("#step-2")).to_be_in_viewport()

    page.keyboard.press("d")
    page.wait_for_timeout(300)
    expect(page).to_have_url(re.compile(r"/cook/\?step=2$"))

    page.keyboard.press("ArrowRight")
    expect_step(page, 3)
    page.keyboard.press("d")
    expect(page).to_have_url(f"{live_server.url}/recipes/{recipe.pk}/")
