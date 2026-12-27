"""Animation Intermediate Representation.

The dataclasses are deliberately boring and JSON-friendly. This is the contract
between input adapters, scene planning, and rendering backends.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


IR_VERSION = "1.0"


def _vec(value: Any, default: tuple[float, float, float] = (0.0, 0.0, 0.0)) -> tuple[float, float, float]:
    if value is None:
        return default
    if isinstance(value, (list, tuple)) and len(value) == 3:
        return tuple(float(x) for x in value)
    raise ValueError("expected a 3-item vector")


@dataclass
class Transform:
    location: tuple[float, float, float] = (0.0, 0.0, 0.0)
    rotation: tuple[float, float, float] = (0.0, 0.0, 0.0)
    scale: tuple[float, float, float] = (1.0, 1.0, 1.0)

    @classmethod
    def from_dict(cls, value: dict[str, Any] | None) -> "Transform":
        value = value or {}
        return cls(_vec(value.get("location")), _vec(value.get("rotation")), _vec(value.get("scale"), (1.0, 1.0, 1.0)))


@dataclass
class Keyframe:
    frame: int
    value: Any
    interpolation: str = "BEZIER"


@dataclass
class Material:
    name: str
    base_color: tuple[float, float, float, float] = (0.8, 0.8, 0.8, 1.0)
    metallic: float = 0.0
    roughness: float = 0.5
    emission: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 1.0)

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "Material":
        color = tuple(float(x) for x in value.get("base_color", value.get("color", (0.8, 0.8, 0.8, 1))))
        if len(color) == 3:
            color = (*color, 1.0)
        emission = tuple(float(x) for x in value.get("emission", (0, 0, 0, 1)))
        if len(emission) == 3:
            emission = (*emission, 1.0)
        return cls(str(value["name"]), color, float(value.get("metallic", 0)), float(value.get("roughness", 0.5)), emission)


@dataclass
class AssetRef:
    id: str
    path: str
    kind: str = "model"
    license: str | None = None


@dataclass
class TextureRef:
    id: str
    path: str
    kind: str = "image"


@dataclass
class ObjectSpec:
    id: str
    kind: str = "cube"
    transform: Transform = field(default_factory=Transform)
    dimensions: tuple[float, float, float] = (1.0, 1.0, 1.0)
    material: str | None = None
    asset: str | None = None
    parent: str | None = None
    visible: bool = True
    keyframes: dict[str, list[Keyframe]] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "ObjectSpec":
        keys = {}
        for channel, frames in value.get("keyframes", {}).items():
            keys[channel] = [Keyframe(int(item["frame"]), item["value"], item.get("interpolation", "BEZIER")) for item in frames]
        return cls(
            id=str(value["id"]), kind=str(value.get("kind", "cube")), transform=Transform.from_dict(value.get("transform")),
            dimensions=_vec(value.get("dimensions"), (1, 1, 1)), material=value.get("material"), asset=value.get("asset"),
            parent=value.get("parent"), visible=bool(value.get("visible", True)), keyframes=keys, metadata=dict(value.get("metadata", {})),
        )


@dataclass
class CharacterSpec:
    id: str
    name: str
    transform: Transform = field(default_factory=Transform)
    style: str = "stylized"
    color: tuple[float, float, float, float] = (0.2, 0.5, 0.9, 1.0)
    asset: str | None = None
    actions: list[dict[str, Any]] = field(default_factory=list)
    expressions: list[dict[str, Any]] = field(default_factory=list)
    dialogue: list[dict[str, Any]] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "CharacterSpec":
        color = tuple(float(x) for x in value.get("color", (0.2, 0.5, 0.9, 1)))
        if len(color) == 3:
            color = (*color, 1.0)
        return cls(str(value["id"]), str(value.get("name", value["id"])), Transform.from_dict(value.get("transform")), str(value.get("style", "stylized")), color, value.get("asset"), list(value.get("actions", [])), list(value.get("expressions", [])), list(value.get("dialogue", [])), dict(value.get("metadata", {})))


@dataclass
class CameraSpec:
    id: str
    transform: Transform = field(default_factory=Transform)
    lens: float = 50.0
    target: str | None = None
    keyframes: dict[str, list[Keyframe]] = field(default_factory=dict)
    depth_of_field: dict[str, Any] = field(default_factory=dict)
    behavior: str = "tracking"
    metadata: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "CameraSpec":
        keys = {channel: [Keyframe(int(i["frame"]), i["value"], i.get("interpolation", "BEZIER")) for i in frames] for channel, frames in value.get("keyframes", {}).items()}
        return cls(str(value["id"]), Transform.from_dict(value.get("transform")), float(value.get("lens", 50)), value.get("target"), keys, dict(value.get("depth_of_field", {})), str(value.get("behavior", "tracking")), dict(value.get("metadata", {})))


@dataclass
class LightSpec:
    id: str
    kind: str = "AREA"
    transform: Transform = field(default_factory=Transform)
    color: tuple[float, float, float] = (1.0, 1.0, 1.0)
    energy: float = 1000.0
    size: float = 5.0

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "LightSpec":
        return cls(str(value["id"]), str(value.get("kind", "AREA")), Transform.from_dict(value.get("transform")), _vec(value.get("color"), (1, 1, 1)), float(value.get("energy", 1000)), float(value.get("size", 5)))


@dataclass
class AudioTrack:
    id: str
    path: str
    start: float = 0.0
    volume: float = 1.0
    kind: str = "music"
    end: float | None = None
    fade_in: float = 0.0
    fade_out: float = 0.0
    loop: bool = False


@dataclass
class SceneSpec:
    id: str
    name: str
    duration: float
    objects: list[ObjectSpec] = field(default_factory=list)
    characters: list[CharacterSpec] = field(default_factory=list)
    cameras: list[CameraSpec] = field(default_factory=list)
    lights: list[LightSpec] = field(default_factory=list)
    audio: list[AudioTrack] = field(default_factory=list)
    background: tuple[float, float, float, float] = (0.03, 0.04, 0.08, 1.0)
    transition: dict[str, Any] = field(default_factory=dict)
    environment: dict[str, Any] = field(default_factory=dict)
    physics: list[dict[str, Any]] = field(default_factory=list)
    particles: list[dict[str, Any]] = field(default_factory=list)
    events: list[dict[str, Any]] = field(default_factory=list)
    effects: list[dict[str, Any]] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "SceneSpec":
        background = tuple(float(x) for x in value.get("background", (0.03, 0.04, 0.08, 1)))
        if len(background) == 3:
            background = (*background, 1.0)
        return cls(
            str(value["id"]), str(value.get("name", value["id"])), float(value["duration"]),
            [ObjectSpec.from_dict(x) for x in value.get("objects", [])], [CharacterSpec.from_dict(x) for x in value.get("characters", [])],
            [CameraSpec.from_dict(x) for x in value.get("cameras", [])], [LightSpec.from_dict(x) for x in value.get("lights", [])],
            [AudioTrack(str(x["id"]), str(x["path"]), float(x.get("start", 0)), float(x.get("volume", 1)), str(x.get("kind", "music")), float(x["end"]) if x.get("end") is not None else None, float(x.get("fade_in", 0)), float(x.get("fade_out", 0)), bool(x.get("loop", False))) for x in value.get("audio", [])],
            background, dict(value.get("transition", {})), dict(value.get("environment", {})), list(value.get("physics", [])), list(value.get("particles", [])), list(value.get("events", [])), list(value.get("effects", [])), dict(value.get("metadata", {})),
        )


@dataclass
class RenderSettings:
    width: int = 1280
    height: int = 720
    fps: int = 24
    engine: str = "BLENDER_EEVEE_NEXT"
    samples: int = 32
    output_format: str = "FFMPEG"
    codec: str = "H264"
    quality: str = "preview"
    motion_blur: bool = True
    transparent: bool = False


@dataclass
class AnimationDocument:
    title: str
    scenes: list[SceneSpec]
    materials: list[Material] = field(default_factory=list)
    assets: list[AssetRef] = field(default_factory=list)
    textures: list[TextureRef] = field(default_factory=list)
    render: RenderSettings = field(default_factory=RenderSettings)
    metadata: dict[str, Any] = field(default_factory=dict)
    ir_version: str = IR_VERSION

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "AnimationDocument":
        if not isinstance(value, dict):
            raise ValueError("animation document must be a JSON object")
        render_value = value.get("render", {})
        if not isinstance(render_value, dict):
            raise ValueError("render must be a JSON object")
        scenes_value = value.get("scenes", [])
        if not isinstance(scenes_value, list):
            raise ValueError("scenes must be a JSON array")
        render = RenderSettings(**{k: v for k, v in render_value.items() if k in RenderSettings.__dataclass_fields__})
        return cls(str(value.get("title", "Untitled animation")), [SceneSpec.from_dict(x) for x in scenes_value], [Material.from_dict(x) for x in value.get("materials", [])], [AssetRef(str(x["id"]), str(x["path"]), str(x.get("kind", "model")), x.get("license")) for x in value.get("assets", [])], [TextureRef(str(x["id"]), str(x["path"]), str(x.get("kind", "image"))) for x in value.get("textures", [])], render, dict(value.get("metadata", {})), str(value.get("ir_version", IR_VERSION)))

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
