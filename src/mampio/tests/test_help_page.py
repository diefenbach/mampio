"""The help page: signed-in only, reached from the user menu, and its first section on connecting an AI assistant
or a script, with the token in the examples only once it is revealed."""

import re

import pytest
from django.urls import reverse, reverse_lazy
from rest_framework.authtoken.models import Token

from mampio.tests.language import browser_language

pytestmark = pytest.mark.django_db

HELP = reverse_lazy("mampio:help")
SETTINGS = reverse_lazy("mampio:settings")
PLACEHOLDER = "&lt;your-token&gt;"
CLIENT_TABS = [
    "Claude (web, desktop &amp; phone)",
    "Claude Code",
    "Codex",
    "ChatGPT",
    "Other MCP client",
    "REST API",
]


def _snippets(content: str) -> list[str]:
    return re.findall(r"<pre[^>]*>(.*?)</pre>", content, re.S)


def _assistants(content: str) -> str:
    return content.split('id="assistants"', 1)[1].split("</section>", 1)[0]


def test_help_page_requires_sign_in(client):
    response = client.get(HELP)

    assert response.status_code == 302
    assert response["Location"].startswith(reverse("account_login"))


def test_user_menu_links_to_the_help_page(client, user):
    client.force_login(user)

    content = client.get(reverse("mampio:recipes")).content.decode()

    menu = content.split('<ul class="dropdown-menu', 1)[1].split("</ul>", 1)[0]
    assert f'<a class="dropdown-item" href="{HELP}">' in menu
    assert ">Help</span>" in menu


def test_first_section_shows_one_tab_per_client(client, user):
    client.force_login(user)

    content = client.get(HELP).content.decode()

    assert "<h1" in content and ">Help</h1>" in content
    section = _assistants(content)
    assert "Connect an AI assistant" in section
    tabs = re.findall(r'<button class="nav-link[^"]*"[^>]*role="tab"[^>]*>([^<]+)</button>', section)
    assert tabs == CLIENT_TABS
    assert len(_snippets(section)) >= 6


def test_without_a_token_the_examples_show_a_placeholder_and_link_to_the_settings(client, user):
    client.force_login(user)

    section = _assistants(client.get(HELP).content.decode())

    assert "Replace &lt;your-token&gt; with your token once you have created one." in section
    assert f'href="{SETTINGS}#settings-api"' in section
    assert "Create or show your token in Settings" in section
    assert "data-api-token=" not in section


def test_with_a_token_the_examples_hold_it_only_once_revealed(client, user, other_user):
    key = Token.objects.create(user=user).key
    other = Token.objects.create(user=other_user).key
    client.force_login(user)

    content = client.get(HELP).content.decode()

    section = _assistants(content)
    snippets = _snippets(section)
    assert all(key not in snippet for snippet in snippets)
    assert all(PLACEHOLDER in snippet for snippet in snippets if "Authorization" in snippet or "TOKEN=" in snippet)
    # The token waits, masked, for the Show button; the page never holds another user's token.
    assert f'data-api-token="{key}"' in section
    assert "data-revealed" not in section
    assert other not in content
    assert f'href="{SETTINGS}#settings-api"' in section


def test_examples_name_the_real_addresses(client, user):
    client.force_login(user)

    content = client.get(HELP, secure=True).content.decode()

    assert "claude mcp add --transport http mampio https://testserver/mcp" in content
    assert "codex mcp add mampio --url https://testserver/mcp --bearer-token-env-var MAMPIO_TOKEN" in content
    assert "https://testserver/api/v1/schema/chatgpt/" in content
    assert "https://testserver/api/v1/" in content


def test_claude_on_the_web_opens_first_with_the_url_and_token_to_paste(client, user):
    client.force_login(user)

    section = _assistants(client.get(HELP, secure=True).content.decode())

    panes = re.findall(r'<div class="tab-pane([^"]*)" id="([^"]+)"', section)
    assert [pane for classes, pane in panes if "active" in classes] == ["api-client-claude-web"]
    assert re.findall(r'data-api-client="([^"]+)"[^>]*aria-selected="true"', section) == ["claude-web"]
    pane = section.split('id="api-client-claude-web"', 1)[1].split('<div class="tab-pane', 1)[0]
    # The copy buttons take a whole snippet, so each holds exactly what goes into one field of Claude's dialog.
    assert [re.sub(r"<[^>]+>", "", snippet) for snippet in _snippets(pane)] == [
        "https://testserver/mcp",
        PLACEHOLDER,
    ]
    assert f"<code><span data-api-token-slot>{PLACEHOLDER}</span></code>" in pane
    assert 'href="https://mampio.com/help/claude.html"' in pane
    copied = re.findall(r'data-api-copy-target="([^"]+)"', pane)
    assert copied == re.findall(r'<pre id="([^"]+)"', pane)


def test_claude_desktop_uses_the_connector_instead_of_a_local_bridge(client, user):
    client.force_login(user)

    section = _assistants(client.get(HELP).content.decode())

    assert "then works in the Claude web, desktop and phone apps." in section
    assert "mcp-remote" not in section
    assert "claude_desktop_config" not in section


def test_help_page_in_german(client, user):
    client.force_login(user)

    with browser_language(client, "de"):
        content = client.get(HELP).content.decode()

    assert ">Hilfe</h1>" in content
    assert "KI-Assistenten verbinden" in content
    assert ">Claude (Web, Desktop &amp; Handy)</button>" in content
    assert "funktioniert dann in den Claude-Apps für Web, Desktop und Handy." in content
    assert "Öffne „Einstellungen“ → „Plugins“ (oder „Konnektoren“) → „+“ und wähle „Benutzerdefinierten Konnektor hinzufügen“." in content
    assert 'href="https://mampio.com/de/hilfe/claude.html"' in content
    assert "Erstelle oder zeige dein Token in den Einstellungen" in content


def _shortcuts(content: str) -> dict[str, list[tuple[list[str], str]]]:
    """The shortcuts section as {group heading: [(keys, what they do), ...]}."""
    section = content.split('id="shortcuts"', 1)[1].split("</section>", 1)[0]
    groups = {}
    for heading, rows in re.findall(r"<h3[^>]*>(.*?)</h3>.*?<dl[^>]*>(.*?)</dl>", section, re.S):
        groups[heading] = [
            (re.findall(r"<kbd>(.*?)</kbd>", keys), text)
            for keys, text in re.findall(r"<dt>(.*?)</dt><dd>(.*?)</dd>", rows, re.S)
        ]
    return groups


def test_shortcuts_section_lists_the_keys_of_each_page(client, user):
    client.force_login(user)

    content = client.get(HELP).content.decode()

    assert "Keyboard shortcuts</h2>" in content
    assert _shortcuts(content) == {
        "Recipe": [(["C"], "Open the cooking mode")],
        "Cooking mode": [
            (["&larr;", "&rarr;"], "Previous or next step"),
            (["D"], "Done, on the last step: back to the recipe"),
            (["Esc"], "Leave the cooking mode"),
        ],
        "Shopping list and meal planner": [
            (["&uarr;", "&darr;"], "Move through the suggestions"),
            (["Enter"], "Pick the highlighted suggestion"),
            (["Esc"], "Close the suggestions"),
        ],
    }


def test_shortcuts_section_shows_the_german_keys_of_the_buttons(client, user):
    """The letters come from the same translations as the Cook and Done buttons, so German shows K and F."""
    client.force_login(user)

    with browser_language(client, "de"):
        content = client.get(HELP).content.decode()

    assert "Tastenkürzel</h2>" in content
    assert _shortcuts(content) == {
        "Rezept": [(["K"], "Kochmodus öffnen")],
        "Kochmodus": [
            (["&larr;", "&rarr;"], "Vorheriger oder nächster Schritt"),
            (["F"], "Fertig, im letzten Schritt: zurück zum Rezept"),
            (["Esc"], "Kochmodus verlassen"),
        ],
        "Einkaufsliste und Wochenplaner": [
            (["&uarr;", "&darr;"], "Durch die Vorschläge blättern"),
            (["Enter"], "Markierten Vorschlag übernehmen"),
            (["Esc"], "Vorschläge schließen"),
        ],
    }


def test_generated_pictures_are_explained_only_when_a_key_is_set_up(client, user, settings):
    client.force_login(user)

    settings.GEMINI_API_KEY = ""
    without_key = client.get(HELP).content.decode()
    settings.GEMINI_API_KEY = "key"
    with_key = client.get(HELP).content.decode()

    assert 'id="pictures"' not in without_key
    assert "at most 3 a day" in with_key


@pytest.mark.parametrize(("limit", "explained"), [(5, True), (0, False)])
def test_the_help_shows_the_users_own_picture_limit(client, user, settings, limit, explained):
    settings.GEMINI_API_KEY = "key"
    user.generated_pictures_per_day = limit
    user.save()
    client.force_login(user)

    content = client.get(HELP).content.decode()

    assert (f"at most {limit} a day" in content) is explained
    assert ('id="pictures"' in content) is explained


@pytest.mark.parametrize(("limit", "explained"), [(5, True), (0, False)])
def test_the_claude_tab_says_that_mampio_generates_the_pictures(client, user, settings, limit, explained):
    settings.GEMINI_API_KEY = "key"
    user.generated_pictures_per_day = limit
    user.save()
    client.force_login(user)

    def claude_tab() -> str:
        page = client.get(HELP).content.decode()
        return page.split('id="api-client-claude-web"')[1].split('id="api-client-claude-code"')[0]

    english = claude_tab()
    with browser_language(client, "de"):
        german = claude_tab()

    assert ("Claude cannot generate pictures itself." in english) is explained
    assert (f"Google Gemini and saves it, marked as AI-generated, up to {limit} a day per account." in english) is explained
    assert ("Claude kann selbst keine Bilder erzeugen." in german) is explained
    assert (f"bis zu {limit} am Tag pro Konto." in german) is explained
