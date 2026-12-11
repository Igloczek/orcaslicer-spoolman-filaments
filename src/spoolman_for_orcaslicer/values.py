"""Values between Spoolman extra fields and OrcaSlicer settings."""

from __future__ import annotations

import json
import re
from typing import Any


def decode_extra(value: Any) -> Any:
    """Spoolman extra values are JSON, sometimes encoded more than once."""
    for _ in range(3):
        if not isinstance(value, str):
            break
        try:
            value = json.loads(value)
        except ValueError:
            break
    return value


def canonical(value: Any) -> Any:
    """A profile value in one form, whatever its JSON shape (["250"], "250", 250, '"text"')."""
    if isinstance(value, list):
        if len(value) != 1:
            return [canonical(v) for v in value]
        value = value[0]
    if not isinstance(value, str):
        return value
    text, stripped = value, value.strip()
    if len(stripped) >= 2 and stripped[0] == stripped[-1] == '"':
        try:
            text = json.loads(stripped)
        except ValueError:
            text = stripped[1:-1]
    try:
        number = float(text.strip())
        return int(number) if number.is_integer() else number
    except (TypeError, ValueError):
        return text


def encode_extra(field_def: dict, value: Any) -> str | None:
    """A profile value as a Spoolman extra field of that field's type; None when it doesn't fit."""
    kind = field_def.get("field_type")
    if isinstance(value, list) and kind == "text" and len(value) != 1:
        return json.dumps(json.dumps(value, separators=(",", ":")))
    value = canonical(value)
    if isinstance(value, str) and value.strip().endswith("%") and kind in ("integer", "float"):
        value = canonical(value.strip()[:-1])
    if value in (None, "", "nil"):
        return None
    try:
        if kind == "integer":
            value = int(float(value))
        elif kind == "float":
            value = float(value)
        elif kind == "boolean":
            value = str(value).strip().lower() in ("1", "1.0", "true", "yes", "on")
        elif kind == "choice":
            if str(value) not in (field_def.get("choices") or []):
                return None
            value = str(value)
        else:
            value = str(value)
    except (TypeError, ValueError):
        return None
    return json.dumps(value)


def as_setting(value: Any) -> str:
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def first_value(serialized: str | None) -> str:
    """First element of an OrcaSlicer serialized option ('"PLA";"PETG"', 'PLA', '1.2,1.3')."""
    text = (serialized or "").strip()
    if text.startswith('"'):
        match = re.match(r'"((?:[^"\\]|\\.)*)"', text)
        if match:
            return match.group(1).replace('\\"', '"').replace("\\\\", "\\")
    return re.split(r"[;,]", text, maxsplit=1)[0].strip()
