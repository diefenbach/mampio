"""Browser tests of the link to the website blog."""

import pytest
from playwright.sync_api import expect

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]


def test_blog_is_a_navigation_button_on_wide_screens(authenticated_page):
    page = authenticated_page
    page.set_viewport_size({"width": 1280, "height": 844})

    blog = page.locator(".navbar").get_by_role("link", name="Blog", exact=True)
    expect(blog).to_be_visible()
    expect(blog).to_have_attribute("href", "https://mampio.com/blog/")


def test_blog_is_in_the_account_menu_on_a_phone(authenticated_page, user):
    page = authenticated_page
    page.set_viewport_size({"width": 360, "height": 844})
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

    page.get_by_role("button", name=user.email, exact=True).click()
    blog = page.locator(".dropdown-menu").get_by_role("link", name="Blog", exact=True)
    expect(blog).to_be_visible()
    expect(blog).to_have_attribute("href", "https://mampio.com/blog/")
