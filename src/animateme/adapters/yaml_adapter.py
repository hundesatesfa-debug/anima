from __future__ import annotations

import json

from ..errors import EngineIssue, InputAdapterError
from ..ir import AnimationDocument
from .base import InputAdapter


class YamlAdapter(InputAdapter):
    name = "yaml"
    extensions = (".yaml", ".yml")

    def parse(self, source: str, *, source_path: str | None = None) -> AnimationDocument:
        try:
            import yaml  # type: ignore
        except ImportError as exc:
            raise InputAdapterError("YAML input requires the optional PyYAML dependency", issues=[EngineIssue("YAML_DEPENDENCY_MISSING", "Install the YAML extra with: pip install 'animateme[yaml]'", hint="Use JSON if installing dependencies is not possible.")]) from exc
        try:
            value = yaml.safe_load(source)
        except yaml.YAMLError as exc:
            raise InputAdapterError("Invalid YAML animation description", issues=[EngineIssue("INVALID_YAML", str(exc))]) from exc
        if not isinstance(value, dict):
            raise InputAdapterError("Animation YAML root must be a mapping")
        return AnimationDocument.from_dict(value)
