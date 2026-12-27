"""Provider-neutral prompts with explicit output contracts."""

from __future__ import annotations

import json
from typing import Any

from .schemas import StoryPlan, StoryRequest, Storyboard


STORY_SYSTEM = """You are AnimateMe's story director. Develop a concise, filmable animation plan from the user's idea. Preserve character identity and visual style. Return JSON only, with exactly these top-level keys: title, logline, visual_style, characters, environments, story_beats, asset_requirements, audio_plan. Do not return markdown. Every beat must be actionable in a 3D animation pipeline."""
STORYBOARD_SYSTEM = """You are AnimateMe's storyboard director. Turn the supplied story plan into a coherent sequence of scenes and shots. Return JSON only with top-level keys title, visual_style, scenes. Each scene must contain id, title, description, duration, beginning, development, ending, and shots. Each shot must contain id, scene_id, description, duration, characters, actions, object_interactions, camera, camera_position, camera_target, lighting, environment, effects, audio, emotional_purpose, and transition. Use durations that fit the requested total. Do not invent renderer APIs."""
CODE_SYSTEM = """You are AnimateMe's animation-code generator. Return one JSON Animation IR document and nothing else. It will be parsed by AnimationDocument.from_dict and validated before Blender runs. Use only supported object kinds (cube, sphere, cylinder, plane, torus, text, empty, model, image, tree, building, vehicle), keyframes with location/rotation/scale vectors, procedural characters with actions (idle, breathe, shiver, walk, run, turn, look_around, look_down, look_up, sit, stand, kneel, crouch, reach, pick_up, hold, hug, cry, laugh, wave, gesture, fall, surprise, jump, strike_match) and expressions (blink, smile, happy, sad, surprise, fear, anger, crying, laugh, neutral), cameras, lights, materials, scene environment data, particles/effects, and scene audio references. Use the supplied procedural asset manifest as the source of truth for character identities and environment descriptions. Reuse character IDs, names, style, and appearance across every scene. Create meaningful scene-to-scene visual changes, real camera keyframe movement, and actual character action keyframes. Set ir_version to exactly "1.0". If an object references an asset, define that exact asset ID in the top-level assets array with a real relative path; otherwise set asset to an empty string. Do not include executable code, JavaScript expressions, unknown commands, placeholder assets, or imaginary APIs. Favor procedural objects so the document can render without external files. The document must contain one or more scenes with positive durations and total duration exactly matching the requested duration."""
REPAIR_SYSTEM = """You repair an AnimateMe Animation IR document. Return only a complete corrected JSON Animation IR document. Preserve story intent, but fix every listed validation issue. Do not add unsupported object kinds, missing assets, executable code, or imaginary renderer APIs."""


def story_prompt(request: StoryRequest) -> str:
    return json.dumps({"user_idea": request.prompt, "style": request.style, "duration_seconds": request.duration, "aspect_ratio": request.aspect_ratio, "audio": request.audio}, indent=2)


def storyboard_prompt(request: StoryRequest, plan: StoryPlan) -> str:
    return json.dumps({"request": request.to_dict(), "story_plan": plan.__dict__}, indent=2)


def code_prompt(request: StoryRequest, plan: StoryPlan, storyboard: Storyboard, asset_generation: dict[str, Any] | None = None) -> str:
    return json.dumps({"request": request.to_dict(), "story_plan": plan.__dict__, "storyboard": storyboard.__dict__, "procedural_asset_manifest": asset_generation or {}, "ir_constraints": {"render_width": request.width, "render_height": request.height, "fps": request.fps, "exact_total_duration": request.duration}}, indent=2)


def repair_prompt(document: dict, issues: list[dict]) -> str:
    return json.dumps({"document": document, "validation_issues": issues}, indent=2)
