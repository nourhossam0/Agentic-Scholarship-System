"""Validate LLM-generated tool arguments against the ORIGINAL MCP input schema.

The MCP schema is never modified. The validator:
* removes optional arguments whose value is null / "null" / "None" / "" (null means "not given",
  it is never turned into a string);
* applies only unambiguous type repairs ("20" -> 20 for integers, "true" -> True for booleans,
  "Germany" -> ["Germany"] for a list of strings, case-only enum differences) and REPORTS each one,
  so the evaluation can count them as argument errors of the model;
* rejects everything else (unknown argument, wrong type, missing required argument, value not
  in enum) with messages the LLM can use to correct its call.
Range checks (minimum, maxLength, ...) are left to the server, which returns invalid_input.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

_NULL_STRINGS = {"", "null", "none", "nil", "undefined"}


@dataclass
class ValidationOutcome:
    arguments: dict[str, Any]
    errors: list[str] = field(default_factory=list)
    repairs: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def resolve(schema: dict, root: dict) -> tuple[dict, bool]:
    """Return (effective schema, nullable) for a property: follows $ref and anyOf[X, null]."""
    nullable = False
    if "$ref" in schema:
        name = schema["$ref"].rsplit("/", 1)[-1]
        schema = {**root.get("$defs", {}).get(name, {}), **{k: v for k, v in schema.items() if k != "$ref"}}
    if "anyOf" in schema:
        options = [s for s in schema["anyOf"] if s.get("type") != "null"]
        nullable = len(options) < len(schema["anyOf"])
        if len(options) == 1:
            inner, inner_null = resolve(options[0], root)
            merged = {**{k: v for k, v in schema.items() if k != "anyOf"}, **inner}
            return merged, nullable or inner_null
        return schema, nullable
    return schema, nullable or schema.get("type") == "null"


def _check(value: Any, schema: dict, root: dict, path: str, out: ValidationOutcome) -> Any:
    schema, _ = resolve(schema, root)
    if "anyOf" in schema:  # several non-null alternatives (e.g. str | int | float): accept any match
        for option in schema["anyOf"]:
            if option.get("type") == "null":
                continue
            probe = ValidationOutcome({})
            candidate = _check(value, option, root, path, probe)
            if probe.ok and not probe.repairs:
                return candidate
        allowed = sorted({o.get("type", "object") for o in schema["anyOf"] if o.get("type") != "null"})
        out.errors.append(f"{path}: expected one of {allowed}, got {type(value).__name__}")
        return value
    t = schema.get("type")
    if "enum" in schema:
        if value in schema["enum"]:
            return value
        if isinstance(value, str):
            match = [e for e in schema["enum"] if isinstance(e, str) and e.lower() == value.strip().lower()]
            if match:
                out.repairs.append(f"{path}: '{value}' -> '{match[0]}' (enum case)")
                return match[0]
        out.errors.append(f"{path}: '{value}' is not one of {schema['enum']}")
        return value
    if t == "integer":
        if isinstance(value, bool):
            out.errors.append(f"{path}: expected integer, got boolean")
        elif isinstance(value, int):
            return value
        elif isinstance(value, float) and value.is_integer():
            out.repairs.append(f"{path}: {value} -> {int(value)} (float to integer)")
            return int(value)
        elif isinstance(value, str) and re.fullmatch(r"\s*-?\d+\s*", value):
            out.repairs.append(f"{path}: string '{value}' -> integer")
            return int(value)
        else:
            out.errors.append(f"{path}: expected integer, got {type(value).__name__} {value!r}")
        return value
    if t == "number":
        if isinstance(value, bool):
            out.errors.append(f"{path}: expected number, got boolean")
        elif isinstance(value, (int, float)):
            return value
        elif isinstance(value, str) and re.fullmatch(r"\s*-?\d+(\.\d+)?\s*", value):
            out.repairs.append(f"{path}: string '{value}' -> number")
            return float(value) if "." in value else int(value)
        else:
            out.errors.append(f"{path}: expected number, got {type(value).__name__} {value!r}")
        return value
    if t == "boolean":
        if isinstance(value, bool):
            return value
        if isinstance(value, str) and value.strip().lower() in {"true", "false"}:
            out.repairs.append(f"{path}: string '{value}' -> boolean")
            return value.strip().lower() == "true"
        out.errors.append(f"{path}: expected boolean true/false, got {type(value).__name__} {value!r}")
        return value
    if t == "string":
        if isinstance(value, str):
            return value
        out.errors.append(f"{path}: expected text, got {type(value).__name__} {value!r}")
        return value
    if t == "array":
        if isinstance(value, str) and schema.get("items", {}).get("type") in ("string", None):
            out.repairs.append(f"{path}: single value '{value}' -> ['{value}']")
            value = [value]
        if not isinstance(value, list):
            out.errors.append(f"{path}: expected a list, got {type(value).__name__}")
            return value
        items = schema.get("items", {})
        return [_check(v, items, root, f"{path}[{i}]", out) for i, v in enumerate(value)]
    if t == "object" or "properties" in schema:
        if not isinstance(value, dict):
            out.errors.append(f"{path}: expected an object, got {type(value).__name__}")
            return value
        if "properties" in schema:
            return _check_object(value, schema, root, path, out)
        return value
    return value  # no type information: accept as is


def _check_object(value: dict, schema: dict, root: dict, path: str, out: ValidationOutcome) -> dict:
    props = schema.get("properties", {})
    required = set(schema.get("required", []))
    clean: dict[str, Any] = {}
    for key, v in value.items():
        where = f"{path}.{key}" if path else key
        if key not in props:
            out.errors.append(f"{where}: unknown argument (allowed: {', '.join(props)})")
            continue
        _, nullable = resolve(props[key], root)
        is_null = v is None or (isinstance(v, str) and v.strip().lower() in _NULL_STRINGS)
        if is_null:
            if key in required and not nullable:
                out.errors.append(f"{where}: required, cannot be empty")
            elif v is not None:
                out.repairs.append(f"{where}: '{v}' treated as not given")
            continue  # optional null = omit
        clean[key] = _check(v, props[key], root, where, out)
    for key in required:
        if key not in clean and not any(e.startswith(f"{path}.{key}" if path else key) for e in out.errors):
            out.errors.append(f"{(path + '.') if path else ''}{key}: required argument is missing")
    return clean


def validate_arguments(arguments: Any, schema: dict) -> ValidationOutcome:
    out = ValidationOutcome({})
    if not isinstance(arguments, dict):
        out.errors.append(f"arguments must be a JSON object, got {type(arguments).__name__}")
        return out
    out.arguments = _check_object(arguments, schema, schema, "", out)
    return out


def llm_view(schema: dict, hidden: set[str] = frozenset()) -> dict:
    """Simplified copy of an MCP schema for the model's tool list.

    Ollama's tool format keeps only type / items / description / enum per property, so anyOf,
    $ref and numeric limits would be silently lost. This view flattens them into plain types and
    moves limits and defaults into the description. Server-controlled arguments (e.g. student_id)
    are hidden. Validation still uses the original schema."""
    props, required = {}, []
    for name, raw in schema.get("properties", {}).items():
        if name in hidden:
            continue
        s, _ = resolve(raw, schema)
        p: dict[str, Any] = {}
        if "anyOf" in s:
            p["type"] = [o.get("type", "object") for o in s["anyOf"] if o.get("type") != "null"]
        else:
            p["type"] = s.get("type", "object" if "properties" in s else "string")
        if p["type"] == "array":
            item, _ = resolve(s.get("items", {}), schema)
            p["items"] = {"type": item.get("type", "string")}
            if "enum" in item:
                p["items"]["enum"] = item["enum"]
        if "enum" in s:
            p["enum"] = s["enum"]
        notes = []
        for key, label in (("minimum", ">="), ("exclusiveMinimum", ">"), ("maximum", "<="), ("minItems", "min items"),
                           ("maxItems", "max items"), ("pattern", "pattern")):
            if key in s:
                notes.append(f"{label} {s[key]}")
        if "default" in raw and raw["default"] not in (None, [], {}):
            notes.append(f"default {raw['default']}")
        if p["type"] == "object" and "properties" in s:
            notes.append("keys: " + ", ".join(f"{k} ({resolve(v, schema)[0].get('type', 'any')})" for k, v in s["properties"].items()))
        desc = (raw.get("description") or s.get("description") or "").strip()
        p["description"] = (desc + (" [" + "; ".join(notes) + "]" if notes else "")).strip()
        props[name] = p
        if name in schema.get("required", []):
            required.append(name)
    return {"type": "object", "properties": props, "required": required}
