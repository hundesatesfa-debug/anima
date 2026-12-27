from __future__ import annotations

import json

from ..errors import EngineIssue, InputAdapterError
from ..ir import AnimationDocument
from .base import InputAdapter


class JsonAdapter(InputAdapter):
    name = "json"
    extensions = (".json",)

    def parse(self, source: str, *, source_path: str | None = None) -> AnimationDocument:
        try:
            value = json.loads(source)
        except json.JSONDecodeError as exc:
            raise InputAdapterError("Invalid JSON animation description", issues=[EngineIssue("INVALID_JSON", exc.msg, f"line {exc.lineno}, column {exc.colno}")]) from exc
        if not isinstance(value, dict):
            raise InputAdapterError("Animation JSON root must be an object")
        return AnimationDocument.from_dict(value)
