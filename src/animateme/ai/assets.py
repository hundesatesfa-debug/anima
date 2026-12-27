"""Extensible visual-asset generation boundary.

The first production path is procedural by default. Providers that expose an
image-generation endpoint can opt in without changing the story or renderer.
"""

from __future__ import annotations

import base64
import json
import re
import urllib.request
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..errors import EngineIssue, ProviderError
from .providers import ProviderAdapter, ProviderConfig


@dataclass
class AssetGenerationResult:
    status: str
    assets: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


class AssetGenerator(ABC):
    @abstractmethod
    def generate(self, requirements: list[Any], *, workspace: str | Path, adapter: ProviderAdapter | None = None, config: ProviderConfig | None = None, api_key: str | None = None, context: dict[str, Any] | None = None) -> AssetGenerationResult:
        raise NotImplementedError


class ProceduralAssetGenerator(AssetGenerator):
    def generate(self, requirements: list[Any], *, workspace: str | Path, adapter: ProviderAdapter | None = None, config: ProviderConfig | None = None, api_key: str | None = None, context: dict[str, Any] | None = None) -> AssetGenerationResult:
        root = Path(workspace).resolve() / "assets"
        root.mkdir(parents=True, exist_ok=True)
        context = context or {}
        generated: list[dict[str, Any]] = []
        warnings: list[str] = []
        for index, requirement in enumerate(requirements):
            if isinstance(requirement, str):
                kind = requirement.strip().lower()
                if kind == "characters":
                    generated.extend(
                        _character_asset(item)
                        for item in context.get("characters", [])
                        if isinstance(item, dict)
                    )
                elif kind == "environments":
                    generated.extend(
                        _environment_asset(item)
                        for item in context.get("environments", [])
                        if isinstance(item, dict)
                    )
                elif kind == "effects":
                    generated.append({
                        "id": "procedural_effects",
                        "kind": "effects",
                        "description": "Procedural effects requested by the story plan.",
                    })
                else:
                    generated.append({
                        "id": _safe_id(requirement),
                        "kind": "procedural",
                        "description": requirement,
                    })
            elif isinstance(requirement, dict):
                item = dict(requirement)
                item.setdefault("id", f"asset_{index + 1}")
                item.setdefault("kind", "procedural")
                generated.append(item)
            else:
                warnings.append(
                    f"Unsupported asset requirement at index {index}: "
                    f"{type(requirement).__name__}"
                )

        manifest = {
            "status": "procedural",
            "assets": generated,
            "warnings": warnings,
        }
        manifest_path = root / "procedural_manifest.json"
        manifest_path.write_text(
            json.dumps(manifest, indent=2),
            encoding="utf-8",
        )
        generated.append({
            "id": "procedural_manifest",
            "kind": "manifest",
            "path": str(manifest_path.relative_to(Path(workspace).resolve())),
        })
        return AssetGenerationResult(
            "procedural",
            generated,
            warnings,
        )


class ProviderAssetGenerator(AssetGenerator):
    def generate(self, requirements: list[Any], *, workspace: str | Path, adapter: ProviderAdapter | None = None, config: ProviderConfig | None = None, api_key: str | None = None, context: dict[str, Any] | None = None) -> AssetGenerationResult:
        if not adapter or not config or api_key is None: raise ProviderError("An image-generation provider is required", issues=[EngineIssue("IMAGE_PROVIDER_REQUIRED", "Assign a provider to the visual_assets task")])
        if config.capabilities.image_generation is not True: raise ProviderError("Selected model does not advertise image generation", issues=[EngineIssue("IMAGE_GENERATION_UNSUPPORTED", f"Provider {config.id!r} is not configured for image generation", hint="Choose a model with image_generation=true or keep assets procedural.")])
        root = Path(workspace).resolve() / "assets"; root.mkdir(parents=True, exist_ok=True); generated = []
        for index, item in enumerate(requirements):
            if isinstance(item, dict):
                asset_id = _safe_id(str(item.get("id", f"asset_{index + 1}")))
                prompt = str(item.get("prompt", item.get("description", asset_id)))
                style = str(item.get("style", ""))
                license_name = str(item.get("license", "provider"))
            else:
                asset_id = _safe_id(str(item))
                prompt = str(item)
                style = ""
                license_name = "provider"
            data = adapter.generate_image(config, api_key, prompt)
            if not data.startswith(b"\x89PNG\r\n\x1a\n"):
                raise ProviderError("Image provider returned invalid PNG data", issues=[EngineIssue("INVALID_IMAGE_DATA", f"Provider {config.id!r} did not return a valid PNG")])
            path = root / f"{asset_id}.png"; path.write_bytes(data); generated.append({
                "id": asset_id,
                "path": str(path.relative_to(Path(workspace).resolve())),
                "kind": "image",
                "provider": config.id,
                "generation_prompt": prompt,
                "style": style,
                "dimensions": {"width": 1024, "height": 1024},
                "license": license_name,
                "validation_status": "valid",
                "usage_references": [],
            })
        registry = root / "asset_registry.json"
        registry.write_text(json.dumps({"status": "generated", "assets": generated}, indent=2), encoding="utf-8")
        return AssetGenerationResult("generated", generated)


def _safe_id(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", value).strip("._") or "asset"


def _character_asset(value: dict[str, Any]) -> dict[str, Any]:
    name = str(value.get("name", "Character"))
    return {
        "id": _safe_id(name),
        "kind": "character",
        "name": name,
        "description": str(value.get("description", "")),
        "rigging_requirements": str(
            value.get("rigging_requirements", "")
        ),
    }


def _environment_asset(value: dict[str, Any]) -> dict[str, Any]:
    name = str(value.get("name", "Environment"))
    return {
        "id": _safe_id(name),
        "kind": "environment",
        "name": name,
        "description": str(value.get("description", "")),
        "lighting": str(value.get("lighting", "")),
    }
