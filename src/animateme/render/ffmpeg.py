"""FFmpeg image-sequence and audio/video assembly."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from ..capabilities import detect_capabilities
from ..errors import CapabilityError, EngineIssue, RenderError
from ..ir import AnimationDocument


class VideoExporter:
    def __init__(self, *, timeout_seconds: int = 3600):
        self.timeout_seconds = timeout_seconds

    def _run(self, command: list[str], *, cwd: Path) -> None:
        try:
            process = subprocess.run(command, cwd=str(cwd), capture_output=True, text=True, timeout=self.timeout_seconds, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise RenderError("FFmpeg could not complete the export", issues=[EngineIssue("FFMPEG_EXECUTION_FAILED", str(exc))]) from exc
        if process.returncode:
            detail = (process.stderr or process.stdout)[-4000:]
            raise RenderError("FFmpeg failed while encoding the video", issues=[EngineIssue("FFMPEG_FAILED", detail)])

    def export(self, document: AnimationDocument, job_dir: str | Path, output: str | Path, *, source_dir: str | Path | None = None) -> Path:
        caps = detect_capabilities()["ffmpeg"]
        if not caps["available"] or not caps.get("executable"):
            raise CapabilityError("FFmpeg is required for MP4 export", issues=[EngineIssue("FFMPEG_NOT_AVAILABLE", caps.get("detail", "FFmpeg was not found"), hint="Install FFmpeg and set ANIMATEME_FFMPEG if it is not on PATH.")])
        job_dir = Path(job_dir).resolve(); output = Path(output).resolve(); output.parent.mkdir(parents=True, exist_ok=True)
        shot_files: list[Path] = []
        for index, scene in enumerate(document.scenes):
            shot_dir = job_dir / f"shot_{index + 1:03d}"
            shot_output = job_dir / f"shot_{index + 1:03d}.mp4"
            frames = sorted(shot_dir.glob("frame_*.png"))
            if not frames:
                raise RenderError("No Blender frames were found for a scene", issues=[EngineIssue("NO_RENDER_FRAMES", f"Missing frames in {shot_dir}")])
            command = [caps["executable"], "-y", "-framerate", str(document.render.fps), "-i", str(shot_dir / "frame_%04d.png"), "-c:v", "libx264", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(shot_output)]
            self._run(command, cwd=job_dir)
            shot_files.append(shot_output)
        transitions = [float(scene.transition.get("duration", 0)) if scene.transition.get("type") == "crossfade" else 0.0 for scene in document.scenes]
        if any(transitions[1:]):
            inputs = [item for shot in shot_files for item in ("-i", str(shot))]
            graph_parts = []
            previous = "0:v"; elapsed = float(document.scenes[0].duration)
            for index in range(1, len(shot_files)):
                duration = min(transitions[index], float(document.scenes[index - 1].duration), float(document.scenes[index].duration))
                if duration <= 0:
                    graph_parts.append(f"[{previous}][{index}:v]concat=n=2:v=1:a=0[v{index}]")
                    elapsed += float(document.scenes[index].duration); previous = f"v{index}"; continue
                offset = max(0.0, elapsed - duration)
                graph_parts.append(f"[{previous}][{index}:v]xfade=transition=fade:duration={duration}:offset={offset}[v{index}]")
                elapsed += float(document.scenes[index].duration) - duration; previous = f"v{index}"
            video_command = [caps["executable"], "-y", *inputs, "-filter_complex", ";".join(graph_parts), "-map", f"[{previous}]", "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(job_dir / "assembled.mp4")]
            self._run(video_command, cwd=job_dir)
            assembled = job_dir / "assembled.mp4"
        else:
            concat = job_dir / "concat.txt"
            concat_entries = []
            for path in shot_files:
                concat_entries.append("file '" + path.as_posix().replace("'", "'\\''") + "'")
            concat.write_text("\n".join(concat_entries), encoding="utf-8")
            assembled = job_dir / "assembled.mp4"
            concat_command = [caps["executable"], "-y", "-f", "concat", "-safe", "0", "-i", str(concat), "-c", "copy", str(assembled)]
            self._run(concat_command, cwd=job_dir)

        audio_tracks = []
        elapsed = 0.0
        root = Path(source_dir or ".").resolve()
        for scene in document.scenes:
            for track in scene.audio:
                path = (root / track.path).resolve()
                if not path.exists():
                    raise RenderError("Audio validation failed", issues=[EngineIssue("AUDIO_NOT_FOUND", f"Audio file not found: {track.path}")])
                audio_tracks.append((path, int(round((elapsed + track.start) * 1000)), track.volume))
            elapsed += scene.duration
        if audio_tracks:
            inputs = ["-i", str(assembled)]
            filters = []
            labels = []
            for index, (path, delay, volume) in enumerate(audio_tracks, start=1):
                inputs += ["-i", str(path)]
                label = f"a{index}"; labels.append(f"[{label}]")
                filters.append(f"[{index}:a]adelay={delay}|{delay},volume={volume}[{label}]")
            filters.append("".join(labels) + f"amix=inputs={len(labels)}:duration=longest:dropout_transition=3[aout]")
            audio_command = [caps["executable"], "-y", *inputs, "-filter_complex", ";".join(filters), "-map", "0:v:0", "-map", "[aout]", "-c:v", "copy", "-c:a", "aac", "-shortest", str(output)]
            self._run(audio_command, cwd=job_dir)
        else:
            assembled.replace(output)
        if not output.exists():
            raise RenderError("FFmpeg completed without producing the requested MP4", issues=[EngineIssue("OUTPUT_NOT_CREATED", str(output))])
        return output
