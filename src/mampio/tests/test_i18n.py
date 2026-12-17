"""English by default and German translations of the pages."""

import datetime

import pytest
from django.urls import reverse
from rest_framework.authtoken.models import Token
from accounts.models import DeviceToken
from mampio.models import IdempotencyRecord, ShoppingItem, ShoppingList
from project.settings import base as base_settings
from mampio.tests.language import browser_language


@pytest.mark.django_db
def test_interface_is_english_by_default(client, user):
    client.force_login(user)

    response = client.get(reverse("mampio:home"))

    content = response.content.decode()
    assert response.status_code == 200
    assert 'lang="en"' in content
    assert "Shopping lists" in content
    assert "See all lists" in content
    assert "See all recipes" in content
    assert "Overview" in content
    assert 'aria-label="kai@example.com"' in content
    assert "New list" in content
    assert "New recipe" in content
    assert "Einkaufslisten" not in content
    assert "Übersicht" not in content
    assert "Alle Listen ansehen" not in content
    assert reverse("mampio:list") == "/lists/"
    assert reverse("mampio:create") == "/lists/new/"


@pytest.mark.django_db
def test_german_translation_is_available(client, user, shopping_list):
    client.force_login(user)

    with browser_language(client, "de"):
        home = client.get(reverse("mampio:home"))
        overview = client.get(reverse("mampio:list"))
    home_content = home.content.decode()
    overview_content = overview.content.decode()
    assert 'lang="de"' in home_content
    assert "Alle Listen ansehen" in home_content
    assert "Alle Rezepte ansehen" in home_content
    assert "Neue Liste" in home_content
    assert "Neues Rezept" in home_content
    assert "Übersicht" in home_content
    assert 'aria-label="kai@example.com"' in home_content
    assert "Einkaufslisten" in overview_content
    assert "Neue Liste" in overview_content
    assert "Bearbeiten" in overview_content
    assert "Fertig" in overview_content

    with browser_language(client, "de"):
        detail = client.get(reverse("mampio:detail", args=[shopping_list.pk]))
    detail_content = detail.content.decode()
    assert "Einkaufslisten" in detail_content
    assert "Artikel" in detail_content
    assert "Menge" in detail_content
    assert "Hinzufügen" in detail_content
    assert "Erledigte ausblenden" in detail_content

    with browser_language(client, "de"):
        edit = client.get(reverse("mampio:update", args=[shopping_list.pk]))
    edit_content = edit.content.decode()
    assert "Liste bearbeiten" in edit_content
    assert "Titel" in edit_content
    assert "Datum" in edit_content
    assert ">Abbrechen</span>" in edit_content


@pytest.mark.django_db
def test_article_management_uses_the_active_language(client, user):
    client.force_login(user)

    english = client.get(reverse("mampio:articles")).content.decode()
    assert "<h1" in english and "Articles" in english
    assert "These articles are offered in the dropdown when you add an item to a shopping list." in english
    assert " Edit articles</a>" in client.get(reverse("mampio:settings")).content.decode()

    with browser_language(client, "de"):
        german = client.get(reverse("mampio:articles")).content.decode()
        settings_page = client.get(reverse("mampio:settings")).content.decode()
    assert "Artikel" in german
    assert "Diese Artikel werden im Dropdown angeboten, wenn du einer Einkaufsliste einen Eintrag hinzufügst." in german
    assert " Artikel bearbeiten</a>" in settings_page


@pytest.mark.django_db
def test_login_page_uses_the_active_language(client):
    english = client.get(reverse("account_login")).content.decode()
    assert "Sign in" in english
    assert "Email" in english

    with browser_language(client, "de"):
        german = client.get(reverse("account_login")).content.decode()
    assert "Anmelden" in german
    assert "E-Mail" in german
    assert "Konto erstellen" in german


@pytest.mark.django_db
def test_recipe_pages_use_the_active_language(client, user):
    client.force_login(user)

    english = client.get(reverse("mampio:recipes")).content.decode()
    assert "Recipes" in english
    assert "New recipe" in english
    overview = client.get(reverse("mampio:list")).content.decode()
    assert ">Recipes</span>" in overview
    assert f'href="{reverse("mampio:list")}"' in overview
    assert ">Shopping lists</span>" in overview

    with browser_language(client, "de"):
        german = client.get(reverse("mampio:recipes")).content.decode()
        overview = client.get(reverse("mampio:list")).content.decode()
    assert "Rezepte" in german
    assert "Neues Rezept" in german
    assert ">Rezepte</span>" in overview
    assert ">Einkaufslisten</span>" in overview


@pytest.mark.django_db
def test_import_page_uses_the_active_language(client, user):
    client.force_login(user)

    english = client.get(reverse("mampio:import-json")).content.decode()
    assert "Import JSON" in english
    assert "Paste one shopping list, one recipe, or several of either." in english
    assert "A title, a date, and items. Each item has a name and a quantity." in english
    assert "A title. Add ingredients, steps, or nutrition when you have them." in english

    with browser_language(client, "de"):
        german = client.get(reverse("mampio:import-json")).content.decode()
    assert "JSON importieren" in german
    assert "Füge eine Einkaufsliste, ein Rezept oder mehrere davon ein." in german
    assert "Ein Titel, ein Datum und Artikel." in german
    assert "Zutaten, Schritte oder Nährwerte kannst du ergänzen." in german


@pytest.mark.django_db
def test_export_page_uses_the_active_language(client, user):
    client.force_login(user)

    english = client.get(reverse("mampio:export-json")).content.decode()
    assert "Export JSON" in english
    assert "Choose the shopping lists and recipes to download as JSON." in english
    assert " Export JSON</a>" in client.get(reverse("mampio:settings")).content.decode()

    with browser_language(client, "de"):
        german = client.get(reverse("mampio:export-json")).content.decode()
        settings_page = client.get(reverse("mampio:settings")).content.decode()
    assert "JSON exportieren" in german
    assert "Wähle die Einkaufslisten und Rezepte, die du als JSON herunterladen willst." in german
    assert " JSON exportieren</a>" in settings_page


@pytest.mark.django_db
def test_list_and_recipe_status_messages_use_the_active_language(client, user):
    client.force_login(user)

    with browser_language(client, "de"):
        created_list = client.post(
            reverse("mampio:create"),
            {"title": "Markt", "date": "2026-11-01"},
            follow=True,
        )
        created_recipe = client.post(
            reverse("mampio:recipe-create"),
            {"title": "Suppe", "description": "", "image_url": ""},
            follow=True,
        )
    assert "Einkaufsliste erstellt." in created_list.content.decode()
    assert "Rezept erstellt." in created_recipe.content.decode()


@pytest.mark.django_db
def test_api_errors_are_english_and_can_be_german(client, user):
    token = Token.objects.create(user=user)
    shopping_list = ShoppingList.objects.create(user=user, title="Week")
    headers = {"HTTP_AUTHORIZATION": f"Bearer {token.key}"}
    import_url = reverse("shopping-list-import-json")
    reorder_url = reverse("shopping-list-reorder", args=[shopping_list.pk])

    english_import = client.post(import_url, {"title": "nope"}, content_type="application/json", **headers)
    assert english_import.status_code == 400
    assert english_import.json()["detail"] == "Expected a list or {'lists': [...]}."

    with browser_language(client, "de"):
        german_import = client.post(
            import_url,
            {"title": "nope"},
            content_type="application/json",
            **headers,
        )
    assert german_import.json()["detail"] == "Erwartet wird eine Liste oder {'lists': [...]}."

    english_reorder = client.post(reorder_url, {"item_ids": [999999]}, content_type="application/json", **headers)
    assert english_reorder.json()["detail"] == "Invalid order."

    with browser_language(client, "de"):
        german_reorder = client.post(
            reorder_url,
            {"item_ids": [999999]},
            content_type="application/json",
            **headers,
        )
    assert german_reorder.json()["detail"] == "Ungültige Reihenfolge."


@pytest.mark.django_db
def test_delete_completed_modal_uses_german_plural(client, user):
    shopping_list = ShoppingList.objects.create(user=user, title="Test")
    for name in ("A", "B", "C", "D"):
        ShoppingItem.objects.create(shopping_list=shopping_list, name=name, checked=True)
    client.force_login(user)

    with browser_language(client, "de"):
        content = client.get(reverse("mampio:detail", args=[shopping_list.pk])).content.decode()

    assert "Alle 4 erledigten Artikel auf dieser Liste werden dauerhaft gelöscht." in content


@pytest.fixture
def production_language(settings):
    """Use the production default language; the test settings default to English."""
    settings.LANGUAGE_CODE = base_settings.LANGUAGE_CODE


@pytest.mark.django_db
@pytest.mark.parametrize("accept_language", ["en", "en-US,en;q=0.9", "en-GB"])
def test_english_browser_gets_the_english_interface(client, user, production_language, accept_language):
    client.force_login(user)

    content = client.get(reverse("mampio:home"), HTTP_ACCEPT_LANGUAGE=accept_language).content.decode()

    assert '<html lang="en">' in content
    assert "See all lists" in content
    assert "Alle Listen ansehen" not in content


@pytest.mark.django_db
@pytest.mark.parametrize("accept_language", ["de", "de-DE,de;q=0.9,en;q=0.8", "fr-FR,fr;q=0.9", "xx", None])
def test_german_and_unsupported_browser_languages_get_german(client, user, production_language, accept_language):
    client.force_login(user)
    headers = {} if accept_language is None else {"HTTP_ACCEPT_LANGUAGE": accept_language}

    content = client.get(reverse("mampio:home"), **headers).content.decode()

    assert '<html lang="de">' in content
    assert "Alle Listen ansehen" in content
    assert "See all lists" not in content


@pytest.mark.django_db
def test_login_page_follows_the_browser_language(client, production_language):
    english = client.get(reverse("account_login"), HTTP_ACCEPT_LANGUAGE="en").content.decode()
    german = client.get(reverse("account_login"), HTTP_ACCEPT_LANGUAGE="de").content.decode()

    assert "Sign in" in english and "Anmelden" not in english
    assert "Anmelden" in german


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("accept_language", "expected", "unexpected"),
    [("en", "1 November 2026", "Nov. 1, 2026"), ("de", "1. November 2026", "Nov. 1, 2026")],
)
def test_list_date_follows_the_browser_language(client, user, production_language, accept_language, expected, unexpected):
    ShoppingList.objects.create(user=user, title="Market", date=datetime.date(2026, 11, 1))
    client.force_login(user)

    content = client.get(reverse("mampio:list"), HTTP_ACCEPT_LANGUAGE=accept_language).content.decode()

    assert expected in content
    assert unexpected not in content


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("accept_language", "expected", "unexpected"),
    [("en", ["14 Dec 2026", "20 Dec 2026"], "12/14/2026"), ("de", ["14.12.2026", "20.12.2026"], "14 Dec 2026")],
)
def test_planner_dates_follow_the_browser_language(
    client, user, production_language, accept_language, expected, unexpected
):
    client.force_login(user)

    content = client.get(
        reverse("mampio:planner"), {"week": "2026-12-14"}, HTTP_ACCEPT_LANGUAGE=accept_language
    ).content.decode()

    assert all(day in content for day in expected)
    assert unexpected not in content


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("accept_language", "expected", "unexpected"),
    [("en", "Wednesday December 16", "Mittwoch"), ("de", "Mittwoch 16. Dezember", "Wednesday")],
)
def test_home_today_follows_the_browser_language(
    client, user, production_language, monkeypatch, accept_language, expected, unexpected
):
    monkeypatch.setattr("mampio.views.timezone.localdate", lambda: datetime.date(2026, 12, 16))
    client.force_login(user)

    content = client.get(reverse("mampio:home"), HTTP_ACCEPT_LANGUAGE=accept_language).content.decode()

    assert expected in content
    assert unexpected not in content


@pytest.mark.django_db
@pytest.mark.parametrize("request_kind, german", [
    ("cursor", "Das ist kein Sync-Cursor."),
    ("expired", "Der Sync-Cursor ist abgelaufen. Synchronisiere alles neu."),
    ("revoke", "Diese Anfrage kam nicht mit einem Zugangstoken der App."),
    ("key", "Ein Idempotency-Key besteht aus 1 bis 255 sichtbaren ASCII-Zeichen."),
    ("reused", "Dieser Idempotency-Key wurde schon für eine andere Anfrage benutzt."),
    ("running", "Eine Anfrage mit diesem Idempotency-Key läuft noch. Versuche es gleich noch einmal."),
    ("delete", "Das Passwort ist nicht korrekt."),
])
def test_app_api_errors_can_be_german(client, user, request_kind, german):
    personal = Token.objects.create(user=user)
    token = DeviceToken.issue(user)
    headers = {"Authorization": f"Bearer {token}"}
    shopping_list = ShoppingList.objects.create(user=user, title="Week")
    add_item = f"/api/v1/shopping-lists/{shopping_list.pk}/add-item/"
    IdempotencyRecord.objects.create(user=user, key="running", fingerprint="0" * 64)
    client.post(add_item, {"name": "Milk"}, content_type="application/json", headers={**headers, "Idempotency-Key": "used"})

    with browser_language(client, "de"):
        if request_kind == "cursor":
            response = client.get("/api/v1/sync/changes/", {"since": "x"}, headers=headers)
        elif request_kind == "expired":
            response = client.get("/api/v1/sync/changes/", {"since": "2000-01-01T00:00:00+00:00"}, headers=headers)
        elif request_kind == "revoke":
            response = client.delete("/api/v1/auth/token/", headers={"Authorization": f"Bearer {personal.key}"})
        elif request_kind == "delete":
            response = client.post("/api/v1/account/delete/", {"confirmation": "wrong"},
                                   content_type="application/json", headers=headers)
        else:
            key = {"key": "ä", "reused": "used", "running": "running"}[request_kind]
            response = client.post(add_item, {"name": "Bread"}, content_type="application/json",
                                   headers={**headers, "Idempotency-Key": key})

    assert response.json()["detail"] == german
