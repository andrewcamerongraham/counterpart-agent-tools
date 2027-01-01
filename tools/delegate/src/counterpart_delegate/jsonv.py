# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""JSON values, and typed reads that never trust their shape."""

import json
from typing import cast

type Json = None | bool | int | float | str | list[Json] | dict[str, Json]
type JsonObject = dict[str, Json]


def loads(data: str | bytes) -> Json:
    """Decode a JSON value with the default decoder and no custom hooks."""
    return cast(Json, json.loads(data))


def loads_object(text: str) -> JsonObject:
    """Parse text that must hold one JSON object.

    Args:
        text: The JSON text.

    Returns:
        The parsed object.

    Raises:
        ValueError: The text is not JSON, or its value is not an object.
    """
    value = loads(text)
    if not isinstance(value, dict):
        msg = "the JSON value is not an object"
        raise ValueError(msg)
    return value


def dumps(value: Json) -> str:
    """Return compact JSON text for a value."""
    return json.dumps(value)


def obj(value: Json) -> JsonObject:
    """Return the value when it is an object, else an empty object."""
    return value if isinstance(value, dict) else {}


def items(value: Json) -> list[Json]:
    """Return the value when it is an array, else an empty array."""
    return value if isinstance(value, list) else []


def text(value: Json) -> str | None:
    """Return the value when it is a string, else None."""
    return value if isinstance(value, str) else None


def integer(value: Json) -> int | None:
    """Return the value when it is an integer (not a boolean), else None."""
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def number(value: Json) -> float | None:
    """Return the value as a float when it is a number (not a boolean), else None."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def strings(value: Json) -> list[str]:
    """Return the string members of an array, in order."""
    return [member for member in items(value) if isinstance(member, str)]


def string_map(value: Json) -> dict[str, str]:
    """Return the string-valued members of an object."""
    return {
        key: member for key, member in obj(value).items() if isinstance(member, str)
    }
