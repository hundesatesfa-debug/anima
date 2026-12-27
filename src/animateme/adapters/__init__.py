"""Input adapters which normalize source documents into Animation IR."""

from .base import AdapterRegistry, InputAdapter
from .json_adapter import JsonAdapter
from .javascript import JavaScriptAdapter
from .python_adapter import PythonAdapter
from .yaml_adapter import YamlAdapter


def default_registry() -> AdapterRegistry:
    registry = AdapterRegistry()
    for adapter in (JsonAdapter(), YamlAdapter(), JavaScriptAdapter(), PythonAdapter()):
        registry.register(adapter)
    return registry


__all__ = ["AdapterRegistry", "InputAdapter", "default_registry"]
