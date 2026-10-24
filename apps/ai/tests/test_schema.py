import pytest

from apps.ai.schema import SchemaError, validate

SCHEMA = {
    "type": "object",
    "properties": {
        "category": {"type": "string", "enum": ["dining", "groceries"]},
        "amount": {"type": "number", "minimum": 0},
        "ids": {"type": "array", "items": {"type": "integer"}, "maxItems": 2},
        "note": {"type": ["string", "null"], "maxLength": 5},
    },
    "required": ["category"],
}


@pytest.mark.parametrize(
    "value",
    [
        {"category": "dining"},
        {"category": "groceries", "amount": 4.5, "ids": [1, 2], "note": None},
        {"category": "dining", "note": "short"},
    ],
)
def test_valid(value):
    validate(SCHEMA, value)


@pytest.mark.parametrize(
    "value",
    [
        [],
        {},
        {"category": "rent"},
        {"category": "dining", "extra": 1},
        {"category": "dining", "amount": -1},
        {"category": "dining", "amount": True},
        {"category": "dining", "ids": [1, 2, 3]},
        {"category": "dining", "ids": [1.5]},
        {"category": "dining", "note": "too long"},
    ],
)
def test_invalid(value):
    with pytest.raises(SchemaError):
        validate(SCHEMA, value)


def test_unknown_keywords_are_refused_not_ignored():
    with pytest.raises(SchemaError, match="unsupported"):
        validate({"type": "string", "pattern": "^a"}, "a")


def test_errors_never_include_the_value():
    with pytest.raises(SchemaError) as caught:
        validate(SCHEMA, {"category": "4111111111111111"})
    assert "4111" not in str(caught.value)
