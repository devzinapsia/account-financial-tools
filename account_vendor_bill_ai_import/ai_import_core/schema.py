"""Invoice JSON schema: loading, provider dialects and validation.

The canonical schema lives in ``../data/invoice_schema.json``. It is written
in the subset of JSON Schema that the three providers accept in strict /
structured-output mode: every object has ``additionalProperties: false`` and
lists all its properties in ``required``; optional values are nullable
through type arrays (``["string", "null"]``); no numeric or length
constraints.

``validate`` is a small dependency-free validator for exactly that subset
(``jsonschema`` is not part of Odoo 19's requirements).
"""

import copy
import json
import os
import re

SCHEMA_VERSION = "1"
SCHEMA_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "invoice_schema.json")

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_JSON_TYPES = {
    "object": dict,
    "array": list,
    "string": str,
    "boolean": bool,
    "null": type(None),
}

_schema_cache = None


def load_schema():
    """Return a fresh copy of the canonical invoice schema."""
    global _schema_cache
    if _schema_cache is None:
        with open(SCHEMA_PATH, encoding="utf-8") as schema_file:
            _schema_cache = json.load(schema_file)
    return copy.deepcopy(_schema_cache)


CLAUDE_MAX_UNION_PARAMETERS = 16
EMPTY_STRING_NOTE = " Empty string when absent."


def to_claude_dialect(schema):
    """Adapt the canonical schema to Claude's structured-output limits.

    Claude accepts at most 16 parameters with union types (``anyOf`` or type
    arrays) per request. The canonical schema has many more nullable fields,
    so for Claude:

    - nullable strings become plain strings where ``""`` means "absent" (their
      ``format`` is dropped, since ``""`` is not a date); ``restore_nulls``
      turns them back into null after parsing;
    - nullable numbers stay nullable, written as ``anyOf`` (documented for
      Claude), which keeps the union count under the limit.
    """
    schema = copy.deepcopy(schema)

    def rewrite(node):
        if not isinstance(node, dict):
            return node
        if "properties" in node:
            for name, child in node["properties"].items():
                node["properties"][name] = rewrite(child)
        if "items" in node:
            node["items"] = rewrite(node["items"])
        node_type = node.get("type")
        if isinstance(node_type, list) and "null" in node_type and len(node_type) == 2:
            value_type = next(t for t in node_type if t != "null")
            if value_type == "string":
                new_node = {k: v for k, v in node.items() if k not in ("type", "format")}
                new_node["type"] = "string"
                new_node["description"] = node.get("description", "") + EMPTY_STRING_NOTE
                return new_node
            branch = {k: v for k, v in node.items() if k not in ("type", "description", "title")}
            branch["type"] = value_type
            new_node = {k: node[k] for k in ("description", "title") if k in node}
            new_node["anyOf"] = [branch, {"type": "null"}]
            return new_node
        return node

    return rewrite(schema)


def count_union_parameters(schema):
    """Number of parameters using ``anyOf`` or type arrays (Claude's limit is 16)."""
    count = 0

    def walk(node):
        nonlocal count
        if not isinstance(node, dict):
            return
        if "anyOf" in node or isinstance(node.get("type"), list):
            count += 1
        for child in node.get("properties", {}).values():
            walk(child)
        if "items" in node:
            walk(node["items"])
        for branch in node.get("anyOf", []):
            walk(branch)

    walk(schema)
    return count


def restore_nulls(data, schema=None):
    """Turn ``""`` back into None wherever the canonical schema allows null strings.

    Used on Claude answers (see ``to_claude_dialect``). Returns ``data``.
    """
    schema = schema or load_schema()

    def walk(value, node):
        if isinstance(value, dict):
            for name, child in node.get("properties", {}).items():
                if name not in value:
                    continue
                child_type = child.get("type")
                if isinstance(child_type, list) and "string" in child_type and "null" in child_type:
                    if isinstance(value[name], str) and not value[name].strip():
                        value[name] = None
                else:
                    walk(value[name], child)
        elif isinstance(value, list) and "items" in node:
            for item in value:
                walk(item, node["items"])

    walk(data, schema)
    return data


def _type_matches(value, expected):
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    return isinstance(value, _JSON_TYPES[expected])


def validate(data, schema=None):
    """Validate ``data`` against the invoice schema.

    :return: list of error strings (empty when valid). Paths use dots, e.g.
        ``lines.2.subtotal``.
    """
    schema = schema or load_schema()
    errors = []

    def check(value, node, path):
        expected = node.get("type")
        if "anyOf" in node:
            branch_errors = []
            for branch in node["anyOf"]:
                sub_errors = []
                _check_into(value, branch, path, sub_errors)
                if not sub_errors:
                    return
                branch_errors.extend(sub_errors)
            errors.append("%s: does not match any allowed type" % (path or "$"))
            return
        types = expected if isinstance(expected, list) else [expected] if expected else []
        if types and not any(_type_matches(value, t) for t in types):
            errors.append("%s: expected %s" % (path or "$", "/".join(types)))
            return
        if value is None:
            return
        if "enum" in node and value not in node["enum"]:
            errors.append("%s: value %r not allowed" % (path or "$", value))
        if node.get("format") == "date" and isinstance(value, str) and not _DATE_RE.match(value):
            errors.append("%s: expected a YYYY-MM-DD date" % (path or "$"))
        if isinstance(value, dict):
            properties = node.get("properties", {})
            for name in node.get("required", []):
                if name not in value:
                    errors.append("%s: missing required field" % _join(path, name))
            if node.get("additionalProperties") is False:
                for name in value:
                    if name not in properties:
                        errors.append("%s: unexpected field" % _join(path, name))
            for name, child in properties.items():
                if name in value:
                    check(value[name], child, _join(path, name))
        elif isinstance(value, list) and "items" in node:
            for index, item in enumerate(value):
                check(item, node["items"], _join(path, str(index)))

    def _check_into(value, node, path, sink):
        saved = list(errors)
        del errors[:]
        check(value, node, path)
        sink.extend(errors)
        errors[:] = saved

    check(data, schema, "")
    return errors


def _join(path, name):
    return "%s.%s" % (path, name) if path else name
