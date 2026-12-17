"""Minimal JSON-schema-subset validator used to check every AI response before it is stored."""


class SchemaError(ValueError):
    pass


def validate(data, schema, path="$"):
    t = schema.get("type")
    types = {"object": dict, "array": list, "string": str, "number": (int, float), "integer": int, "boolean": bool}
    if t:
        if t == "number" and isinstance(data, bool):
            raise SchemaError(f"{path}: expected number")
        if not isinstance(data, types[t]) or (t == "integer" and isinstance(data, bool)):
            raise SchemaError(f"{path}: expected {t}")
    if "enum" in schema and data not in schema["enum"]:
        raise SchemaError(f"{path}: {data!r} not in {schema['enum']}")
    if t == "string":
        if len(data) > schema.get("maxLength", 5000):
            raise SchemaError(f"{path}: too long")
        if len(data) < schema.get("minLength", 0):
            raise SchemaError(f"{path}: too short")
    if t in ("number", "integer"):
        if "minimum" in schema and data < schema["minimum"]:
            raise SchemaError(f"{path}: below minimum")
        if "maximum" in schema and data > schema["maximum"]:
            raise SchemaError(f"{path}: above maximum")
    if t == "object":
        for key in schema.get("required", []):
            if key not in data:
                raise SchemaError(f"{path}: missing '{key}'")
        for key, sub in schema.get("properties", {}).items():
            if key in data:
                validate(data[key], sub, f"{path}.{key}")
    if t == "array":
        if len(data) > schema.get("maxItems", 50):
            raise SchemaError(f"{path}: too many items")
        for i, item in enumerate(data):
            validate(item, schema.get("items", {}), f"{path}[{i}]")
    return data
