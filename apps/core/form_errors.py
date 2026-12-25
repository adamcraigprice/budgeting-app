"""Plain words for what Django's own form errors say in a programmer's ("Ensure this value is less
than or equal to 100."). CoreConfig.ready gives them to every form field, so this module mustn't
import a form: one made before that keeps Django's words."""

from decimal import Decimal


class AtLeast(str):
    """Worded for the limit it's given: "Enter an amount above zero." for a cent."""

    def __mod__(self, params):
        limit = params["limit_value"]
        if limit == 0:
            return "Enter zero or more."
        if limit == Decimal("0.01"):
            return "Enter an amount above zero."
        return super().__mod__(params)


PLAIN_ERRORS = {
    "min_value": AtLeast("Enter %(limit_value)s or more."),
    "max_value": "Enter %(limit_value)s or less.",
    "max_length": "Use %(limit_value)s characters or fewer (this has %(show_value)s).",
    "max_decimal_places": "Use %(max)s decimal places or fewer.",
    "max_digits": "That number is too long.",
    "max_whole_digits": "That number is too big.",
}
