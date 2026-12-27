"""Safe JavaScript data adapter.

This deliberately accepts only a JSON-compatible object export. JavaScript is
not evaluated, so importing an animation cannot run arbitrary code.
"""

from __future__ import annotations

import json
import re

from ..errors import EngineIssue, InputAdapterError
from ..ir import AnimationDocument
from .base import InputAdapter


_EXPORT_RE = re.compile(r"(?:module\.exports\s*=|export\s+default)\s*(\{.*\})\s*;?\s*$", re.DOTALL)


class JavaScriptAdapter(InputAdapter):
    name = "javascript"
    extensions = (".js", ".mjs", ".cjs", ".ts")

    def parse(self, source: str, *, source_path: str | None = None) -> AnimationDocument:
        cleaned = re.sub(r"/\*.*?\*/", "", source, flags=re.DOTALL)
        cleaned = re.sub(r"(^|\s)//.*", r"\1", cleaned)
        match = _EXPORT_RE.search(cleaned.strip())
        if not match:
            raise InputAdapterError("JavaScript adapter expects `module.exports = { ... }` or `export default { ... }`", issues=[EngineIssue("JS_EXPORT_NOT_FOUND", "No supported data export was found", hint="Export one JSON-compatible animation object; executable JavaScript is intentionally not run.")])
        try:
            value = json.loads(match.group(1))
        except json.JSONDecodeError as exc:
            raise InputAdapterError("JavaScript export is not JSON-compatible", issues=[EngineIssue("INVALID_JS_DATA", exc.msg, f"line {exc.lineno}, column {exc.colno}", "Quote object keys and string values; remove trailing commas and expressions.")]) from exc
        return AnimationDocument.from_dict(value)
