"""The editor side bar as rendered by every page that includes it."""

import re

import pytest
from django.urls import reverse

from mampio.models import ShoppingList
from mampio.services import create_recipe

SAVE = re.compile(r'<button type="submit" form="([\w-]+)" class="btn btn-primary"><i [^>]*></i> ([^<]+)</button>')


def side_bar_pages(user):
    shopping_list = ShoppingList.objects.create(user=user, title="Market")
    recipe = create_recipe(user, title="Soup")
    return {
        reverse("mampio:articles"): "Save",
        reverse("mampio:departments"): "Save",
        reverse("mampio:recipe-update", args=[recipe.pk]): "Save",
        reverse("mampio:update", args=[shopping_list.pk]): "Save",
        reverse("mampio:recipe-create"): "Create",
        reverse("mampio:create"): "Create",
    }


@pytest.mark.django_db
def test_side_bar_saves_the_form_of_its_page_and_shows_no_template_source(client, user):
    client.force_login(user)
    for url, label in side_bar_pages(user).items():
        content = client.get(url).content.decode()
        # The side bar and the change pill each submit the page's own form.
        saves = SAVE.findall(content)
        assert len(saves) >= 2, url
        form_ids = set(re.findall(r'<form id="([\w-]+)"', content))
        for form_id, text in saves:
            assert form_id in form_ids, url
            assert text.strip() == label, url
        # A template comment that spans lines must not reach the page as text.
        assert not re.search(r"\{#|#\}|\{%|%\}", content), url
