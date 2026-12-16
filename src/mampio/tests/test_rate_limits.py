"""Rate limits: per user on the REST API, per client IP for anonymous API requests."""

import pytest
from django.urls import reverse
from rest_framework.authtoken.models import Token
from rest_framework.throttling import SimpleRateThrottle

pytestmark = pytest.mark.django_db

START = 1_800_000_000.0
LISTS_URL = "shopping-list-list"


@pytest.fixture
def clock(mocker):
    """Freeze the throttles' clock at START; tests move it by setting `return_value`."""
    return mocker.patch.object(SimpleRateThrottle, "timer", return_value=START)


def bearer(user):
    return {"HTTP_AUTHORIZATION": f"Bearer {Token.objects.create(user=user).key}"}


def test_the_121st_api_request_in_a_minute_is_refused_with_retry_after(client, user, other_user, clock):
    headers = bearer(user)
    for _ in range(120):
        assert client.get(reverse(LISTS_URL), **headers).status_code == 200

    clock.return_value = START + 15
    response = client.get(reverse(LISTS_URL), **headers)

    assert response.status_code == 429
    assert response["Retry-After"] == "45"
    assert client.get(reverse(LISTS_URL), **bearer(other_user)).status_code == 200

    clock.return_value = START + 60.01
    assert client.get(reverse(LISTS_URL), **headers).status_code == 200


def test_the_daily_api_limit_holds_until_the_first_request_of_the_day_expires(client, user, clock):
    headers = bearer(user)
    # One request every 0.6 seconds stays under the minute limit: 5000 requests take 50 minutes.
    for n in range(5000):
        clock.return_value = START + n * 0.6
        assert client.get(reverse(LISTS_URL), **headers).status_code == 200, n

    clock.return_value = START + 86_400 - 1
    response = client.get(reverse(LISTS_URL), **headers)
    assert response.status_code == 429
    assert response["Retry-After"] == "1"

    clock.return_value = START + 86_400 + 0.01
    assert client.get(reverse(LISTS_URL), **headers).status_code == 200


def test_anonymous_api_requests_are_limited_per_forwarded_client_ip(client, clock):
    # Only the API docs and schema answer anonymous requests; the other endpoints refuse them with 401 first.
    # nginx appends the address it saw to X-Forwarded-For; whatever the client wrote before it is not trusted.
    first = {"HTTP_X_FORWARDED_FOR": "198.51.100.7, 203.0.113.1"}
    for _ in range(30):
        assert client.get(reverse("swagger-ui"), **first).status_code == 200

    assert client.get(reverse("swagger-ui"), **first).status_code == 429
    assert client.get(reverse("swagger-ui"), HTTP_X_FORWARDED_FOR="198.51.100.8, 203.0.113.1").status_code == 429
    assert client.get(reverse("swagger-ui"), HTTP_X_FORWARDED_FOR="203.0.113.2").status_code == 200

