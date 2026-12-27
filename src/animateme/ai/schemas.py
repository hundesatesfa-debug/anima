"""Small, JSON-friendly schemas exchanged between production stages."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


_VECTOR_SCHEMA = {
    "type": "ARRAY",
    "items": {"type": "NUMBER"},
}

_KEYFRAME_SCHEMA = {
    "type": "OBJECT",
    "required": ["frame", "value", "interpolation"],
    "properties": {
        "frame": {"type": "INTEGER"},
        "value": _VECTOR_SCHEMA,
        "interpolation": {"type": "STRING"},
    },
}

_KEYFRAMES_SCHEMA = {
    "type": "OBJECT",
    "required": ["location", "rotation", "scale"],
    "properties": {
        "location": {
            "type": "ARRAY",
            "items": _KEYFRAME_SCHEMA,
        },
        "rotation": {
            "type": "ARRAY",
            "items": _KEYFRAME_SCHEMA,
        },
        "scale": {
            "type": "ARRAY",
            "items": _KEYFRAME_SCHEMA,
        },
    },
}

_TRANSFORM_SCHEMA = {
    "type": "OBJECT",
    "required": ["location", "rotation", "scale"],
    "properties": {
        "location": _VECTOR_SCHEMA,
        "rotation": _VECTOR_SCHEMA,
        "scale": _VECTOR_SCHEMA,
    },
}

ANIMATION_IR_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "required": ["title", "scenes", "render", "materials", "assets", "textures", "metadata", "ir_version"],
    "properties": {
        "title": {"type": "STRING"},
        "scenes": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "required": ["id", "name", "duration", "objects", "characters", "cameras", "lights", "audio", "background", "transition", "environment", "physics", "particles", "effects", "metadata"],
                "properties": {
                    "id": {"type": "STRING"},
                    "name": {"type": "STRING"},
                    "duration": {"type": "NUMBER"},
                    "objects": {
                        "type": "ARRAY",
                        "items": {
                            "type": "OBJECT",
                            "required": ["id", "kind", "transform", "dimensions", "material", "asset", "parent", "visible", "keyframes", "metadata"],
                            "properties": {
                                "id": {"type": "STRING"},
                                "kind": {"type": "STRING"},
                                "transform": _TRANSFORM_SCHEMA,
                                "dimensions": _VECTOR_SCHEMA,
                                "material": {"type": "STRING"},
                                "asset": {"type": "STRING"},
                                "parent": {"type": "STRING"},
                                "visible": {"type": "BOOLEAN"},
                                "keyframes": _KEYFRAMES_SCHEMA,
                                "metadata": {"type": "OBJECT"},
                            },
                        },
                    },
                    "characters": {
                        "type": "ARRAY",
                        "items": {
                            "type": "OBJECT",
                            "required": ["id", "name", "transform", "style", "color", "actions", "expressions", "dialogue", "metadata"],
                            "properties": {
                                "id": {"type": "STRING"},
                                "name": {"type": "STRING"},
                                "transform": _TRANSFORM_SCHEMA,
                                "style": {"type": "STRING"},
                                "color": {"type": "ARRAY", "items": {"type": "NUMBER"}},
                                "actions": {
                                    "type": "ARRAY",
                                    "minItems": 1,
                                    "items": {
                                        "type": "OBJECT",
                                        "required": ["type", "start", "end"],
                                        "properties": {
                                            "type": {"type": "STRING"},
                                            "start": {"type": "INTEGER"},
                                            "end": {"type": "INTEGER"},
                                            "distance": {"type": "NUMBER"},
                                            "height": {"type": "NUMBER"},
                                            "intensity": {"type": "NUMBER"},
                                            "transition": {"type": "NUMBER"},
                                            "target": {"type": "STRING"},
                                            "path": {
                                                "type": "ARRAY",
                                                "items": {"type": "OBJECT"},
                                            },
                                            "facial_expression": {
                                                "type": "STRING"
                                            },
                                        },
                                    },
                                },
                                "expressions": {
                                    "type": "ARRAY",
                                    "items": {
                                        "type": "OBJECT",
                                        "required": ["type", "start", "end"],
                                        "properties": {
                                            "type": {"type": "STRING"},
                                            "start": {"type": "INTEGER"},
                                            "end": {"type": "INTEGER"},
                                        },
                                    },
                                },
                                "dialogue": {"type": "ARRAY", "items": {"type": "OBJECT"}},
                                "metadata": {"type": "OBJECT"},
                            },
                        },
                    },
                    "cameras": {
                        "type": "ARRAY",
                        "items": {
                            "type": "OBJECT",
                            "required": ["id", "transform", "lens", "target", "keyframes", "depth_of_field"],
                            "properties": {
                                "id": {"type": "STRING"},
                                "transform": _TRANSFORM_SCHEMA,
                                "lens": {"type": "NUMBER"},
                                "target": {"type": "STRING"},
                                "keyframes": _KEYFRAMES_SCHEMA,
                                "depth_of_field": {"type": "OBJECT"},
                                "behavior": {"type": "STRING"},
                                "metadata": {"type": "OBJECT"},
                            },
                        },
                    },
                    "lights": {
                        "type": "ARRAY",
                        "items": {
                            "type": "OBJECT",
                            "required": ["id", "kind", "transform", "color", "energy", "size"],
                            "properties": {
                                "id": {"type": "STRING"},
                                "kind": {"type": "STRING"},
                                "transform": _TRANSFORM_SCHEMA,
                                "color": _VECTOR_SCHEMA,
                                "energy": {"type": "NUMBER"},
                                "size": {"type": "NUMBER"},
                            },
                        },
                    },
                    "audio": {
                        "type": "ARRAY",
                        "items": {
                            "type": "OBJECT",
                            "required": ["id", "path", "start", "volume", "kind"],
                            "properties": {
                                "id": {"type": "STRING"},
                                "path": {"type": "STRING"},
                                "start": {"type": "NUMBER"},
                                "volume": {"type": "NUMBER"},
                                "kind": {"type": "STRING"},
                                "end": {"type": "NUMBER"},
                                "fade_in": {"type": "NUMBER"},
                                "fade_out": {"type": "NUMBER"},
                                "loop": {"type": "BOOLEAN"},
                            },
                        },
                    },
                    "background": {"type": "ARRAY", "items": {"type": "NUMBER"}},
                    "transition": {"type": "OBJECT"},
                    "environment": {
                        "type": "OBJECT",
                        "required": ["type", "weather", "description", "lighting", "elements"],
                        "properties": {
                            "type": {"type": "STRING"},
                            "weather": {"type": "STRING"},
                            "description": {"type": "STRING"},
                            "lighting": {"type": "STRING"},
                            "elements": {"type": "ARRAY", "items": {"type": "OBJECT"}},
                        },
                    },
                    "physics": {"type": "ARRAY", "items": {"type": "OBJECT"}},
                    "particles": {
                        "type": "ARRAY",
                        "minItems": 1,
                        "items": {
                            "type": "OBJECT",
                            "required": ["type", "count", "start", "end"],
                            "properties": {
                                "type": {"type": "STRING"},
                                "count": {"type": "INTEGER"},
                                "start": {"type": "INTEGER"},
                                "end": {"type": "INTEGER"},
                            },
                        },
                    },
                    "effects": {
                        "type": "ARRAY",
                        "items": {
                            "type": "OBJECT",
                            "required": ["type", "start", "end", "description"],
                            "properties": {
                                "type": {"type": "STRING"},
                                "start": {"type": "INTEGER"},
                                "end": {"type": "INTEGER"},
                                "description": {"type": "STRING"},
                            },
                        },
                    },
                    "metadata": {"type": "OBJECT"},
                },
            },
        },
        "materials": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "required": ["name", "base_color", "metallic", "roughness", "emission"],
                "properties": {
                    "name": {"type": "STRING"},
                    "base_color": _VECTOR_SCHEMA,
                    "metallic": {"type": "NUMBER"},
                    "roughness": {"type": "NUMBER"},
                    "emission": _VECTOR_SCHEMA,
                },
            },
        },
        "assets": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "required": ["id", "path", "kind", "license"],
                "properties": {
                    "id": {"type": "STRING"},
                    "path": {"type": "STRING"},
                    "kind": {"type": "STRING"},
                    "license": {"type": "STRING"},
                },
            },
        },
        "textures": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "required": ["id", "path", "kind"],
                "properties": {
                    "id": {"type": "STRING"},
                    "path": {"type": "STRING"},
                    "kind": {"type": "STRING"},
                },
            },
        },
        "render": {
            "type": "OBJECT",
            "required": ["width", "height", "fps", "engine", "samples", "output_format", "codec", "quality", "motion_blur", "transparent"],
            "properties": {
                "width": {"type": "INTEGER"},
                "height": {"type": "INTEGER"},
                "fps": {"type": "INTEGER"},
                "engine": {"type": "STRING"},
                "samples": {"type": "INTEGER"},
                "output_format": {"type": "STRING"},
                "codec": {"type": "STRING"},
                "quality": {"type": "STRING"},
                "motion_blur": {"type": "BOOLEAN"},
                "transparent": {"type": "BOOLEAN"},
            },
        },
        "metadata": {"type": "OBJECT"},
        "ir_version": {"type": "STRING"},
    },
}


@dataclass
class StoryRequest:
    prompt: str
    style: str = "stylized 3D"
    duration: float = 16.0
    aspect_ratio: str = "16:9"
    fps: int = 24
    audio: dict[str, Any] = field(default_factory=lambda: {"enabled": False})
    width: int | None = None
    height: int | None = None

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "StoryRequest":
        prompt = str(value.get("prompt", "")).strip()
        if not prompt:
            raise ValueError("prompt is required")
        duration = float(value.get("duration", 16))
        if duration <= 0 or duration > 3600:
            raise ValueError("duration must be between 0 and 3600 seconds")
        fps = int(value.get("fps", 24))
        if fps <= 0 or fps > 240:
            raise ValueError("fps must be between 1 and 240")
        width, height = _resolution(str(value.get("aspect_ratio", "16:9")), value.get("width"), value.get("height"))
        return cls(prompt, str(value.get("style", "stylized 3D")), duration, str(value.get("aspect_ratio", "16:9")), fps, dict(value.get("audio", {"enabled": False})), width, height)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _resolution(aspect_ratio: str, width: Any, height: Any) -> tuple[int, int]:
    if width and height:
        return int(width), int(height)
    presets = {"16:9": (1280, 720), "9:16": (720, 1280), "1:1": (720, 720), "4:3": (960, 720), "21:9": (1344, 576)}
    if aspect_ratio not in presets:
        raise ValueError(f"unsupported aspect ratio {aspect_ratio!r}; use one of {', '.join(presets)}")
    return presets[aspect_ratio]


@dataclass
class StoryPlan:
    title: str
    logline: str
    visual_style: str
    characters: list[dict[str, Any]] = field(default_factory=list)
    environments: list[dict[str, Any]] = field(default_factory=list)
    story_beats: list[dict[str, Any]] = field(default_factory=list)
    asset_requirements: list[dict[str, Any]] = field(default_factory=list)
    audio_plan: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "StoryPlan":
        return cls(str(value.get("title", "Untitled production")), str(value.get("logline", "")), str(value.get("visual_style", "stylized 3D")), list(value.get("characters", [])), list(value.get("environments", [])), list(value.get("story_beats", [])), list(value.get("asset_requirements", [])), dict(value.get("audio_plan", {})))


@dataclass
class Storyboard:
    title: str
    visual_style: str
    scenes: list[dict[str, Any]] = field(default_factory=list)

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "Storyboard":
        scenes = list(value.get("scenes", []))
        if not scenes:
            raise ValueError("storyboard must contain at least one scene")
        required_scene = {"id", "duration", "shots"}
        required_shot = {
            "id",
            "scene_id",
            "duration",
            "characters",
            "actions",
            "camera",
            "lighting",
            "environment",
            "effects",
            "audio",
            "emotional_purpose",
            "transition",
        }
        for scene in scenes:
            if not isinstance(scene, dict):
                raise ValueError("storyboard scenes must be objects")
            missing_scene = required_scene.difference(scene)
            if missing_scene:
                raise ValueError(
                    "storyboard scene is missing "
                    + ", ".join(sorted(missing_scene))
                )
            shots = scene.get("shots", [])
            if not isinstance(shots, list) or not shots:
                raise ValueError("storyboard scene must contain shots")
            for shot in shots:
                if not isinstance(shot, dict):
                    raise ValueError("storyboard shots must be objects")
                missing_shot = required_shot.difference(shot)
                if missing_shot:
                    raise ValueError(
                        "storyboard shot is missing "
                        + ", ".join(sorted(missing_shot))
                    )
        return cls(str(value.get("title", "Untitled storyboard")), str(value.get("visual_style", "stylized 3D")), scenes)
