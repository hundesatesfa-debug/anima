"""Names used by editor tooling and examples for the safe Python adapter.

The runtime adapter parses these calls as data and does not import or execute
this module. Keeping the tiny API documented makes AI-generated Python inputs
predictable while preserving the security boundary.
"""

from typing import Any


def animation(value: dict[str, Any]) -> dict[str, Any]:
    return value


def document(value: dict[str, Any]) -> dict[str, Any]:
    return value
