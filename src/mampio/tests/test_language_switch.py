"""Choosing the interface language in the app: Django's set_language view, its cookie, and the switches."""

import pytest
from django.conf import settings
from django.test import Client
from django.urls import reverse

SET_LANGUAGE = reverse("set_language")


def choose(client: Client, language: str, next_url: str, browser: str) -> str:
    """Choose a language through the switch's form and return the redirect target."""
    response = client.post(
        SET_LANGUAGE, {"language": language, "next": next_url}, HTTP_ACCEPT_LANGUAGE=browser
    )
    assert response.status_code == 302
    return response["Location"]


def page_language(client: Client, url: str, browser: str) -> str:
    """Return the lang attribute of the page as rendered for a browser that sends this Accept-Language."""
    content = client.get(url, HTTP_ACCEPT_LANGUAGE=browser).content.decode()
    return content.split('<html lang="', 1)[1].split('"', 1)[0]


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("browser", "chosen", "heading"),
    [("en", "de", "Einkaufslisten"), ("de", "en", "Shopping lists")],
)
def test_chosen_language_wins_over_the_browser_language(client, user, browser, chosen, heading):
    client.force_login(user)
    recipes = reverse("mampio:recipes")

    assert choose(client, chosen, recipes, browser) == recipes

    assert page_language(client, recipes, browser) == chosen
    assert heading in client.get(reverse("mampio:home"), HTTP_ACCEPT_LANGUAGE=browser).content.decode()


@pytest.mark.django_db
@pytest.mark.parametrize(("browser", "chosen", "button"), [("en", "de", "Anmelden"), ("de", "en", "Sign in")])
def test_signed_out_visitors_can_choose_the_language(client, browser, chosen, button):
    login = reverse("account_login")

    assert choose(client, chosen, login, browser) == login

    content = client.get(login, HTTP_ACCEPT_LANGUAGE=browser).content.decode()
    assert f'<html lang="{chosen}">' in content
    assert button in content


@pytest.mark.django_db
def test_redirect_after_choosing_rejects_foreign_hosts(client, user):
    client.force_login(user)

    assert choose(client, "de", "https://evil.example.com/", "en") == "/"
    assert client.cookies[settings.LANGUAGE_COOKIE_NAME].value == "de"


def language_card(content: str) -> str:
    return content.split('aria-labelledby="settings-language-title"', 1)[1].split("</section>", 1)[0]


def footer(content: str) -> str:
    return content.split('<footer class="app-footer">', 1)[1].split("</footer>", 1)[0]


def language_buttons(html: str) -> dict[str, str]:
    """Map each language button's value to its markup."""
    buttons = {}
    for chunk in html.split("<button")[1:]:
        if 'name="language"' in chunk:
            value = chunk.split('value="', 1)[1].split('"', 1)[0]
            buttons[value] = chunk.split("</button>", 1)[0]
    return buttons


@pytest.mark.django_db
@pytest.mark.parametrize(("chosen", "other"), [("de", "en"), ("en", "de")])
def test_settings_offer_both_languages_and_mark_the_current_one(client, user, chosen, other):
    client.force_login(user)
    choose(client, chosen, "/", "en")
    settings_url = reverse("mampio:settings")

    content = client.get(settings_url, HTTP_ACCEPT_LANGUAGE="en").content.decode()

    card = language_card(content)
    assert f'action="{SET_LANGUAGE}"' in card
    assert f'name="next" value="{settings_url}"' in card
    buttons = language_buttons(card)
    assert set(buttons) == {"de", "en"}
    # Each language is named in its own language, whatever the interface language is.
    assert "Deutsch" in buttons["de"] and "English" in buttons["en"]
    assert 'aria-current="true"' in buttons[chosen]
    assert "aria-current" not in buttons[other]
    # Signed in, the footer keeps only the website links.
    assert 'name="language"' not in footer(content)


@pytest.mark.django_db
def test_signed_out_footer_offers_both_languages_and_marks_the_current_one(client):
    login = reverse("account_login")

    content = client.get(login, HTTP_ACCEPT_LANGUAGE="de").content.decode()

    links = footer(content)
    assert f'action="{SET_LANGUAGE}"' in links
    assert f'name="next" value="{login}"' in links
    buttons = language_buttons(links)
    assert "Deutsch" in buttons["de"] and "English" in buttons["en"]
    assert 'aria-current="true"' in buttons["de"]
    assert "aria-current" not in buttons["en"]


@pytest.mark.django_db
def test_website_links_follow_the_chosen_language(client, user):
    client.force_login(user)
    choose(client, "de", "/", "en")

    content = client.get(reverse("mampio:home"), HTTP_ACCEPT_LANGUAGE="en").content.decode()

    assert 'href="https://mampio.com/de/"' in footer(content)
    assert 'href="https://mampio.com/de/blog/"' in content
    assert 'href="https://mampio.com/blog/"' not in content
