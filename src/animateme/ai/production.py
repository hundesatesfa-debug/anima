"""Story-to-video production orchestration.

The model produces plans and IR; AnimateMe's existing validators and
RenderManager remain the only path to Blender and FFmpeg.
"""

from __future__ import annotations

import json
import re
import shutil
import threading
import uuid
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from ..errors import EngineIssue, ProductionError, ProviderError
from ..ir import AnimationDocument, SceneSpec
from ..render.manager import RenderManager
from ..validation import validate_document
from .prompts import CODE_SYSTEM, REPAIR_SYSTEM, STORY_SYSTEM, STORYBOARD_SYSTEM, code_prompt, repair_prompt, story_prompt, storyboard_prompt
from .assets import ProceduralAssetGenerator, ProviderAssetGenerator
from .providers import ProviderAdapter, ProviderConfig, ProviderRegistry, ProviderStore
from .schemas import ANIMATION_IR_SCHEMA, StoryPlan, StoryRequest, Storyboard


class ProductionManager:
    def __init__(self, *, jobs_root: str | Path = "renders", provider_store: ProviderStore | None = None, render_manager: RenderManager | None = None, max_repairs: int = 2):
        self.jobs_root = Path(jobs_root).resolve()
        self.provider_store = provider_store or ProviderStore()
        self.render_manager = render_manager or RenderManager(jobs_root=self.jobs_root)
        self.providers = ProviderRegistry()
        self.max_repairs = max_repairs
        self._lock = threading.RLock()

    def create(self, request: StoryRequest | dict[str, Any], *, assignments: dict[str, str] | None = None, asynchronous: bool = True) -> dict[str, Any]:
        request = request if isinstance(request, StoryRequest) else StoryRequest.from_dict(request)
        assignments = dict(assignments or {})
        self._ensure_provider_available("story", assignments)
        job_id = uuid.uuid4().hex[:12]
        job_dir = self.jobs_root / job_id; job_dir.mkdir(parents=True, exist_ok=True)
        state = {"job_id": job_id, "status": "queued", "stage": "queued", "progress": 0, "request": request.to_dict(), "assignments": assignments, "stages": {}, "scene_status": {}, "issues": [], "output": None, "created_at": _now(), "updated_at": _now()}
        state["title"] = _project_title(state)
        self._save(state)
        if asynchronous:
            threading.Thread(target=self._run_guarded, args=(job_id,), daemon=True, name=f"animateme-production-{job_id}").start()
        else:
            self._run_guarded(job_id)
        return state

    def get(self, job_id: str) -> dict[str, Any]:
        path = self.jobs_root / job_id / "production.json"
        if not path.is_file(): raise ProductionError("Production job was not found", issues=[EngineIssue("PRODUCTION_NOT_FOUND", f"Job {job_id!r} does not exist")])
        return json.loads(path.read_text(encoding="utf-8"))

    def list(self) -> list[dict[str, Any]]:
        projects: list[dict[str, Any]] = []
        if not self.jobs_root.is_dir():
            return projects
        for path in self.jobs_root.glob("*/production.json"):
            try:
                state = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            state["title"] = _project_title(state)
            state["duration"] = state.get("request", {}).get("duration")
            projects.append(state)
        return sorted(projects, key=lambda item: str(item.get("created_at", "")), reverse=True)

    def remove(self, job_id: str) -> None:
        project_dir = (self.jobs_root / job_id).resolve()
        if project_dir.parent != self.jobs_root or not project_dir.is_dir():
            raise ProductionError("Production job was not found", issues=[EngineIssue("PRODUCTION_NOT_FOUND", f"Job {job_id!r} does not exist")])
        shutil.rmtree(project_dir)

    def regenerate_scene(self, job_id: str, scene_id: str, instruction: str) -> dict[str, Any]:
        state = self.get(job_id)
        if not state.get("document"): raise ProductionError("This production has no generated Animation IR to regenerate", issues=[EngineIssue("NO_ANIMATION_IR", "Generate the production before regenerating a scene")])
        document = AnimationDocument.from_dict(state["document"])
        index = next((i for i, scene in enumerate(document.scenes) if scene.id == scene_id), None)
        if index is None: raise ProductionError("Scene was not found", issues=[EngineIssue("SCENE_NOT_FOUND", f"Scene {scene_id!r} does not exist")])
        plan = state.get("story_plan", {}); storyboard = state.get("storyboard", {}); request = StoryRequest.from_dict(state["request"])
        adapter, config, key = self._provider("animation_code", state.get("assignments", {}))
        prompt = json.dumps({"request": request.to_dict(), "story_plan": plan, "storyboard_scene": next((s for s in storyboard.get("scenes", []) if s.get("id") == scene_id), {}), "current_scene": asdict(document.scenes[index]), "instruction": instruction, "output_contract": "Return one SceneSpec object only, not a full document."}, indent=2)
        result = self._json_call(adapter, config, key, CODE_SYSTEM + "\nYou are regenerating one scene. Return a single SceneSpec object.", prompt)
        replacement = result.get("scene", result)
        try: new_scene = SceneSpec.from_dict(replacement)
        except (KeyError, TypeError, ValueError) as exc: raise ProductionError("AI returned an invalid replacement scene", issues=[EngineIssue("INVALID_REGENERATED_SCENE", str(exc))]) from exc
        new_scene.id = scene_id; document.scenes[index] = new_scene
        issues = validate_document(document, source_dir=self.jobs_root / job_id)
        if issues: raise ProductionError("Regenerated scene failed validation", issues=issues)
        state["status"] = "running"; state["stage"] = "rendering_scene"; state["scene_status"][scene_id] = "rendering"; self._save(state)
        result = self.render_manager.render(document, source_dir=self.jobs_root / job_id, output=self.jobs_root / job_id / "output.mp4", job_id=job_id, work_dir=self.jobs_root / job_id, scene_indices=[index])
        state["document"] = document.to_dict(); state["output"] = result.output; state["status"] = "complete"; state["stage"] = "complete"; state["scene_status"][scene_id] = "complete"; state["progress"] = 100; self._save(state)
        return state

    def regenerate_scene_guarded(self, job_id: str, scene_id: str, instruction: str) -> None:
        try:
            self.regenerate_scene(job_id, scene_id, instruction)
        except Exception as exc:
            try:
                state = self.get(job_id); state["failed_stage"] = state.get("stage"); state["status"] = "failed"; state["stage"] = "failed"; state["scene_status"][scene_id] = "failed"; state["issues"] = _issues_for_exception(exc); state["error"] = str(exc); self._save(state)
            except Exception:
                pass

    def _run_guarded(self, job_id: str) -> None:
        try: self._run(job_id)
        except Exception as exc:
            try:
                state = self.get(job_id); state["failed_stage"] = state.get("stage"); state["status"] = "failed"; state["stage"] = "failed"; state["issues"] = _issues_for_exception(exc); state["error"] = str(exc); state["updated_at"] = _now(); self._save(state)
            except Exception: pass

    def _run(self, job_id: str) -> None:
        state = self.get(job_id); request = StoryRequest.from_dict(state["request"]); assignments = state.get("assignments", {}); job_dir = self.jobs_root / job_id
        self._stage(state, "story", 5)
        adapter, config, key = self._provider("story", assignments)
        plan = StoryPlan.from_dict(self._json_call(adapter, config, key, STORY_SYSTEM, story_prompt(request))); state["story_plan"] = asdict(plan); state["title"] = _project_title(state)
        self._complete_stage(state, "story")
        self._stage(state, "storyboard", 15)
        adapter, config, key = self._provider("storyboard", assignments)
        board = Storyboard.from_dict(self._json_call(adapter, config, key, STORYBOARD_SYSTEM, storyboard_prompt(request, plan))); state["storyboard"] = asdict(board)
        self._complete_stage(state, "storyboard")
        self._stage(state, "assets", 25)
        if plan.asset_requirements and assignments.get("visual_assets"):
            asset_adapter, asset_config, asset_key = self._provider("visual_assets", assignments)
            asset_result = ProviderAssetGenerator().generate(plan.asset_requirements, workspace=job_dir, adapter=asset_adapter, config=asset_config, api_key=asset_key, context=asdict(plan))
        else:
            asset_result = ProceduralAssetGenerator().generate(plan.asset_requirements, workspace=job_dir, context=asdict(plan))
        state["asset_generation"] = asdict(asset_result); self._save(state)
        self._complete_stage(state, "assets")
        self._stage(state, "animation_code", 35)
        adapter, config, key = self._provider("animation_code", assignments)
        raw_document = self._json_call(adapter, config, key, CODE_SYSTEM, code_prompt(request, plan, board, asdict(asset_result)), response_schema=ANIMATION_IR_SCHEMA)
        self._complete_stage(state, "animation_code")
        self._stage(state, "validation", 40)
        document = self._validated_document(raw_document, request, adapter, config, key, state)
        state["document"] = document.to_dict(); (job_dir / "animation_ir.json").write_text(json.dumps(document.to_dict(), indent=2), encoding="utf-8"); self._save(state)
        self._complete_stage(state, "validation")
        self._stage(state, "rendering", 45); state["scene_status"] = {scene.id: "queued" for scene in document.scenes}; self._save(state)
        def progress(message: str) -> None:
            state["progress_message"] = message
            if "shot=" in message:
                try:
                    shot = int(message.split("shot=", 1)[1].split()[0]); state["scene_status"][document.scenes[shot - 1].id] = "rendering"
                except (ValueError, IndexError, KeyError): pass
            if "ANIMATEME_EXPORT" in message:
                self._complete_stage(state, "rendering")
                state["stage"] = "export"; state["progress"] = 90
                state["stages"]["export"] = "running"
            self._save(state)
        result = self.render_manager.render(document, source_dir=job_dir, output=job_dir / "output.mp4", on_progress=progress, job_id=job_id, work_dir=job_dir)
        self._complete_stage(state, "export")
        state["output"] = result.output; state["status"] = "complete"; state["stage"] = "complete"; state["progress"] = 100; state["scene_status"] = {scene.id: "complete" for scene in document.scenes}; self._save(state)

    def _validated_document(self, raw: dict[str, Any], request: StoryRequest, adapter: ProviderAdapter, config: ProviderConfig, key: str, state: dict[str, Any]) -> AnimationDocument:
        current = raw
        for attempt in range(self.max_repairs + 1):
            state["stage"] = "validation"; state["stages"]["validation"] = "running"; self._save(state)
            try: document = AnimationDocument.from_dict(current)
            except (KeyError, TypeError, ValueError, AttributeError) as exc:
                issues = [EngineIssue("INVALID_AI_IR", str(exc), hint="Return a complete JSON Animation IR object.")]
            else:
                document.render.width = request.width or document.render.width; document.render.height = request.height or document.render.height; document.render.fps = request.fps
                issues = validate_document(document)
                issues.extend(_validate_production(document, request))
                if not issues: return document
            state["repair_attempt"] = attempt + 1; state["repair_issues"] = [issue.as_dict() for issue in issues]; self._save(state)
            if attempt >= self.max_repairs: raise ProductionError("AI-generated Animation IR could not be validated", issues=issues)
            state["stage"] = "repair"; state["stages"]["repair"] = "running"; self._save(state)
            current = self._json_call(adapter, config, key, REPAIR_SYSTEM, repair_prompt(current, [issue.as_dict() for issue in issues]), response_schema=ANIMATION_IR_SCHEMA)
        raise ProductionError("Animation IR repair exhausted")

    def _provider(self, task: str, assignments: dict[str, str]) -> tuple[ProviderAdapter, ProviderConfig, str]:
        provider_id = assignments.get(task) or self.provider_store.default_id()
        if not provider_id: raise ProviderError("No AI provider is configured", issues=[EngineIssue("NO_PROVIDER_CONFIGURED", f"Configure a provider for task {task!r} before starting production")])
        config, key = self.provider_store.get(provider_id)
        return self.providers.get(config.kind), config, key

    def _ensure_provider_available(self, task: str, assignments: dict[str, str]) -> None:
        self._provider(task, assignments)

    def _json_call(self, adapter: ProviderAdapter, config: ProviderConfig, key: str, system: str, user: str, response_schema: dict[str, Any] | None = None) -> dict[str, Any]:
        response = adapter.complete(config, key, [{"role": "system", "content": system}, {"role": "user", "content": user}], json_mode=True, response_schema=response_schema)
        try: return _parse_json(response.text)
        except (json.JSONDecodeError, ValueError) as exc: raise ProductionError("AI provider returned non-JSON output where JSON was required", issues=[EngineIssue("NON_JSON_AI_OUTPUT", str(exc), hint="Enable structured output if the model supports it, or choose a model with reliable JSON output.")]) from exc

    def _stage(self, state: dict[str, Any], stage: str, progress: int) -> None:
        state["status"] = "running"; state["stage"] = stage; state["progress"] = progress; state["stages"][stage] = "running"; self._save(state)

    def _complete_stage(self, state: dict[str, Any], stage: str) -> None:
        state["stages"][stage] = "complete"
        self._save(state)

    def _save(self, state: dict[str, Any]) -> None:
        state["updated_at"] = _now(); path = self.jobs_root / state["job_id"] / "production.json"; path.parent.mkdir(parents=True, exist_ok=True); temp = path.with_suffix(".tmp"); temp.write_text(json.dumps(state, indent=2, default=str), encoding="utf-8"); temp.replace(path)


def _parse_json(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("\n", 1)[1] if "\n" in cleaned else cleaned
        cleaned = cleaned.rsplit("```", 1)[0]
    try: return json.loads(cleaned)
    except json.JSONDecodeError:
        start, end = cleaned.find("{"), cleaned.rfind("}")
        if start < 0 or end <= start: raise
        return json.loads(cleaned[start:end + 1])


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _project_title(state: dict[str, Any]) -> str:
    plan_title = state.get("story_plan", {}).get("title")
    if plan_title:
        return _clean_title(str(plan_title)) or "Untitled production"

    saved_title = state.get("title")
    if saved_title:
        cleaned_saved_title = _clean_title(str(saved_title))
        if cleaned_saved_title:
            return cleaned_saved_title

    prompt = str(state.get("request", {}).get("prompt", "")).strip()
    if not prompt:
        return "Untitled production"




    title_match = re.search(
        r"\b(?:titled|called|named)\s+(?:as\s+)?[\"“']?([^\"”'\n,.!?]+)",
        prompt,
        re.IGNORECASE,
    )
    if title_match:
        return _clean_title(title_match.group(1)) or "Untitled production"

    quoted = re.search(r"[\"“']([^\"”']{1,80})[\"”']", prompt)
    if quoted:
        return _clean_title(quoted.group(1)) or "Untitled production"

    cleaned = _clean_title(prompt)
    if len(cleaned) <= 80 and not re.match(
        r"^(?:create|generate|make|write|animate|produce)\b",
        cleaned,
        re.IGNORECASE,
    ):
        return cleaned
    return "Untitled production"


def _clean_title(value: str) -> str:
    cleaned = re.sub(r"(?m)^\s{0,3}#{1,6}\s*", "", value)
    cleaned = re.sub(r"[*_~`]+", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned.strip(" \t\r\n:-\"'“”")


def _validate_production(document: AnimationDocument, request: StoryRequest) -> list[EngineIssue]:
    issues: list[EngineIssue] = []
    total_duration = sum(scene.duration for scene in document.scenes)
    if abs(total_duration - request.duration) > 0.05:
        issues.append(EngineIssue(
            "INVALID_TOTAL_DURATION",
            f"Scene durations total {total_duration:g}s; expected {request.duration:g}s",
            "scenes",
            "Set scene durations so their sum exactly matches the requested duration.",
        ))

    prompt = request.prompt.lower()
    character_signatures: dict[str, tuple[Any, ...]] = {}
    scene_variations: set[str] = set()
    for scene_index, scene in enumerate(document.scenes):
        path = f"scenes[{scene_index}]"
        scene_variations.add(repr(scene.background) + "|" + repr(scene.environment))
        if not scene.environment:
            issues.append(EngineIssue(
                "MISSING_SCENE_ENVIRONMENT",
                "Scene environment is empty",
                f"{path}.environment",
                "Describe the environment, weather, lighting, and generated elements.",
            ))
        if not scene.lights:
            issues.append(EngineIssue(
                "MISSING_SCENE_LIGHTING",
                "Scene has no lighting",
                f"{path}.lights",
                "Add at least one light with a real transform.",
            ))
        if not scene.cameras:
            issues.append(EngineIssue(
                "MISSING_CAMERA",
                "Scene has no camera",
                f"{path}.cameras",
                "Add a camera with location keyframes.",
            ))
        for camera_index, camera in enumerate(scene.cameras):
            location_frames = camera.keyframes.get("location", [])
            if len(location_frames) < 2:
                issues.append(EngineIssue(
                    "NO_CAMERA_MOVEMENT",
                    "Camera has no real location movement",
                    f"{path}.cameras[{camera_index}].keyframes.location",
                    "Add at least two ordered location keyframes.",
                ))
        for character_index, character in enumerate(scene.characters):
            signature = (character.style, tuple(character.color), character.asset)
            previous = character_signatures.setdefault(character.id, signature)
            if previous != signature:
                issues.append(EngineIssue(
                    "INCONSISTENT_CHARACTER",
                    f"Character {character.id!r} changes appearance across scenes",
                    f"{path}.characters[{character_index}]",
                    "Reuse the same character style, color, and asset across scenes.",
                ))
            if not character.actions:
                issues.append(EngineIssue(
                    "MISSING_CHARACTER_ACTION",
                    f"Character {character.id!r} has no actual action",
                    f"{path}.characters[{character_index}].actions",
                    "Add a typed action with start/end frames.",
                ))
            for action_index, action in enumerate(character.actions):
                if not isinstance(action, dict) or not action.get("type"):
                    issues.append(EngineIssue(
                        "INVALID_CHARACTER_ACTION",
                        f"Character {character.id!r} has an invalid action",
                        f"{path}.characters[{character_index}].actions[{action_index}]",
                        "Set action.type and start/end frames.",
                    ))

        if "rain" in prompt:
            rain_particles = [
                item for item in scene.particles
                if "rain" in str(item.get("type", "")).lower()
            ]
            if not rain_particles:
                issues.append(EngineIssue(
                    "MISSING_RAIN_PARTICLES",
                    "Rain requested by the story has no particle generation",
                    f"{path}.particles",
                    "Add a rain particle effect with count and frame range.",
                ))
        if "match" in prompt:
            match_effects = [
                item for item in scene.effects
                if "match" in str(item.get("type", "")).lower()
                or "flame" in str(item.get("type", "")).lower()
            ]
            if not match_effects:
                issues.append(EngineIssue(
                    "MISSING_MATCH_EFFECT",
                    "The match action has no generated effect",
                    f"{path}.effects",
                    "Add a match/flame effect with a frame range.",
                ))
        if "window" in prompt:
            window_effects = [
                item for item in scene.effects
                if "window" in str(item.get("type", "")).lower()
                or "light" in str(item.get("type", "")).lower()
            ]
            if not window_effects:
                issues.append(EngineIssue(
                    "MISSING_WINDOW_EFFECT",
                    "The window-lighting action has no generated effect",
                    f"{path}.effects",
                    "Add a window-lighting effect with a frame range.",
                ))

    if len(document.scenes) > 1 and len(scene_variations) < 2:
        issues.append(EngineIssue(
            "NO_SCENE_VARIATION",
            "Scenes do not contain meaningful visual changes",
            "scenes",
            "Change backgrounds, environments, camera positions, or lighting between scenes.",
        ))
    return issues


def _issues_for_exception(exc: Exception) -> list[dict[str, Any]]:
    if hasattr(exc, "issues"): return [issue.as_dict() for issue in exc.issues]  # type: ignore[attr-defined]
    return [EngineIssue("PRODUCTION_FAILED", str(exc)).as_dict()]
