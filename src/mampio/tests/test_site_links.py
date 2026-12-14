"""Links from the app to the mampio.com website: the footer on every page, with the blog and the legal notice."""

import pytest
from django.urls import reverse

from mampio.tests.language import browser_language

ENGLISH_FOOTER = (
    'href="https://mampio.com/"',
    'href="https://mampio.com/imprint.html"',
    'href="https://mampio.com/blog/"',
    "Legal notice & privacy",
)
GERMAN_FOOTER = (
    'href="https://mampio.com/de/"',
    'href="https://mampio.com/de/impressum.html"',
    'href="https://mampio.com/de/blog/"',
    "Impressum & Datenschutz",
)


def footer(content: str) -> str:
    assert content.count('<footer class="app-footer">') == 1
    return content.split('<footer class="app-footer">', 1)[1].split("</footer>", 1)[0]


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("language", "expected", "other"),
    [("en", ENGLISH_FOOTER, GERMAN_FOOTER), ("de", GERMAN_FOOTER, ENGLISH_FOOTER)],
)
def test_login_page_links_to_the_website_and_its_legal_notice(client, language, expected, other):
    with browser_language(client, language):
        content = client.get(reverse("account_login")).content.decode()

    links = footer(content)
    for snippet in expected:
        assert snippet in links
    for snippet in other[:3]:
        assert snippet not in links


@pytest.mark.django_db
@pytest.mark.parametrize(("language", "expected"), [("en", ENGLISH_FOOTER), ("de", GERMAN_FOOTER)])
def test_signed_in_pages_link_to_the_website_and_its_legal_notice(
    client, user, shopping_list, language, expected
):
    client.force_login(user)

    for url in (reverse("mampio:home"), reverse("mampio:detail", args=[shopping_list.pk])):
        with browser_language(client, language):
            content = client.get(url).content.decode()
        links = footer(content)
        for snippet in expected:
            assert snippet in links


@pytest.mark.django_db
def test_signed_in_header_has_no_blog_link(client, user):
    client.force_login(user)

    content = client.get(reverse("mampio:home")).content.decode()

    header = content.split('<nav class="navbar', 1)[1].split("</nav>", 1)[0]
    assert "mampio.com/blog/" not in header
    assert footer(content).count("mampio.com/blog/") == 1
