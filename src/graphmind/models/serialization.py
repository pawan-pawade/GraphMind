"""Canonical JSON for CLI output and immutable assessment payloads."""

import json
from dataclasses import asdict, is_dataclass
from decimal import Decimal


def json_default(value: object) -> object:
    if isinstance(value, Decimal):
        return format(value, "f")
    if is_dataclass(value) and not isinstance(value, type):
        return asdict(value)
    raise TypeError(f"Cannot serialize {type(value).__name__} to JSON")


def canonical_json(value: object) -> str:
    return json.dumps(value, default=json_default, sort_keys=True, separators=(",", ":"), allow_nan=False)
