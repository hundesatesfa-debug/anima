"""Asset resolution with a workspace boundary."""

from __future__ import annotations

from pathlib import Path

from .errors import EngineIssue, ValidationError
from .ir import AnimationDocument


SUPPORTED_ASSET_SUFFIXES = {".glb", ".gltf", ".fbx", ".obj", ".png", ".jpg", ".jpeg", ".svg"}


class AssetManager:
    def __init__(self, source_dir: str | Path, *, workspace: str | Path | None = None):
        self.source_dir = Path(source_dir).resolve()
        self.workspace = Path(workspace or self.source_dir).resolve()

    def resolve(self, relative_path: str) -> Path:
        candidate = (self.source_dir / relative_path).resolve()
        try:
            candidate.relative_to(self.workspace)
        except ValueError as exc:
            raise ValidationError("Asset path escapes the render workspace", issues=[EngineIssue("ASSET_PATH_ESCAPE", f"Asset {relative_path!r} is outside the allowed workspace")]) from exc
        return candidate

    def validate(self, document: AnimationDocument) -> list[EngineIssue]:
        issues: list[EngineIssue] = []
        for index, asset in enumerate(document.assets):
            path = self.resolve(asset.path)
            if path.suffix.lower() not in SUPPORTED_ASSET_SUFFIXES:
                issues.append(EngineIssue("UNSUPPORTED_ASSET_FORMAT", f"Asset format {path.suffix or '<none>'} is not supported", f"assets[{index}].path"))
            if not path.exists():
                issues.append(EngineIssue("ASSET_NOT_FOUND", f"Asset file not found: {asset.path}", f"assets[{index}].path"))
        return issues
