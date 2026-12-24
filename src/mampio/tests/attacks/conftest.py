"""The people of the attack tests: a victim and an attacker, both ordinary users with one record of every kind."""

import pytest
from django.test import Client

from mampio.tests.attacks.helpers import Records, create_records, signed_in


@pytest.fixture
def victim(other_user, media_folder) -> Records:
    """The user whose records the attacker is after."""
    return create_records(other_user, "VictimSecret")


@pytest.fixture
def attacker(user, media_folder) -> Records:
    """An ordinary user who knows the IDs of the victim's records."""
    return create_records(user, "Mallory")


@pytest.fixture
def attacker_client(attacker) -> Client:
    """The attacker's browser, signed in."""
    return signed_in(attacker.user)


@pytest.fixture
def victim_client(victim) -> Client:
    """The victim's browser, signed in."""
    return signed_in(victim.user)
