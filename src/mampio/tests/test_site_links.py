"""Links from the app to the mampio.com website: the blog in the header and the footer on every page."""

import pytest
from django.urls import reverse

from mampio.tests.language import browser_language

ENGLISH_FOOTER = (
    'href="https://mampio.com/"',
    'href="https://mampio.com/imprint.html"',
    "Legal notice & privacy",
)
GERMAN_FOOTER = (
    'href="https://mampio.com/de/"',
    'href="https://mampio.com/de/impressum.html"',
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
    assert other[0] not in links and other[1] not in links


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
@pytest.mark.parametrize(
    ("language", "blog", "other"),
    [
        ("en", "https://mampio.com/blog/", "https://mampio.com/de/blog/"),
        ("de", "https://mampio.com/de/blog/", "https://mampio.com/blog/"),
    ],
)
def test_signed_in_header_links_to_the_blog_in_the_active_language(
    client, user, language, blog, other
):
    client.force_login(user)

    with browser_language(client, language):
        content = client.get(reverse("mampio:home")).content.decode()

    header = content.split('<nav class="navbar', 1)[1].split("</nav>", 1)[0]
    assert f'href="{blog}"' in header
    assert f'href="{other}"' not in content


@pytest.mark.django_db
def test_signed_out_pages_have_no_blog_link(client):
    content = client.get(reverse("account_login")).content.decode()

    assert "mampio.com/blog/" not in content
    assert "mampio.com/de/blog/" not in content
