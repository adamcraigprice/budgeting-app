"""Money conventions: Decimal amounts with 2 places and a currency code beside every amount."""

from django.db import models


class Currency(models.TextChoices):
    CAD = "CAD", "CAD"
    USD = "USD", "USD"


def money_field(**kwargs):
    """A DecimalField sized for every amount in the app (14 digits, 2 places)."""
    return models.DecimalField(max_digits=14, decimal_places=2, **kwargs)


def currency_field(**kwargs):
    kwargs.setdefault("default", Currency.CAD)
    return models.CharField(max_length=3, choices=Currency.choices, **kwargs)
