"""Links from the app to the mampio.com website: the blog in the header."""

import pytest
from django.urls import reverse
from django.utils import translation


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

    with translation.override(language):
        content = client.get(reverse("mampio:home")).content.decode()

    header = content.split('<nav class="navbar', 1)[1].split("</nav>", 1)[0]
    assert f'href="{blog}"' in header
    assert f'href="{other}"' not in content


@pytest.mark.django_db
def test_signed_out_pages_have_no_blog_link(client):
    content = client.get(reverse("account_login")).content.decode()

    assert "mampio.com/blog/" not in content
    assert "mampio.com/de/blog/" not in content
