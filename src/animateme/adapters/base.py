from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path

from ..errors import EngineIssue, InputAdapterError
from ..ir import AnimationDocument


class InputAdapter(ABC):
    extensions: tuple[str, ...] = ()
    name = "abstract"

    @abstractmethod
    def parse(self, source: str, *, source_path: str | None = None) -> AnimationDocument:
        raise NotImplementedError


class AdapterRegistry:
    def __init__(self) -> None:
        self._by_extension: dict[str, InputAdapter] = {}

    def register(self, adapter: InputAdapter) -> None:
        for extension in adapter.extensions:
            self._by_extension[extension.lower()] = adapter

    def for_path(self, path: str | Path) -> InputAdapter:
        extension = Path(path).suffix.lower()
        try:
            return self._by_extension[extension]
        except KeyError as exc:
            supported = ", ".join(sorted(self._by_extension))
            raise InputAdapterError(f"No adapter is registered for {extension or '<no extension>'}", issues=[EngineIssue("UNSUPPORTED_INPUT_FORMAT", f"No adapter is registered for {extension or '<no extension>'}", hint=f"Supported extensions: {supported}")]) from exc

    def parse_file(self, path: str | Path) -> AnimationDocument:
        path = Path(path)
        if not path.is_file():
            raise InputAdapterError(f"Input file not found: {path}")
        adapter = self.for_path(path)
        try:
            return adapter.parse(path.read_text(encoding="utf-8"), source_path=str(path))
        except InputAdapterError:
            raise
        except Exception as exc:
            raise InputAdapterError(f"Could not parse {path.name} with {adapter.name}: {exc}") from exc
