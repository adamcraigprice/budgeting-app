"""Fixtures for import tests. The CSV files in fixtures/ are fake data in BMO's, CIBC's and
Wealthsimple's documented layouts, not yet checked against real exports."""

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
def cibc_bank_csv():
    return fixture_bytes("cibc_bank.csv")


@pytest.fixture
def cibc_credit_card_csv():
    return fixture_bytes("cibc_credit_card.csv")


@pytest.fixture
def wealthsimple_cash_csv():
    return fixture_bytes("wealthsimple_cash.csv")


@pytest.fixture
def wealthsimple_investment_csv():
    return fixture_bytes("wealthsimple_investment.csv")


@pytest.fixture
def chequing(alice):
    return banking.create_account(Actor.for_user(alice), name="Chequing", type="chequing")


@pytest.fixture
def mastercard(alice):
    return banking.create_account(Actor.for_user(alice), name="Mastercard", type="credit_card")


@pytest.fixture
def wealthsimple_activity_csv():
    return fixture_bytes("wealthsimple_activity.csv")


@pytest.fixture
def qtrade_activity_xls():
    return fixture_bytes("qtrade_activity.xls")


@pytest.fixture
def disnat_activity_xlsx():
    return fixture_bytes("disnat_activity.xlsx")
