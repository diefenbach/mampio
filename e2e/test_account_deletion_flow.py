"""Browser test of deleting the own account from the settings page."""

import pytest
from django.contrib.auth import get_user_model
from playwright.sync_api import expect


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
def test_user_deletes_the_account_from_the_settings(authenticated_page, user):
    page = authenticated_page
    page.get_by_role("button", name=user.email).click()
    page.get_by_role("link", name="Settings", exact=True).click()
    page.get_by_role("link", name="Delete account").click()
    expect(page.get_by_role("heading", name="Delete account")).to_be_visible()

    page.get_by_label("Current password").fill("wrong-password")
    page.get_by_role("button", name="Delete my account").click()
    expect(page.get_by_text("The password is not correct.")).to_be_visible()
    assert get_user_model().objects.filter(pk=user.pk).exists()

    page.get_by_label("Current password").fill("test-password")
    page.get_by_role("button", name="Delete my account").click()
    expect(page.get_by_text("Your account has been deleted.")).to_be_visible()
    expect(page.get_by_role("button", name="Sign in", exact=True)).to_be_visible()
    assert not get_user_model().objects.filter(pk=user.pk).exists()
