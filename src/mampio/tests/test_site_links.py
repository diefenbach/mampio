"""Links from the app to the mampio.com website: the footer on every page, with the blog, the help, the roadmap, the imprint
and the privacy policy and terms of use, the feedback link to GitHub, and the notice on the sign-up form."""

import re

import pytest
from django.urls import reverse

from mampio.models import Recipe
from mampio.services import share_recipe
from mampio.tests.language import browser_language

ENGLISH_FOOTER = (
    '<a href="https://mampio.com/help/">Help</a>',
    'href="https://mampio.com/"',
    'href="https://mampio.com/blog/"',
    '<a href="https://mampio.com/roadmap.html">Roadmap</a>',
    '<a href="https://mampio.com/imprint.html">Imprint</a>',
    '<a href="https://mampio.com/privacy.html">Privacy</a>',
    '<a href="https://mampio.com/terms.html">Terms of use</a>',
)
GERMAN_FOOTER = (
    '<a href="https://mampio.com/de/hilfe/">Hilfe</a>',
    'href="https://mampio.com/de/"',
    'href="https://mampio.com/de/blog/"',
    '<a href="https://mampio.com/de/roadmap.html">Roadmap</a>',
    '<a href="https://mampio.com/de/impressum.html">Impressum</a>',
    '<a href="https://mampio.com/de/datenschutz.html">Datenschutz</a>',
    '<a href="https://mampio.com/de/nutzungsbedingungen.html">Nutzungsbedingungen</a>',
)


def footer(content: str) -> str:
    assert content.count('<footer class="app-footer">') == 1
    return content.split('<footer class="app-footer">', 1)[1].split("</footer>", 1)[0]


def assert_footer(content: str, expected: tuple[str, ...], other: tuple[str, ...]) -> None:
    links = footer(content)
    for snippet in expected:
        assert snippet in links
    for snippet in other:
        assert snippet not in links


# German uses the same word.
FEEDBACK_LINK = '<a href="https://github.com/diefenbach/mampio/issues/new/choose">Feedback</a>'
CREDIT = {
    "en": 'Mampio is <a href="https://github.com/diefenbach/mampio">open source</a>, built with '
    '<a href="https://www.djangoproject.com/">Django</a>, <span class="nowrap"><span class="footer-egg" data-egg="Beep!" tabindex="0" role="img" aria-label="AI">🤖</span> '
    'and <span class="footer-egg" data-egg="Ba-dum!" tabindex="0" role="img" aria-label="love">❤️</span>.</span>',
    "de": 'Mampio ist <a href="https://github.com/diefenbach/mampio">Open Source</a>, gebaut mit '
    '<a href="https://www.djangoproject.com/">Django</a>, <span class="nowrap"><span class="footer-egg" data-egg="Beep!" tabindex="0" role="img" aria-label="KI">🤖</span> '
    'und <span class="footer-egg" data-egg="Bumbum!" tabindex="0" role="img" aria-label="Liebe">❤️</span>.</span>',
}
LINK_ORDER = {
    "en": ["Website", "Blog", "Help", "Documentation", "Roadmap", "Imprint", "Privacy", "Terms of use", "Feedback"],
    "de": ["Website", "Blog", "Hilfe", "Dokumentation", "Roadmap", "Impressum", "Datenschutz", "Nutzungsbedingungen", "Feedback"],
}
LANGUAGES = [("en", ENGLISH_FOOTER, GERMAN_FOOTER), ("de", GERMAN_FOOTER, ENGLISH_FOOTER)]


@pytest.mark.django_db
@pytest.mark.parametrize(("language", "expected", "other"), LANGUAGES)
@pytest.mark.parametrize(
    "url",
    [
        reverse("account_login"),
        reverse("account_signup"),
        reverse("account_reset_password"),
        reverse("account_email_verification_sent"),
        reverse("account_confirm_email", args=["unknown-key"]),
    ],
)
def test_signed_out_pages_link_to_the_legal_pages(client, url, language, expected, other):
    with browser_language(client, language):
        content = client.get(url).content.decode()

    assert_footer(content, expected, other)


@pytest.mark.django_db
@pytest.mark.parametrize(("language", "expected", "other"), LANGUAGES)
def test_signed_in_pages_link_to_the_legal_pages(
    client, user, shopping_list, language, expected, other
):
    client.force_login(user)

    for url in (reverse("mampio:home"), reverse("mampio:detail", args=[shopping_list.pk])):
        with browser_language(client, language):
            content = client.get(url).content.decode()
        assert_footer(content, expected, other)


@pytest.mark.django_db
@pytest.mark.parametrize("language", ["en", "de"])
def test_footer_offers_feedback_on_github_signed_out_and_signed_in(client, user, language):
    with browser_language(client, language):
        signed_out = client.get(reverse("account_login")).content.decode()
        client.force_login(user)
        signed_in = client.get(reverse("mampio:home")).content.decode()

    assert FEEDBACK_LINK in footer(signed_out)
    assert FEEDBACK_LINK in footer(signed_in)


@pytest.mark.django_db
@pytest.mark.parametrize("language", ["en", "de"])
def test_footer_says_what_mampio_is_built_with_and_lists_the_links_in_order(client, user, language):
    with browser_language(client, language):
        signed_out = client.get(reverse("account_login")).content.decode()
        client.force_login(user)
        signed_in = client.get(reverse("mampio:home")).content.decode()

    for content in (signed_out, signed_in):
        links = footer(content)
        assert CREDIT[language] in links
        nav = links.split("<nav", 1)[1].split("</nav>", 1)[0]
        assert re.findall(r'<a href="[^"]+">([^<]+)</a>', nav) == LINK_ORDER[language]
        assert 'href="https://docs.mampio.com/"' in nav


@pytest.mark.django_db
@pytest.mark.parametrize(("language", "expected", "other"), LANGUAGES)
def test_shared_recipe_page_links_to_the_legal_pages(client, user, language, expected, other):
    recipe = share_recipe(user, recipe_id=Recipe.objects.create(user=user, title="Soup").pk)

    with browser_language(client, language):
        content = client.get(reverse("recipe-public", args=[recipe.share_token])).content.decode()

    assert_footer(content, expected, other)


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("language", "notice"),
    [
        (
            "en",
            'By signing up you accept the <a href="https://mampio.com/terms.html">terms of use</a>. '
            'How we handle your data: <a href="https://mampio.com/privacy.html">privacy policy</a>.',
        ),
        (
            "de",
            'Mit der Registrierung akzeptierst du die '
            '<a href="https://mampio.com/de/nutzungsbedingungen.html">Nutzungsbedingungen</a>. '
            'Wie wir mit deinen Daten umgehen: '
            '<a href="https://mampio.com/de/datenschutz.html">Datenschutzerklärung</a>.',
        ),
    ],
)
def test_signup_form_links_to_the_terms_of_use_and_privacy_policy(client, language, notice):
    with browser_language(client, language):
        content = client.get(reverse("account_signup")).content.decode()

    form = content.split('<form method="post" action="/accounts/signup/"', 1)[1].split("</main>", 1)[0]
    assert notice in form


@pytest.mark.django_db
def test_signed_in_header_has_no_blog_link(client, user):
    client.force_login(user)

    content = client.get(reverse("mampio:home")).content.decode()

    header = content.split('<nav class="navbar', 1)[1].split("</nav>", 1)[0]
    assert "mampio.com/blog/" not in header
    assert footer(content).count("mampio.com/blog/") == 1
