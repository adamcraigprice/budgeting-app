"""Fixtures for import tests. The CSV files in fixtures/ are fake data in BMO's documented layouts,
not yet checked against a real export."""

from pathlib import Path

import pytest

from apps.banking import services as banking
from apps.core.audit import Actor

FIXTURES = Path(__file__).parent / "fixtures"


def fixture_bytes(name):
    return (FIXTURES / name).read_bytes()


@pytest.fixture
def bmo_bank_csv():
    return fixture_bytes("bmo_bank.csv")


@pytest.fixture
def bmo_credit_card_csv():
    return fixture_bytes("bmo_credit_card.csv")


@pytest.fixture
def chequing(alice):
    return banking.create_account(Actor.for_user(alice), name="Chequing", type="chequing")


@pytest.fixture
def mastercard(alice):
    return banking.create_account(Actor.for_user(alice), name="Mastercard", type="credit_card")
