"""Browser tests of the links to the website (the footer, which carries the blog link) and of the form error alert."""

import pytest
from playwright.sync_api import expect

from mampio.services import create_recipe

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]


@pytest.mark.parametrize("width", [360, 1280])
def test_blog_is_in_the_footer_not_in_the_header(authenticated_page, user, width):
    page = authenticated_page
    page.set_viewport_size({"width": width, "height": 844})
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

    expect(page.locator(".navbar").get_by_role("link", name="Blog", exact=True)).to_have_count(0)
    page.get_by_role("button", name=user.email, exact=True).click()
    expect(page.locator(".dropdown-menu").get_by_role("link", name="Blog", exact=True)).to_have_count(0)

    blog = page.locator("footer").get_by_role("link", name="Blog", exact=True)
    blog.scroll_into_view_if_needed()
    expect(blog).to_be_visible()
    expect(blog).to_have_attribute("href", "https://mampio.com/blog/")


@pytest.mark.parametrize("width", [390, 1280])
def test_footer_is_not_hidden_behind_the_action_bar(authenticated_page, user, live_server, width):
    recipe = create_recipe(user, title="Soup")
    page = authenticated_page
    page.set_viewport_size({"width": width, "height": 844})
    page.goto(f"{live_server.url}/recipes/{recipe.pk}/")
    page.evaluate("window.scrollTo(0, document.body.scrollHeight)")

    bar_box = page.locator("#recipe-actions").bounding_box()
    assert bar_box is not None
    for name in ("Website", "Blog", "Documentation", "Roadmap", "Imprint", "Privacy", "Terms of use", "Feedback"):
        link = page.locator("footer").get_by_role("link", name=name, exact=True)
        expect(link).to_be_in_viewport()
        link_box = link.bounding_box()
        assert link_box is not None
        # Below md the bar is fixed at the bottom; from md it is a row far above the footer.
        assert link_box["y"] + link_box["height"] <= bar_box["y"] or bar_box["y"] + bar_box["height"] <= link_box["y"]


def test_form_error_alert_has_even_padding(page, live_server, user):
    page.goto(f"{live_server.url}/accounts/login/")
    page.get_by_label("Email").fill(user.email)
    page.get_by_label("Password").fill("wrong-password")
    page.get_by_role("button", name="Sign in", exact=True).click()

    alert = page.get_by_role("alert").filter(has=page.locator(".errorlist"))
    expect(alert).to_be_visible()
    alert_box = alert.bounding_box()
    errors_box = alert.locator(".errorlist").bounding_box()
    assert alert_box is not None and errors_box is not None
    top_gap = errors_box["y"] - alert_box["y"]
    bottom_gap = alert_box["y"] + alert_box["height"] - (errors_box["y"] + errors_box["height"])
    assert abs(top_gap - bottom_gap) <= 1


@pytest.mark.parametrize("width", [390, 1280])
def test_footer_is_set_off_on_paper_down_to_the_bottom_of_a_short_page(page, live_server, width):
    page.set_viewport_size({"width": width, "height": 1200})
    page.goto(f"{live_server.url}/accounts/password/reset/")

    footer = page.locator("footer.app-footer")
    expect(footer).to_have_css("background-color", "rgb(255, 253, 251)")
    box = footer.bounding_box()
    assert box is not None
    assert box["x"] == 0 and box["width"] == width
    assert box["y"] + box["height"] == pytest.approx(1200, abs=1)


@pytest.mark.parametrize("width", [390, 1280])
def test_footer_stacks_the_sentence_the_leaf_and_the_centred_links(authenticated_page, width):
    page = authenticated_page
    page.set_viewport_size({"width": width, "height": 900})

    footer = page.locator("footer.app-footer")
    credit = footer.get_by_text("Mampio is", exact=False)
    nav = footer.get_by_role("navigation")
    credit_box, nav_box = credit.bounding_box(), nav.bounding_box()
    assert credit_box is not None and nav_box is not None
    assert credit_box["y"] + credit_box["height"] <= nav_box["y"]
    for box in (credit_box, nav_box):
        assert box["x"] + box["width"] / 2 == pytest.approx(width / 2, abs=2)
    first = nav.get_by_role("link", name="Website").bounding_box()
    last = nav.get_by_role("link", name="Feedback").bounding_box()
    assert first is not None and last is not None
    assert (first["x"] + last["x"] + last["width"]) / 2 == pytest.approx(width / 2, abs=width / 4)
    leaf = nav.evaluate("element => getComputedStyle(element, '::before').backgroundImage")
    assert "svg" in leaf
