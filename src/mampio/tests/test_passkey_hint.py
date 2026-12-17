"""The home page's hint to add a passkey: who sees it, and that dismissing it is stored on the account."""

import pytest
from allauth.mfa.models import Authenticator
from django.test import Client
from django.urls import reverse, reverse_lazy

HOME = reverse("mampio:home")
DISMISS = reverse_lazy("mampio:passkey-hint-dismiss")
HINT = 'id="passkey-hint"'


@pytest.mark.django_db
def test_home_suggests_a_passkey_to_users_without_one(client, user):
    client.force_login(user)

    content = client.get(HOME).content.decode()

    assert HINT in content
    assert f'href="{reverse("mfa_add_webauthn")}"' in content


@pytest.mark.django_db
def test_users_with_a_passkey_see_no_hint(client, user):
    Authenticator.objects.create(user=user, type=Authenticator.Type.WEBAUTHN, data={"name": "Laptop"})
    client.force_login(user)

    assert HINT not in client.get(HOME).content.decode()


@pytest.mark.django_db
def test_dismissing_the_hint_hides_it_on_every_device(client, user):
    client.force_login(user)

    response = client.post(DISMISS, HTTP_HX_REQUEST="true")

    assert response.status_code == 200
    assert response.content == b""
    user.refresh_from_db()
    assert user.passkey_hint_dismissed is True
    other_device = Client()
    other_device.force_login(user)
    assert HINT not in other_device.get(HOME).content.decode()


@pytest.mark.django_db
def test_dismissing_without_javascript_returns_to_the_home_page(client, user):
    client.force_login(user)

    response = client.post(DISMISS)

    assert response.status_code == 302
    assert response.url == HOME
    assert HINT not in client.get(HOME).content.decode()


@pytest.mark.django_db
def test_dismissing_needs_a_post_by_a_signed_in_user(client, user, other_user):
    assert client.post(DISMISS).status_code == 302
    client.force_login(user)
    assert client.get(DISMISS).status_code == 405

    client.post(DISMISS)

    other_user.refresh_from_db()
    assert other_user.passkey_hint_dismissed is False
