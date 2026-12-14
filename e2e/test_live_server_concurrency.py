"""Harness test: the live server answers overlapping requests correctly.

With the in-memory SQLite test database, pytest-django hands the test thread's single connection to the live
server, whose threaded WSGI server ran each request in its own thread on that one connection. Two overlapping
requests (a fast double click on the servings buttons sends them) then raced on it and one page could come back
without its ingredients.
"""

from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from mampio.services import create_recipe


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
def test_overlapping_requests_to_the_live_server_all_see_the_ingredients(client, user, live_server):
    recipe = create_recipe(user, title="Curry", servings=4, ingredients=[{"name": "Tofu", "quantity": "400 g"}])
    client.force_login(user)
    session_cookie = f"sessionid={client.cookies['sessionid'].value}"

    def fetch(servings: int) -> str:
        request = Request(
            f"{live_server.url}/recipes/{recipe.pk}/?servings={servings}",
            headers={"Cookie": session_cookie, "HX-Request": "true", "HX-Target": "ingredients-section"},
        )
        try:
            with urlopen(request, timeout=10) as response:
                return response.read().decode()
        except HTTPError as error:
            return f"HTTP {error.code}"

    with ThreadPoolExecutor(max_workers=8) as pool:
        pages = list(pool.map(fetch, list(range(1, 9)) * 25))

    failures = [page if page.startswith("HTTP") else "page without ingredients" for page in pages if "Tofu" not in page]
    assert failures == []
