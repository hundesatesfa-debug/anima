"""Strict, actionable Animation IR validation."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .errors import EngineIssue, ValidationError
from .ir import AnimationDocument


SUPPORTED_KINDS = {"cube", "sphere", "cylinder", "plane", "torus", "text", "empty", "model", "image", "camera_target", "tree", "building", "vehicle"}
SUPPORTED_INTERPOLATIONS = {"CONSTANT", "LINEAR", "BEZIER", "SINE", "QUAD", "CUBIC", "BOUNCE"}


def validate_document(document: AnimationDocument, *, source_dir: str | Path | None = None, require_assets: bool = False) -> list[EngineIssue]:
    issues: list[EngineIssue] = []
    if not document.scenes:
        issues.append(EngineIssue("NO_SCENES", "Animation must contain at least one scene", "scenes", "Add a scene with a positive duration."))
    if document.ir_version != "1.0":
        issues.append(EngineIssue("UNSUPPORTED_IR_VERSION", f"IR version {document.ir_version!r} is not supported", "ir_version", "Use ir_version \"1.0\"."))
    if document.render.width <= 0 or document.render.height <= 0:
        issues.append(EngineIssue("INVALID_RESOLUTION", "Render width and height must be positive", "render"))
    if document.render.fps <= 0 or document.render.fps > 240:
        issues.append(EngineIssue("INVALID_FPS", "FPS must be between 1 and 240", "render.fps"))
    material_names = {m.name for m in document.materials}
    asset_names = {a.id for a in document.assets}
    for si, scene in enumerate(document.scenes):
        sp = f"scenes[{si}]"
        if scene.duration <= 0:
            issues.append(EngineIssue("INVALID_DURATION", "Scene duration must be greater than zero", f"{sp}.duration"))
        ids: set[str] = set()
        for collection_name, collection in (("objects", scene.objects), ("characters", scene.characters), ("cameras", scene.cameras), ("lights", scene.lights)):
            for oi, item in enumerate(collection):
                ip = f"{sp}.{collection_name}[{oi}]"
                if item.id in ids:
                    issues.append(EngineIssue("DUPLICATE_ID", f"Duplicate scene entity id {item.id!r}", f"{ip}.id"))
                ids.add(item.id)
                if hasattr(item, "kind") and item.kind not in SUPPORTED_KINDS and not (collection_name == "lights"):
                    issues.append(EngineIssue("UNSUPPORTED_OBJECT_KIND", f"Unsupported object kind {item.kind!r}", f"{ip}.kind", f"Choose one of: {', '.join(sorted(SUPPORTED_KINDS))}."))
                if getattr(item, "material", None) and item.material not in material_names:
                    issues.append(EngineIssue("UNKNOWN_MATERIAL", f"Material {item.material!r} is not defined", f"{ip}.material"))
                if getattr(item, "asset", None) and item.asset not in asset_names:
                    issues.append(EngineIssue("UNKNOWN_ASSET", f"Asset {item.asset!r} is not defined", f"{ip}.asset"))
                for channel, frames in getattr(item, "keyframes", {}).items():
                    last = -1
                    for fi, key in enumerate(frames):
                        if key.frame < last:
                            issues.append(EngineIssue("UNSORTED_KEYFRAMES", "Keyframes must be ordered by frame", f"{ip}.keyframes.{channel}[{fi}]"))
                        if key.interpolation not in SUPPORTED_INTERPOLATIONS:
                            issues.append(EngineIssue("INVALID_INTERPOLATION", f"Interpolation {key.interpolation!r} is not supported", f"{ip}.keyframes.{channel}[{fi}]"))
                        last = key.frame
        for ai, asset in enumerate(document.assets):
            if source_dir and require_assets and not Path(source_dir, asset.path).exists() and not Path(asset.path).exists():
                issues.append(EngineIssue("ASSET_NOT_FOUND", f"Asset file {asset.path!r} does not exist", f"assets[{ai}].path", "Use a path relative to the input document or add the asset file."))
        for ai, audio in enumerate(scene.audio):
            if source_dir and require_assets and not Path(source_dir, audio.path).exists() and not Path(audio.path).exists():
                issues.append(EngineIssue("AUDIO_NOT_FOUND", f"Audio file {audio.path!r} does not exist", f"{sp}.audio[{ai}].path"))
    return issues


def ensure_valid(document: AnimationDocument, **kwargs: Any) -> AnimationDocument:
    issues = validate_document(document, **kwargs)
    errors = [issue for issue in issues if issue.severity == "error"]
    if errors:
        raise ValidationError("Animation IR validation failed", issues=errors)
    return document
