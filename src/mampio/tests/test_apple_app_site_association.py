"""The apple-app-site-association file that lets the iPhone app use the site's passkeys (docs/sync.md)."""

import pytest

from project.settings.base import apple_app_id_from_environment

URL = "/.well-known/apple-app-site-association"


def test_the_file_names_the_app_for_passkeys_without_a_sign_in(client, settings):
    settings.APPLE_APP_ID = "TEAMID1234.com.mampio.app"

    response = client.get(URL)

    assert response.status_code == 200
    assert response["Content-Type"] == "application/json"
    assert response.json() == {"webcredentials": {"apps": ["TEAMID1234.com.mampio.app"]}}


def test_without_an_app_there_is_no_file(client, settings):
    settings.APPLE_APP_ID = ""

    assert client.get(URL).status_code == 404


@pytest.mark.parametrize("team, bundle, expected", [
    ("TEAMID1234", "com.mampio.app", "TEAMID1234.com.mampio.app"),
    (" TEAMID1234 ", " com.mampio.app ", "TEAMID1234.com.mampio.app"),
    ("", "com.mampio.app", ""),
    ("TEAMID1234", "", ""),
])
def test_the_app_id_comes_from_the_team_and_bundle_id(monkeypatch, team, bundle, expected):
    monkeypatch.setenv("APPLE_TEAM_ID", team)
    monkeypatch.setenv("APPLE_APP_CLIENT_ID", bundle)

    assert apple_app_id_from_environment() == expected
