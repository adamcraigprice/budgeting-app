from decimal import Decimal

from django import template

from apps.core.money import Currency

register = template.Library()


@register.filter
def money(value):
    """A Decimal as 1,234.50 (always 2 places, never through float). None stays empty."""
    if value is None or value == "":
        return ""
    return f"{Decimal(value).quantize(Decimal('0.01')):,}"


@register.filter
def signed_money(value):
    """Like `money`, with a minus sign before the dollar sign: −$1,234.50. None stays empty."""
    if value is None or value == "":
        return ""
    value = Decimal(value)
    sign = "−" if value < 0 else ""
    return f"{sign}${abs(value).quantize(Decimal('0.01')):,}"


@register.filter
def in_currency(value, currency):
    """`signed_money`, with the currency after it when it isn't Canadian dollars: $1,234.50,
    −$12.00 USD. None stays empty."""
    text = signed_money(value)
    return f"{text} {currency}" if text and currency != Currency.CAD else text


@register.filter
def percent(value):
    """A percentage with a real minus sign: 33.3%, −50.0%. None stays empty."""
    return "" if value is None or value == "" else f"{value}%".replace("-", "−")


@register.filter
def quantity(value):
    """A share count or price without trailing zeros or an exponent: 10, 0.5, 30.125. None
    stays empty."""
    if value is None or value == "":
        return ""
    value = Decimal(value).normalize()
    return f"{value:,f}"
