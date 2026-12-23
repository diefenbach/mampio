"""Browser test of the recipe card that Claude shows in the chat, inside a minimal MCP Apps host.

The host page speaks the host's side of the protocol: it puts the card in a sandboxed frame with the content policy
the card declares, answers `ui/initialize` and hands over a real tool result.
"""

import json

import pytest
from playwright.sync_api import FrameLocator, Page, expect

from mampio.services import create_recipe, set_owned_recipe_image
from mampio.tests.gemini import png
from mampio.tests.mcp_client import rpc as rpc

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]

HOST = """<!DOCTYPE html><iframe id="card" sandbox="allow-scripts" style="width:360px;height:900px;border:0"></iframe>
<script>
  window.start = ({ html, context, recipeId, result }) => {
    const frame = document.getElementById("card");
    window.links = [];
    window.height = 0;
    const post = (message) => frame.contentWindow.postMessage({ jsonrpc: "2.0", ...message }, "*");
    window.addEventListener("message", ({ data }) => {
      if (data.method === "ui/initialize") {
        post({ id: data.id, result: { protocolVersion: "2026-01-26", hostInfo: { name: "test", version: "1" },
                                      hostCapabilities: {}, hostContext: context } });
      } else if (data.method === "ui/notifications/initialized") {
        post({ method: "ui/notifications/tool-input", params: { arguments: { recipe_id: recipeId } } });
        post({ method: "ui/notifications/tool-result", params: result });
      } else if (data.method === "ui/notifications/size-changed") {
        window.height = data.params.height;
      } else if (data.method === "ui/open-link") {
        window.links.push(data.params.url);
        post({ id: data.id, result: {} });
      }
    });
    frame.srcdoc = html;
  };
</script>"""


def show_card(page: Page, rpc, recipe_id: int, *, locale: str) -> tuple[FrameLocator, dict]:
    """Call get_recipe, render its card as a host would, and return the card's frame and the result."""
    [tool] = [tool for tool in rpc("tools/list")["tools"] if tool["name"] == "get_recipe"]
    [resource] = rpc("resources/read", {"uri": tool["_meta"]["ui"]["resourceUri"]})["contents"]
    result = rpc("tools/call", {"name": "get_recipe", "arguments": {"recipe_id": recipe_id}})
    domains = " ".join(resource["_meta"]["ui"]["csp"]["resourceDomains"])
    policy = (f"default-src 'none'; script-src 'unsafe-inline' {domains}; style-src 'unsafe-inline' {domains}; "
              f"img-src data: {domains}")
    html = resource["text"].replace("<head>", f'<head><meta http-equiv="Content-Security-Policy" content="{policy}">', 1)
    page.set_content(HOST)
    page.evaluate("options => window.start(options)", {
        "html": html, "recipeId": recipe_id, "result": result, "context": {"locale": locale, "theme": "dark"},
    })
    return page.frame_locator("#card"), result


def test_the_card_shows_the_recipe_and_opens_it_in_mampio(page, rpc, user):
    recipe = create_recipe(
        user, title="Linsensuppe <b>scharf</b>", servings=4, preparation_minutes=35,
        ingredients=[{"name": f"Zutat {number}", "quantity": f"{number} g"} for number in range(1, 13)],
    )
    set_owned_recipe_image(user, recipe_id=recipe.pk, data=png((1200, 900)))

    card, _ = show_card(page, rpc, recipe.pk, locale="de-DE")

    expect(card.get_by_role("heading", name="Linsensuppe <b>scharf</b>")).to_be_visible()
    picture = card.get_by_role("img", name="Linsensuppe")
    expect(picture).to_be_visible()
    expect(picture).to_have_js_property("naturalWidth", 600)
    expect(card.get_by_text("4 Portionen")).to_be_visible()
    expect(card.get_by_text("35 Min.")).to_be_visible()
    expect(card.get_by_text("Zutat 8")).to_be_visible()
    expect(card.get_by_text("Zutat 9")).to_have_count(0)
    page.wait_for_function("window.height > 300")
    collapsed = page.evaluate("window.height")

    card.get_by_role("button", name="Alle 12 Zutaten zeigen").click()

    expect(card.get_by_text("Zutat 12")).to_be_visible()
    page.wait_for_function("height => window.height > height", arg=collapsed)
    card.get_by_role("link", name="In Mampio öffnen").click()
    page.wait_for_function("window.links.length === 1")
    assert page.evaluate("window.links") == [f"https://app.mampio.com/recipes/{recipe.pk}/"]


def test_a_failed_call_shows_its_reason_in_english_for_other_locales(page, rpc):
    card, result = show_card(page, rpc, 999999, locale="fr-FR")

    reason = json.loads(result["content"][0]["text"].partition(": ")[2])["message"]
    expect(card.get_by_text(reason)).to_be_visible()
    expect(card.get_by_role("link", name="Open in Mampio")).to_be_visible()
    expect(card.get_by_role("img")).to_have_count(0)
