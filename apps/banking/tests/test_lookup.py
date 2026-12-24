import pytest

from apps.banking import services
from apps.banking.lookup import accounts_called
from apps.core.audit import Actor


@pytest.fixture
def accounts(alice):
    actor = Actor.for_user(alice)
    return {
        key: services.create_account(actor, **fields)
        for key, fields in {
            "bmo": {
                "name": "Everyday",
                "type": "chequing",
                "institution_name": "Bank of Montreal",
            },
            "card": {"name": "BMO Mastercard", "type": "credit_card"},
            "cibc": {"name": "CIBC Smart", "type": "chequing"},
            "cash": {"name": "Wallet", "type": "other"},
        }.items()
    }


@pytest.mark.parametrize(
    "said, keys",
    [
        ("BMO", {"bmo", "card"}),
        ("my BMO account", {"bmo", "card"}),
        ("bmo chequing", {"bmo"}),
        ("my cibc account", {"cibc"}),
        ("chequing", {"bmo", "cibc"}),
        ("credit card", {"card"}),
        ("wallet", {"cash"}),
        ("everyday", {"bmo"}),
        ("RBC", set()),
        ("cibc credit card", set()),
        ("my account", set()),  # says nothing about which
        ("", set()),
    ],
)
def test_accounts_go_by_their_bank_name_or_type(alice, bob, accounts, said, keys):
    services.create_account(Actor.for_user(bob), name="BMO CIBC wallet", type="chequing")
    assert {a.pk for a in accounts_called(alice, said)} == {accounts[key].pk for key in keys}
