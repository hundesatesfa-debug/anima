from __future__ import annotations

import tempfile
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from ..assets import AssetManager
from ..errors import EngineIssue, RenderError
from ..ir import AnimationDocument
from ..validation import ensure_valid
from .blender_backend import BlenderBackend
from .ffmpeg import VideoExporter


@dataclass
class RenderResult:
    job_id: str
    output: str | None
    work_dir: str
    progress: list[str] = field(default_factory=list)
    issues: list[EngineIssue] = field(default_factory=list)
    verification: dict | None = None

    def as_dict(self) -> dict:
        return {"job_id": self.job_id, "output": self.output, "work_dir": self.work_dir, "progress": self.progress, "issues": [x.as_dict() for x in self.issues], "verification": self.verification}


class RenderManager:
    def __init__(self, *, jobs_root: str | Path = "renders", timeout_seconds: int = 3600):
        self.jobs_root = Path(jobs_root).resolve(); self.timeout_seconds = timeout_seconds

    def render(self, document: AnimationDocument, *, source_dir: str | Path, output: str | Path, on_progress: Callable[[str], None] | None = None, job_id: str | None = None, work_dir: str | Path | None = None, scene_indices: list[int] | None = None, cancel_event: threading.Event | None = None) -> RenderResult:
        ensure_valid(document, source_dir=source_dir, require_assets=False)
        asset_issues = AssetManager(source_dir).validate(document)
        if asset_issues:
            raise RenderError("Asset validation failed", issues=asset_issues)
        job_id = job_id or uuid.uuid4().hex[:12]
        work_dir = Path(work_dir).resolve() if work_dir else self.jobs_root / job_id
        work_dir.mkdir(parents=True, exist_ok=True)
        progress: list[str] = []
        def emit(message: str) -> None:
            progress.append(message)
            if on_progress: on_progress(message)
        BlenderBackend(timeout_seconds=self.timeout_seconds, on_progress=emit).render(document, work_dir, asset_root=source_dir, scene_indices=scene_indices, cancel_event=cancel_event)
        emit("ANIMATEME_EXPORT")
        exporter = VideoExporter(timeout_seconds=self.timeout_seconds)
        final_output = exporter.export(document, work_dir, output, source_dir=source_dir, cancel_event=cancel_event)
        return RenderResult(job_id, str(final_output), str(work_dir), progress, verification=exporter.last_verification)
