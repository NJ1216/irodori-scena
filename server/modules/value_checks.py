"""Small type checks for values read from provider responses, saved settings and metadata."""
from __future__ import annotations

from typing import Any


def is_int(value: Any, minimum: int | None = None) -> bool:
    """A real integer (a bool is not one), at least minimum when given."""
    return isinstance(value, int) and not isinstance(value, bool) and (minimum is None or value >= minimum)


def as_dict(value: Any) -> dict[str, Any]:
    """The value when it is a dict, else an empty dict."""
    return value if isinstance(value, dict) else {}
