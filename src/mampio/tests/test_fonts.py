"""The app serves its typefaces itself, so no page makes the browser contact Google Fonts."""

import re

import pytest
from django.contrib.staticfiles import finders
from django.urls import reverse

pytestmark = pytest.mark.django_db


def test_pages_do_not_load_anything_from_google_fonts(client, user):
    pages = [client.get(reverse("account_login"))]
    client.force_login(user)
    pages.append(client.get(reverse("mampio:home")))

    for response in pages:
        html = response.content.decode()
        assert "fonts.googleapis.com" not in html
        assert "fonts.gstatic.com" not in html


def test_the_stylesheet_declares_both_typefaces_from_font_files_in_static():
    css_path = finders.find("mampio/mampio.css")
    assert css_path
    css = open(css_path, encoding="utf-8").read()

    families = set(re.findall(r'@font-face\s*{[^}]*font-family:\s*"([^"]+)"', css))
    assert families == {"Fraunces", "Nunito"}
    for url in re.findall(r"url\(([^)]+\.woff2)\)", css):
        assert finders.find(f"mampio/{url}"), url
