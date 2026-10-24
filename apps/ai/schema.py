"""A small strict JSON Schema checker for tool-call arguments and JSON answers. It understands
the subset our tool schemas use (type, properties, required, additionalProperties, enum, items,
minItems/maxItems, minimum/maximum, minLength/maxLength) and rejects anything it doesn't know,
so a schema can't silently go unchecked. Objects are closed unless a schema says otherwise."""

KNOWN_KEYS = {
    "type",
    "description",
    "properties",
    "required",
    "additionalProperties",
    "enum",
    "items",
    "minItems",
    "maxItems",
    "minimum",
    "maximum",
    "minLength",
    "maxLength",
}


class SchemaError(ValueError):
    """The value doesn't match the schema. The message names the path, never the value."""


def _type_ok(expected, value):
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "string":
        return isinstance(value, str)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, int | float) and not isinstance(value, bool)
    if expected == "null":
        return value is None
    raise SchemaError(f"unsupported type {expected!r}")


def validate(schema, value, path="$"):
    unknown = set(schema) - KNOWN_KEYS
    if unknown:
        raise SchemaError(f"{path}: unsupported schema keywords {sorted(unknown)}")
    expected = schema.get("type")
    if expected is not None:
        types = expected if isinstance(expected, list) else [expected]
        if not any(_type_ok(t, value) for t in types):
            raise SchemaError(f"{path}: expected {'/'.join(types)}")
    if "enum" in schema and value not in schema["enum"]:
        raise SchemaError(f"{path}: not one of the allowed values")
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        for name in schema.get("required", []):
            if name not in value:
                raise SchemaError(f"{path}: missing {name!r}")
        extra = set(value) - set(properties)
        if extra and schema.get("additionalProperties", False) is False:
            raise SchemaError(f"{path}: unexpected {sorted(extra)}")
        for name, item in value.items():
            if name in properties:
                validate(properties[name], item, f"{path}.{name}")
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            raise SchemaError(f"{path}: too few items")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            raise SchemaError(f"{path}: too many items")
        if "items" in schema:
            for index, item in enumerate(value):
                validate(schema["items"], item, f"{path}[{index}]")
    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            raise SchemaError(f"{path}: too short")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            raise SchemaError(f"{path}: too long")
    if isinstance(value, int | float) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            raise SchemaError(f"{path}: below the minimum")
        if "maximum" in schema and value > schema["maximum"]:
            raise SchemaError(f"{path}: above the maximum")
