"""Shopping list grouping: one card per department, open items first, a count and a done marker per group."""

import re

import pytest
from django.urls import reverse

from mampio.models import ShoppingItem
from mampio.services import create_shopping_list


@pytest.fixture
def week(user):
    return create_shopping_list(
        user,
        title="Week",
        date="2026-11-29",
        items=[
            {"name": "Tomaten", "quantity": "500 g", "department": "produce"},
            {"name": "Gurke", "quantity": "1", "department": "produce", "checked": True},
            {"name": "Zwiebeln", "quantity": "2", "department": "produce"},
            {"name": "Hafermilch", "quantity": "1 l", "department": "dairy", "checked": True},
            {"name": "Batterien", "quantity": "4"},
        ],
    )


def _group(html, department):
    match = re.search(rf'<section class="department-group[^"]*" data-department="{department}".*?</section>', html, re.S)
    assert match, department
    return match.group(0)


def _names(group_html):
    return re.findall(r'<span class="item-name">([^<]+)</span>', group_html)


@pytest.mark.django_db
def test_open_items_come_before_completed_ones_within_a_department(client, user, week):
    client.force_login(user)
    html = client.get(reverse("mampio:detail", args=[week.pk])).content.decode()
    assert _names(_group(html, "produce")) == ["Tomaten", "Zwiebeln", "Gurke"]


@pytest.mark.django_db
def test_each_department_shows_its_item_count(client, user, week):
    client.force_login(user)
    html = client.get(reverse("mampio:detail", args=[week.pk])).content.decode()
    assert re.search(r'class="department-count"[^>]*>\s*3\s*<', _group(html, "produce"))
    assert re.search(r'class="department-count"[^>]*>\s*1\s*<', _group(html, ""))


@pytest.mark.django_db
def test_a_department_with_only_completed_items_is_marked_done(client, user, week):
    client.force_login(user)
    html = client.get(reverse("mampio:detail", args=[week.pk])).content.decode()
    assert "department-done" in _group(html, "dairy")
    assert "department-done" not in _group(html, "produce")


@pytest.mark.django_db
def test_toggling_an_item_returns_the_regrouped_list(client, user, week):
    client.force_login(user)
    tomaten = ShoppingItem.objects.get(shopping_list=week, name="Tomaten")
    response = client.post(reverse("mampio:item-toggle", args=[week.pk, tomaten.pk]), HTTP_HX_REQUEST="true")
    html = response.content.decode()
    assert response.status_code == 200
    assert _names(_group(html, "produce")) == ["Zwiebeln", "Tomaten", "Gurke"]
    assert "department-done" in _group(html, "dairy")
