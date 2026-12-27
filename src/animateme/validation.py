"""Strict, actionable Animation IR validation."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .errors import EngineIssue, ValidationError
from .ir import AnimationDocument


SUPPORTED_KINDS = {"cube", "sphere", "cylinder", "plane", "torus", "text", "empty", "model", "image", "camera_target", "tree", "building", "vehicle"}
SUPPORTED_INTERPOLATIONS = {"CONSTANT", "LINEAR", "BEZIER", "SINE", "QUAD", "CUBIC", "BOUNCE"}
SUPPORTED_CHARACTER_ACTIONS = {
    "idle", "breathe", "shiver", "walk", "run", "turn", "look_around",
    "look_down", "look_up", "sit", "stand", "kneel", "crouch", "reach",
    "pick_up", "hold", "hug", "cry", "laugh", "wave", "gesture", "fall",
    "surprise", "jump", "strike_match",
}
SUPPORTED_EXPRESSIONS = {
    "blink", "smile", "happy", "sad", "surprise", "fear", "anger",
    "crying", "laugh", "neutral",
}
SUPPORTED_EFFECTS = {
    "rain", "heavy_rain", "snow", "wind", "fog", "smoke", "dust",
    "fire", "flame", "sparks", "explosion", "water", "glow",
    "particles", "match", "window_lights", "window_lighting",
    "windows_illuminating", "light_on", "light_off",
    "dust", "speed_lines",
    "door_open", "object_fall", "object_appear", "transform",
}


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
        scene_frames = max(1, round(scene.duration * document.render.fps))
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
                if collection_name == "characters":
                    for ai, action in enumerate(item.actions):
                        ap = f"{ip}.actions[{ai}]"
                        if not isinstance(action, dict):
                            issues.append(EngineIssue("INVALID_CHARACTER_ACTION", "Character action must be an object", ap))
                            continue
                        kind = str(action.get("type", "")).lower()
                        if kind not in SUPPORTED_CHARACTER_ACTIONS:
                            issues.append(EngineIssue("UNSUPPORTED_CHARACTER_ACTION", f"Unsupported character action {kind!r}", f"{ap}.type", f"Choose one of: {', '.join(sorted(SUPPORTED_CHARACTER_ACTIONS))}."))
                        start = action.get("start")
                        end = action.get("end")
                        if not isinstance(start, int) or not isinstance(end, int) or start < 1 or end <= start or end > scene_frames:
                            issues.append(EngineIssue("INVALID_ACTION_FRAME_RANGE", f"Action frame range {start!r}-{end!r} is invalid", ap, f"Use start >= 1 and start < end <= {scene_frames}."))
                        intensity = action.get("intensity", 1)
                        if not isinstance(intensity, (int, float)) or intensity < 0:
                            issues.append(EngineIssue("INVALID_ACTION_INTENSITY", "Action intensity must be a non-negative number", f"{ap}.intensity"))
                        transition = action.get("transition", 0)
                        if not isinstance(transition, (int, float)) or transition < 0:
                            issues.append(EngineIssue("INVALID_ACTION_TRANSITION", "Action transition must be a non-negative number", f"{ap}.transition"))
                        path = action.get("path", [])
                        if not isinstance(path, list):
                            issues.append(EngineIssue("INVALID_ACTION_PATH", "Action path must be an array", f"{ap}.path"))
                        else:
                            for pi, point in enumerate(path):
                                if not isinstance(point, dict) or not isinstance(point.get("frame"), int) or not isinstance(point.get("value"), list):
                                    issues.append(EngineIssue("INVALID_ACTION_PATH_POINT", "Action path points require frame and value", f"{ap}.path[{pi}]"))
                    for ei, expression in enumerate(item.expressions):
                        ep = f"{ip}.expressions[{ei}]"
                        if not isinstance(expression, dict):
                            issues.append(EngineIssue("INVALID_EXPRESSION", "Character expression must be an object", ep))
                            continue
                        kind = str(expression.get("type", "")).lower()
                        if kind not in SUPPORTED_EXPRESSIONS:
                            issues.append(EngineIssue("UNSUPPORTED_EXPRESSION", f"Unsupported expression {kind!r}", f"{ep}.type"))
                        start = expression.get("start")
                        end = expression.get("end")
                        if not isinstance(start, int) or not isinstance(end, int) or start < 1 or end <= start or end > scene_frames:
                            issues.append(EngineIssue("INVALID_EXPRESSION_FRAME_RANGE", f"Expression frame range {start!r}-{end!r} is invalid", ep))
                    for di, dialogue in enumerate(item.dialogue):
                        dp = f"{ip}.dialogue[{di}]"
                        if not isinstance(dialogue, dict):
                            issues.append(EngineIssue("INVALID_DIALOGUE", "Dialogue must be an object", dp))
                            continue
                        start = dialogue.get("start")
                        end = dialogue.get("end")
                        if not isinstance(start, (int, float)) or not isinstance(end, (int, float)) or start < 0 or end <= start or end > scene.duration:
                            issues.append(EngineIssue("INVALID_DIALOGUE_TIMING", f"Dialogue timing {start!r}-{end!r} is invalid", dp))
                if collection_name == "objects":
                    parent = getattr(item, "parent", None)
                    if parent and parent not in ids:
                        issues.append(EngineIssue("UNKNOWN_PARENT", f"Parent object {parent!r} is not defined", f"{ip}.parent"))
        for ei, effect in enumerate(scene.effects):
            if not isinstance(effect, dict):
                issues.append(EngineIssue("INVALID_EFFECT", "Effect must be an object", f"{sp}.effects[{ei}]"))
                continue
            kind = str(effect.get("type", "")).lower()
            if kind not in SUPPORTED_EFFECTS:
                issues.append(EngineIssue("UNSUPPORTED_EFFECT", f"Unsupported effect {kind!r}", f"{sp}.effects[{ei}].type"))
            start = effect.get("start")
            end = effect.get("end")
            if not isinstance(start, int) or not isinstance(end, int) or start < 1 or end <= start or end > scene_frames:
                issues.append(EngineIssue("INVALID_EFFECT_FRAME_RANGE", f"Effect frame range {start!r}-{end!r} is invalid", f"{sp}.effects[{ei}]"))
        for ai, audio in enumerate(scene.audio):
            if audio.start < 0 or audio.volume < 0:
                issues.append(EngineIssue("INVALID_AUDIO_TIMING", "Audio start and volume must be non-negative", f"{sp}.audio[{ai}]"))
            if audio.end is not None and audio.end <= 0:
                issues.append(EngineIssue("INVALID_AUDIO_END", "Audio end must be positive", f"{sp}.audio[{ai}].end"))
            if audio.fade_in < 0 or audio.fade_out < 0:
                issues.append(EngineIssue("INVALID_AUDIO_FADE", "Audio fades must be non-negative", f"{sp}.audio[{ai}]"))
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
