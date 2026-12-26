"""Deleting the signed-in user's own account through the web UI and through the API (for the native app)."""

import datetime
import unicodedata

import pytest
from allauth.account.models import EmailAddress
from allauth.socialaccount.models import SocialAccount
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.urls import reverse

from accounts.models import ApiToken, DeviceToken
from mampio.models import (
    Article,
    Department,
    MealPlanEntry,
    Recipe,
    RecipeIngredient,
    RecipeStep,
    ShoppingItem,
    ShoppingList,
)
from mampio.services import (
    DOWNLOADED_IMAGE_DIR,
    create_item,
    create_recipe,
    create_shopping_list,
    remember_article,
)
from mampio.tests.tokens import token_for

URL = reverse("mampio:account-delete")


def fill_account(user) -> Recipe:
    """Give the user one of everything an account owns, with an uploaded recipe image."""
    shopping_list = create_shopping_list(user, title="Weekly")
    create_item(shopping_list, name="Milk", quantity="1 l")
    remember_article(user, "Bread")
    recipe = create_recipe(
        user, title="Soup", ingredients=[{"name": "Carrot", "quantity": "2"}], steps=["Cook"]
    )
    recipe.image.save("soup.png", ContentFile(b"png"), save=True)
    MealPlanEntry.objects.create(user=user, recipe=recipe, date=datetime.date(2026, 12, 14))
    token_for(user)
    DeviceToken.issue(user, "iPhone")
    return recipe


def owned_rows(user_id: int) -> dict[str, int]:
    """Count every row that belongs to the user, directly or through a parent."""
    return {
        "users": get_user_model().objects.filter(pk=user_id).count(),
        "lists": ShoppingList.objects.filter(user_id=user_id).count(),
        "items": ShoppingItem.objects.filter(shopping_list__user_id=user_id).count(),
        "articles": Article.objects.filter(user_id=user_id).count(),
        "departments": Department.objects.filter(user_id=user_id).count(),
        "recipes": Recipe.objects.filter(user_id=user_id).count(),
        "ingredients": RecipeIngredient.objects.filter(recipe__user_id=user_id).count(),
        "steps": RecipeStep.objects.filter(recipe__user_id=user_id).count(),
        "meal_plan": MealPlanEntry.objects.filter(user_id=user_id).count(),
        "tokens": ApiToken.objects.filter(user_id=user_id).count(),
        "device_tokens": DeviceToken.objects.filter(user_id=user_id).count(),
        "email_addresses": EmailAddress.objects.filter(user_id=user_id).count(),
        "social_accounts": SocialAccount.objects.filter(user_id=user_id).count(),
    }


def test_right_password_deletes_the_account_its_rows_and_image_files(
    client, user, other_user, django_capture_on_commit_callbacks
):
    image_name = fill_account(user).image.name
    other_image_name = fill_account(other_user).image.name
    SocialAccount.objects.create(user=user, provider="google", uid="google-uid-1")
    other_rows = owned_rows(other_user.pk)
    client.force_login(user)

    with django_capture_on_commit_callbacks(execute=True):
        response = client.post(URL, {"confirmation": "test-password"}, follow=True)

    assert response.redirect_chain == [(reverse("account_login"), 302)]
    assert "Your account has been deleted." in response.content.decode()
    assert set(owned_rows(user.pk).values()) == {0}
    assert not default_storage.exists(image_name)
    assert owned_rows(other_user.pk) == other_rows
    assert default_storage.exists(other_image_name)
    assert "_auth_user_id" not in client.session


@pytest.mark.parametrize("confirmation", ["wrong-password", "", "kai@example.com"])
def test_wrong_password_deletes_nothing(client, user, django_capture_on_commit_callbacks, confirmation):
    image_name = fill_account(user).image.name
    rows = owned_rows(user.pk)
    client.force_login(user)

    with django_capture_on_commit_callbacks(execute=True):
        response = client.post(URL, {"confirmation": confirmation})

    assert response.status_code == 200
    assert response.context["form"].errors["confirmation"]
    assert owned_rows(user.pk) == rows
    assert default_storage.exists(image_name)


def test_account_without_password_confirms_with_its_email_address(
    client, user, django_capture_on_commit_callbacks
):
    user.set_unusable_password()
    user.save()
    SocialAccount.objects.create(user=user, provider="google", uid="google-uid-1")
    fill_account(user)
    client.force_login(user)

    page = client.get(URL)
    assert page.context["form"].fields["confirmation"].label == "Your email address"
    with django_capture_on_commit_callbacks(execute=True):
        response = client.post(URL, {"confirmation": " Kai@Example.com "})

    assert response.url == reverse("account_login")
    assert set(owned_rows(user.pk).values()) == {0}


@pytest.mark.parametrize("confirmation", ["other@example.com", "", "test-password"])
def test_account_without_password_rejects_another_email_address(client, user, confirmation):
    user.set_unusable_password()
    user.save()
    fill_account(user)
    rows = owned_rows(user.pk)
    client.force_login(user)

    response = client.post(URL, {"confirmation": confirmation})

    assert response.context["form"].errors["confirmation"]
    assert owned_rows(user.pk) == rows


RELAY_ADDRESS = "x7k2p9@privaterelay.appleid.com"
WORDS = ["DELETE", " delete ", "LÖSCHEN", "löschen\n", unicodedata.normalize("NFD", "Löschen")]


@pytest.fixture
def relay_user(user):
    """A user who signed up with Apple's "Hide My Email": a random address and no password."""
    user.email = RELAY_ADDRESS
    user.set_unusable_password()
    user.save()
    return user


@pytest.mark.parametrize(("language", "word"), [("en", "DELETE"), ("de", "LÖSCHEN")])
def test_an_apple_relay_user_is_asked_for_the_word_in_the_page_language(client, relay_user, language, word):
    client.force_login(relay_user)

    page = client.get(URL, headers={"Accept-Language": language})
    rejected = client.post(URL, {"confirmation": "wrong"}, headers={"Accept-Language": language})

    content = page.content.decode()
    field = page.context["form"]["confirmation"]
    assert word in field.label
    assert f'<input type="text" name="confirmation" id="{field.id_for_label}"' in content
    assert 'autocomplete="off"' in content
    assert "Type your email address" not in content
    assert "deine E-Mail-Adresse ein" not in content
    assert word in rejected.context["form"].errors["confirmation"][0]


@pytest.mark.parametrize("language", ["en", "de"])
@pytest.mark.parametrize("confirmation", WORDS)
def test_an_apple_relay_user_deletes_the_account_with_either_word(client, relay_user, language, confirmation):
    client.force_login(relay_user)

    response = client.post(URL, {"confirmation": confirmation}, headers={"Accept-Language": language})

    assert response.status_code == 302
    assert not get_user_model().objects.filter(pk=relay_user.pk).exists()


@pytest.mark.parametrize("confirmation", ["DELETED", "LOSCHEN", "", "other@privaterelay.appleid.com"])
def test_a_wrong_word_deletes_nothing(client, relay_user, confirmation):
    fill_account(relay_user)
    rows = owned_rows(relay_user.pk)
    client.force_login(relay_user)

    response = client.post(URL, {"confirmation": confirmation})

    assert response.context["form"].errors["confirmation"]
    assert owned_rows(relay_user.pk) == rows


@pytest.mark.parametrize("confirmation", ["DELETE", "LÖSCHEN"])
@pytest.mark.parametrize(
    ("email", "has_password"),
    [
        ("kai@example.com", True),
        ("kai@example.com", False),
        (RELAY_ADDRESS, True),
        ("kai@privaterelay.appleid.com.example.com", False),
        ("kai@notprivaterelay.appleid.com", False),
    ],
)
def test_everyone_else_cannot_confirm_with_the_word(client, user, email, has_password, confirmation):
    user.email = email
    if not has_password:
        user.set_unusable_password()
    user.save()
    client.force_login(user)

    response = client.post(URL, {"confirmation": confirmation})

    assert response.context["form"].errors["confirmation"]
    assert get_user_model().objects.filter(pk=user.pk).exists()


def test_deletion_requires_a_login(client, user):
    response = client.post(URL, {"confirmation": "test-password"})

    assert response.url.startswith(reverse("account_login"))
    assert owned_rows(user.pk)["users"] == 1


def test_get_shows_the_confirmation_without_deleting(client, user):
    client.force_login(user)

    response = client.get(URL)

    content = response.content.decode()
    assert reverse("mampio:export-json") in content
    assert 'type="password"' in content
    assert "signed-in apps" in content
    assert owned_rows(user.pk)["users"] == 1


def test_deleting_the_account_deletes_each_image_file_once(
    client, user, django_capture_on_commit_callbacks, mocker
):
    """The Recipe post_delete signal removes the files on the cascade; a second deletion path would repeat it."""
    uploaded = fill_account(user).image.name
    downloaded_recipe = create_recipe(user, title="Salad")
    downloaded_recipe.image.name = default_storage.save(f"{DOWNLOADED_IMAGE_DIR}salad.webp", ContentFile(b"webp"))
    downloaded_recipe.save(update_fields=["image"])
    delete = mocker.spy(type(default_storage._wrapped), "delete")
    client.force_login(user)

    with django_capture_on_commit_callbacks(execute=True):
        client.post(URL, {"confirmation": "test-password"})

    deleted = sorted(call.args[1] for call in delete.call_args_list)
    assert deleted == sorted([uploaded, downloaded_recipe.image.name])
    assert not default_storage.exists(uploaded)
    assert not default_storage.exists(downloaded_recipe.image.name)


API_URL = "/api/v1/account/delete/"


def api_delete(client, token: str, confirmation: object):
    return client.post(API_URL, {"confirmation": confirmation}, content_type="application/json",
                       headers={"Authorization": f"Bearer {token}"})


def test_the_app_deletes_the_account_like_the_web(client, user, other_user, django_capture_on_commit_callbacks):
    image_name = fill_account(user).image.name
    other_rows = owned_rows(other_user.pk)
    token = DeviceToken.issue(user, "iPad")

    with django_capture_on_commit_callbacks(execute=True):
        response = api_delete(client, token, "test-password")

    assert response.status_code == 204
    assert set(owned_rows(user.pk).values()) == {0}
    assert not default_storage.exists(image_name)
    assert owned_rows(other_user.pk) == other_rows
    assert client.get("/api/v1/shopping-lists/", headers={"Authorization": f"Bearer {token}"}).status_code == 401


@pytest.mark.parametrize("confirmation", ["wrong-password", "", None, ["test-password"]])
def test_the_app_needs_the_right_password_to_delete_the_account(client, user, confirmation):
    fill_account(user)
    token = DeviceToken.issue(user)
    rows = owned_rows(user.pk)

    response = api_delete(client, token, confirmation)

    assert response.status_code == 400
    assert response.json()["code"] == "invalid_input"
    assert response.json()["confirmation"]
    assert owned_rows(user.pk) == rows


def test_the_app_confirms_an_account_without_password_with_its_email_address(client, user):
    user.set_unusable_password()
    user.save()
    token = DeviceToken.issue(user)

    assert api_delete(client, token, "test-password").status_code == 400
    assert api_delete(client, token, " Kai@Example.com ").status_code == 204
    assert not get_user_model().objects.filter(pk=user.pk).exists()


@pytest.mark.parametrize("confirmation", [*WORDS, f" {RELAY_ADDRESS.upper()} "])
def test_the_app_confirms_an_apple_relay_account_with_the_word_or_its_address(client, relay_user, confirmation):
    """Build 6 of the iPhone app still asks for the address."""
    token = DeviceToken.issue(relay_user)

    assert api_delete(client, token, "wrong").status_code == 400
    assert get_user_model().objects.filter(pk=relay_user.pk).exists()
    assert api_delete(client, token, confirmation).status_code == 204
    assert not get_user_model().objects.filter(pk=relay_user.pk).exists()


def test_the_app_can_delete_the_account_with_an_idempotency_key(client, user):
    headers = {"Authorization": f"Bearer {DeviceToken.issue(user)}", "Idempotency-Key": "delete-me"}

    response = client.post(API_URL, {"confirmation": "test-password"}, content_type="application/json",
                           headers=headers)

    assert response.status_code == 204
    assert not get_user_model().objects.filter(pk=user.pk).exists()


def test_a_wrong_confirmation_does_not_use_up_the_idempotency_key(client, user):
    headers = {"Authorization": f"Bearer {DeviceToken.issue(user)}", "Idempotency-Key": "delete-me"}

    wrong = client.post(API_URL, {"confirmation": "wrong"}, content_type="application/json", headers=headers)
    right = client.post(API_URL, {"confirmation": "test-password"}, content_type="application/json", headers=headers)

    assert (wrong.status_code, right.status_code) == (400, 204)


def test_deleting_through_the_api_needs_a_token(client, user):
    response = client.post(API_URL, {"confirmation": "test-password"}, content_type="application/json")

    assert response.status_code == 401
    assert get_user_model().objects.filter(pk=user.pk).exists()
