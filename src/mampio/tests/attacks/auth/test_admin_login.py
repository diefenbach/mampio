"""The Django admin has no sign-in of its own: it uses the site's sign-in page with its limit on wrong passwords."""

import pytest
from allauth.account.models import EmailAddress
from django.contrib.auth import get_user_model
from django.test import Client
from django.urls import reverse, reverse_lazy

pytestmark = pytest.mark.django_db

ADMIN = reverse_lazy("admin:index")
PASSWORD = "operator-password-9"


@pytest.fixture
def operator():
    user = get_user_model().objects.create_superuser("operator@example.com", PASSWORD)
    EmailAddress.objects.create(user=user, email=user.email, verified=True, primary=True)
    return user


def sign_in_to_admin(client: Client, email: str, password: str):
    """Open the admin and fill in whatever sign-in form it leads to; returns the page the user ends up on."""
    form = client.get(ADMIN, follow=True)
    address = form.request["PATH_INFO"]
    data = {"username": email, "login": email, "password": password, "next": str(ADMIN)}
    return client.post(address, data, follow=True)


def in_admin(client: Client) -> bool:
    return client.get(ADMIN).status_code == 200


def test_the_operator_signs_in_and_lands_in_the_admin(client, operator):
    page = sign_in_to_admin(client, operator.email, PASSWORD)

    assert page.request["PATH_INFO"] == ADMIN
    assert page.status_code == 200


def test_after_five_wrong_passwords_even_the_right_one_is_refused(client, operator):
    for attempt in range(5):
        sign_in_to_admin(client, operator.email, f"guess-{attempt}")

    sign_in_to_admin(client, operator.email, PASSWORD)

    assert not in_admin(client)


def test_the_admins_own_login_form_accepts_no_password(client, operator):
    """Posting straight to it must not get around the limit."""
    client.post(reverse("admin:login"), {"username": operator.email, "password": PASSWORD, "next": str(ADMIN)})

    assert not in_admin(client)


def test_an_ordinary_user_is_refused(client, user):
    client.force_login(user)

    response = client.get(ADMIN, follow=True)

    assert response.status_code == 403
