"""Convert the original manifest type vocabulary into JSON Schema."""

from math import isfinite
from typing import Any

from jsonschema import Draft202012Validator


def json_copy(value: Any, ancestors=None):
    """Copy JSON-compatible data without coercing keys, arrays or nonfinite numbers."""
    if value is None or type(value) in (str, bool, int):
        return value
    if type(value) is float and isfinite(value):
        return value
    if type(value) not in (dict, list):
        raise ValueError("Expected finite JSON values.")
    if ancestors is None:
        ancestors = set()
    if id(value) in ancestors:
        raise ValueError("Circular JSON value.")
    ancestors.add(id(value))
    try:
        if type(value) is list:
            return [json_copy(item, ancestors) for item in value]
        if any(not isinstance(key, str) for key in value):
            raise ValueError("JSON object keys must be strings.")
        return {key: json_copy(item, ancestors) for key, item in value.items()}
    finally:
        ancestors.remove(id(value))


def type_schema(kind):
    if not isinstance(kind, str):
        raise ValueError("Legacy manifest field types must be strings.")
    if kind in ("string", "number", "integer", "boolean", "object", "array", "null"):
        return {"type": kind}
    if kind in ("any", "json"):
        return {}
    if kind.startswith("array<") and kind.endswith(">"):
        return {"type": "array", "items": type_schema(kind[6:-1])}
    raise ValueError(f"Unsupported legacy manifest type: {kind}")


def legacy_schema(fields, *, output=False):
    if fields is None:
        fields = {}
    if not isinstance(fields, dict):
        raise ValueError("Legacy manifest fields must be an object.")
    properties = {}
    required = []
    for name, definition in fields.items():
        if not isinstance(name, str) or not isinstance(definition, dict):
            raise ValueError("Malformed legacy manifest field.")
        schema = type_schema(definition.get("type", "any"))
        if definition.get("nullable", False) is True:
            schema = {"anyOf": [schema, {"type": "null"}]}
        if isinstance(definition.get("description"), str):
            schema["description"] = definition["description"]
        properties[name] = schema
        if definition.get("required", output):
            required.append(name)
    return {"type": "object", "properties": properties,
            "required": required, "additionalProperties": output}


def validate_legacy_action(action, verb_def):
    if not isinstance(action, dict) or not isinstance(action.get("verb"), str):
        return {"valid": False, "error": "Expected an action with a verb."}
    if not verb_def:
        return {"valid": False, "error": f"Unknown verb: {action['verb']}"}
    params = action.get("params", {})
    if not isinstance(params, dict):
        return {"valid": False, "error": "Expected a parameter object."}
    try:
        json_copy(params)
        fields = verb_def.get("params") or {}
        for name, definition in fields.items():
            if definition.get("required") and name not in params:
                return {"valid": False, "error": f"Missing required param: {name}"}
        unknown = sorted(set(params) - set(fields))
        if unknown:
            return {"valid": False, "error": f"Unknown param: {unknown[0]}"}
        validator = Draft202012Validator(legacy_schema(fields))
        error = next(validator.iter_errors(params), None)
        if error:
            path = ".".join(str(part) for part in error.absolute_path) or "params"
            return {"valid": False, "error": f"Invalid param {path}: {error.message}"}
    except (ValueError, TypeError, AttributeError) as error:
        return {"valid": False, "error": str(error)}
    return {"valid": True}
