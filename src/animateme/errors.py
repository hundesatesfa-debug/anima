"""Typed errors shared by adapters, validation, and rendering."""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class EngineIssue:
    code: str
    message: str
    path: str = "$"
    hint: str | None = None
    severity: str = "error"
    details: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        result = {
            "code": self.code,
            "message": self.message,
            "path": self.path,
            "severity": self.severity,
        }
        if self.hint:
            result["hint"] = self.hint
        if self.details:
            result["details"] = self.details
        return result


class AnimateMeError(Exception):
    """Base exception with machine-readable issues."""

    def __init__(self, message: str, *, issues: list[EngineIssue] | None = None):
        super().__init__(message)
        self.issues = issues or [EngineIssue("ENGINE_ERROR", message)]


class InputAdapterError(AnimateMeError):
    pass


class ValidationError(AnimateMeError):
    pass


class CapabilityError(AnimateMeError):
    pass


class RenderError(AnimateMeError):
    pass


class ProviderError(AnimateMeError):
    pass


class ProductionError(AnimateMeError):
    pass
