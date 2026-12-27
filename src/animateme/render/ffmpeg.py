"""FFmpeg image-sequence and audio/video assembly."""

from __future__ import annotations

import json
import re
import subprocess
import threading
import time
from pathlib import Path

from ..capabilities import detect_capabilities
from ..errors import CapabilityError, EngineIssue, RenderError
from ..ir import AnimationDocument


class VideoExporter:
    def __init__(self, *, timeout_seconds: int = 3600):
        self.timeout_seconds = timeout_seconds
        self.last_verification: dict | None = None

    def _run(
        self,
        command: list[str],
        *,
        cwd: Path,
        cancel_event: threading.Event | None = None,
    ) -> None:
        try:
            process = subprocess.Popen(
                command,
                cwd=str(cwd),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            deadline = time.monotonic() + self.timeout_seconds
            while True:
                if cancel_event and cancel_event.is_set():
                    process.kill()
                    process.communicate()
                    raise RenderError(
                        "FFmpeg export was cancelled",
                        issues=[
                            EngineIssue(
                                "FFMPEG_CANCELLED",
                                "The production was cancelled",
                            )
                        ],
                    )
                try:
                    output, _ = process.communicate(timeout=0.25)
                    break
                except subprocess.TimeoutExpired:
                    if time.monotonic() >= deadline:
                        process.kill()
                        process.communicate()
                        raise RenderError(
                            "FFmpeg export exceeded the configured timeout",
                            issues=[
                                EngineIssue(
                                    "FFMPEG_TIMEOUT",
                                    f"Timeout after {self.timeout_seconds} seconds",
                                )
                            ],
                        )
        except OSError as exc:
            raise RenderError(
                "FFmpeg could not complete the export",
                issues=[
                    EngineIssue("FFMPEG_EXECUTION_FAILED", str(exc))
                ],
            ) from exc
        if process.returncode:
            detail = output[-4000:] if output else "FFmpeg returned a non-zero exit code"
            raise RenderError(
                "FFmpeg failed while encoding the video",
                issues=[EngineIssue("FFMPEG_FAILED", detail)],
            )

    def export(
        self,
        document: AnimationDocument,
        job_dir: str | Path,
        output: str | Path,
        *,
        source_dir: str | Path | None = None,
        cancel_event: threading.Event | None = None,
    ) -> Path:
        caps = detect_capabilities()["ffmpeg"]
        if not caps["available"] or not caps.get("executable"):
            raise CapabilityError(
                "FFmpeg is required for MP4 export",
                issues=[
                    EngineIssue(
                        "FFMPEG_NOT_AVAILABLE",
                        caps.get("detail", "FFmpeg was not found"),
                        hint="Install FFmpeg and set ANIMATEME_FFMPEG if it is not on PATH.",
                    )
                ],
            )
        job_dir = Path(job_dir).resolve()
        output = Path(output).resolve()
        output.parent.mkdir(parents=True, exist_ok=True)
        temporary_output = output.with_suffix(".tmp.mp4")
        temporary_output.unlink(missing_ok=True)

        shot_files: list[Path] = []
        for index, scene in enumerate(document.scenes):
            shot_dir = job_dir / f"shot_{index + 1:03d}"
            shot_output = job_dir / f"shot_{index + 1:03d}.mp4"
            frames = sorted(shot_dir.glob("frame_*.png"))
            if not frames:
                raise RenderError(
                    "No Blender frames were found for a scene",
                    issues=[
                        EngineIssue(
                            "NO_RENDER_FRAMES",
                            f"Missing frames in {shot_dir}",
                        )
                    ],
                )
            command = [
                caps["executable"],
                "-y",
                "-framerate",
                str(document.render.fps),
                "-i",
                str(shot_dir / "frame_%04d.png"),
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
                str(shot_output),
            ]
            self._run(command, cwd=job_dir, cancel_event=cancel_event)
            shot_files.append(shot_output)

        transitions = [
            float(scene.transition.get("duration", 0))
            if scene.transition.get("type") == "crossfade"
            else 0.0
            for scene in document.scenes
        ]
        if any(transitions[1:]):
            inputs = [
                item
                for shot in shot_files
                for item in ("-i", str(shot))
            ]
            graph_parts = []
            previous = "0:v"
            elapsed = float(document.scenes[0].duration)
            for index in range(1, len(shot_files)):
                duration = min(
                    transitions[index],
                    float(document.scenes[index - 1].duration),
                    float(document.scenes[index].duration),
                )
                if duration <= 0:
                    graph_parts.append(
                        f"[{previous}][{index}:v]"
                        f"concat=n=2:v=1:a=0[v{index}]"
                    )
                    elapsed += float(document.scenes[index].duration)
                    previous = f"v{index}"
                    continue
                offset = max(0.0, elapsed - duration)
                graph_parts.append(
                    f"[{previous}][{index}:v]"
                    f"xfade=transition=fade:duration={duration}:"
                    f"offset={offset}[v{index}]"
                )
                elapsed += (
                    float(document.scenes[index].duration) - duration
                )
                previous = f"v{index}"
            video_command = [
                caps["executable"],
                "-y",
                *inputs,
                "-filter_complex",
                ";".join(graph_parts),
                "-map",
                f"[{previous}]",
                "-an",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                str(job_dir / "assembled.mp4"),
            ]
            self._run(
                video_command,
                cwd=job_dir,
                cancel_event=cancel_event,
            )
            assembled = job_dir / "assembled.mp4"
        else:
            concat = job_dir / "concat.txt"
            concat_entries = [
                "file '" + path.as_posix().replace("'", "'\\''") + "'"
                for path in shot_files
            ]
            concat.write_text("\n".join(concat_entries), encoding="utf-8")
            assembled = job_dir / "assembled.mp4"
            concat_command = [
                caps["executable"],
                "-y",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(concat),
                "-c",
                "copy",
                str(assembled),
            ]
            self._run(
                concat_command,
                cwd=job_dir,
                cancel_event=cancel_event,
            )

        audio_tracks = []
        elapsed = 0.0
        root = Path(source_dir or ".").resolve()
        for scene in document.scenes:
            for track in scene.audio:
                path = (root / track.path).resolve()
                if not path.exists():
                    raise RenderError(
                        "Audio validation failed",
                        issues=[
                            EngineIssue(
                                "AUDIO_NOT_FOUND",
                                f"Audio file not found: {track.path}",
                            )
                        ],
                    )
                audio_tracks.append(
                    (
                        path,
                        int(round((elapsed + track.start) * 1000)),
                        track.volume,
                        track.end,
                        track.fade_in,
                        track.fade_out,
                        track.loop,
                    )
                )
            elapsed += scene.duration

        if audio_tracks:
            inputs = ["-i", str(assembled)]
            filters = []
            labels = []
            for index, (
                path,
                delay,
                volume,
                end,
                fade_in,
                fade_out,
                loop,
            ) in enumerate(
                audio_tracks,
                start=1,
            ):
                inputs += (
                    ["-stream_loop", "-1", "-i", str(path)]
                    if loop
                    else ["-i", str(path)]
                )
                label = f"a{index}"
                labels.append(f"[{label}]")
                chain = (
                    f"[{index}:a]adelay={delay}|{delay},"
                    f"volume={volume}"
                )
                if end is not None:
                    chain += f",atrim=duration={end}"
                if fade_in > 0:
                    chain += f",afade=t=in:st=0:d={fade_in}"
                if fade_out > 0:
                    fade_start = max(0.0, (end or 0.0) - fade_out)
                    chain += f",afade=t=out:st={fade_start}:d={fade_out}"
                filters.append(chain + f"[{label}]")
            filters.append(
                "".join(labels)
                + f"amix=inputs={len(labels)}:"
                "duration=longest:dropout_transition=3[aout]"
            )
            audio_command = [
                caps["executable"],
                "-y",
                *inputs,
                "-filter_complex",
                ";".join(filters),
                "-map",
                "0:v:0",
                "-map",
                "[aout]",
                "-c:v",
                "copy",
                "-c:a",
                "aac",
                "-t",
                str(sum(scene.duration for scene in document.scenes)),
                str(temporary_output),
            ]
            self._run(
                audio_command,
                cwd=job_dir,
                cancel_event=cancel_event,
            )
        else:
            assembled.replace(temporary_output)

        if cancel_event and cancel_event.is_set():
            temporary_output.unlink(missing_ok=True)
            raise RenderError(
                "FFmpeg export was cancelled",
                issues=[
                    EngineIssue(
                        "FFMPEG_CANCELLED",
                        "The production was cancelled",
                    )
                ],
            )
        self.last_verification = self.verify_output(
            document,
            temporary_output,
            audio_expected=bool(audio_tracks),
        )
        temporary_output.replace(output)
        return output

    def verify_output(
        self,
        document: AnimationDocument,
        output: str | Path,
        *,
        audio_expected: bool = False,
    ) -> dict:
        output = Path(output).resolve()
        if not output.is_file() or output.stat().st_size <= 0:
            raise RenderError(
                "FFmpeg completed without a valid MP4 file",
                issues=[EngineIssue("OUTPUT_NOT_CREATED", str(output))],
            )
        caps = detect_capabilities()
        ffprobe = caps["ffprobe"]
        if not ffprobe["available"] or not ffprobe.get("executable"):
            raise CapabilityError(
                "ffprobe is required for MP4 verification",
                issues=[
                    EngineIssue(
                        "FFPROBE_NOT_AVAILABLE",
                        ffprobe.get("detail", "ffprobe was not found"),
                    )
                ],
            )
        command = [
            ffprobe["executable"],
            "-v",
            "error",
            "-count_frames",
            "-show_streams",
            "-show_format",
            "-of",
            "json",
            str(output),
        ]
        try:
            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=self.timeout_seconds,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise RenderError(
                "ffprobe could not inspect the MP4",
                issues=[
                    EngineIssue("FFPROBE_EXECUTION_FAILED", str(exc))
                ],
            ) from exc
        if result.returncode:
            raise RenderError(
                "ffprobe could not inspect the MP4",
                issues=[
                    EngineIssue(
                        "FFPROBE_FAILED",
                        (result.stderr or result.stdout)[-4000:],
                    )
                ],
            )
        try:
            probe = json.loads(result.stdout)
        except json.JSONDecodeError as exc:
            raise RenderError(
                "ffprobe returned invalid JSON",
                issues=[EngineIssue("FFPROBE_INVALID_OUTPUT", str(exc))],
            ) from exc

        streams = probe.get("streams", [])
        video = next(
            (
                stream
                for stream in streams
                if stream.get("codec_type") == "video"
            ),
            None,
        )
        audio = next(
            (
                stream
                for stream in streams
                if stream.get("codec_type") == "audio"
            ),
            None,
        )
        if video is None:
            raise RenderError(
                "MP4 has no video stream",
                issues=[EngineIssue("NO_VIDEO_STREAM", str(output))],
            )
        if audio_expected and audio is None:
            raise RenderError(
                "MP4 has no expected audio stream",
                issues=[EngineIssue("NO_AUDIO_STREAM", str(output))],
            )
        if video.get("codec_name") != "h264":
            raise RenderError(
                "MP4 does not use H.264 video",
                issues=[
                    EngineIssue(
                        "INVALID_VIDEO_CODEC",
                        str(video.get("codec_name")),
                    )
                ],
            )
        width, height = int(video.get("width", 0)), int(
            video.get("height", 0)
        )
        if (width, height) != (
            document.render.width,
            document.render.height,
        ):
            raise RenderError(
                "MP4 resolution does not match the render settings",
                issues=[
                    EngineIssue(
                        "INVALID_RESOLUTION",
                        f"Expected {document.render.width}x"
                        f"{document.render.height}, got {width}x{height}",
                    )
                ],
            )
        fps = _parse_fps(
            video.get("avg_frame_rate") or video.get("r_frame_rate")
        )
        if abs(fps - document.render.fps) > 0.05:
            raise RenderError(
                "MP4 frame rate does not match the render settings",
                issues=[
                    EngineIssue(
                        "INVALID_FPS",
                        f"Expected {document.render.fps}, got {fps}",
                    )
                ],
            )
        duration = float(
            probe.get("format", {}).get("duration", 0)
            or video.get("duration", 0)
        )
        expected_duration = sum(
            scene.duration for scene in document.scenes
        )
        if abs(duration - expected_duration) > max(
            0.5,
            2.0 / document.render.fps,
        ):
            raise RenderError(
                "MP4 duration does not match the animation",
                issues=[
                    EngineIssue(
                        "INVALID_DURATION",
                        f"Expected {expected_duration:g}s, "
                        f"got {duration:g}s",
                    )
                ],
            )
        frame_count = int(
            video.get("nb_read_frames")
            or video.get("nb_frames")
            or 0
        )
        expected_frames = round(
            expected_duration * document.render.fps
        )
        if frame_count <= 0 or abs(frame_count - expected_frames) > max(
            2,
            document.render.fps * 0.1,
        ):
            raise RenderError(
                "MP4 frame count is implausible",
                issues=[
                    EngineIssue(
                        "INVALID_FRAME_COUNT",
                        f"Expected about {expected_frames}, "
                        f"got {frame_count}",
                    )
                ],
            )

        ffmpeg = detect_capabilities()["ffmpeg"]
        try:
            decode = subprocess.run(
                [
                    ffmpeg["executable"],
                    "-v",
                    "info",
                    "-i",
                    str(output),
                    "-vf",
                    "blackdetect=d=0.1:pix_th=0.10",
                    "-an",
                    "-f",
                    "null",
                    "-",
                ],
                capture_output=True,
                text=True,
                timeout=self.timeout_seconds,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise RenderError(
                "FFmpeg could not decode the MP4",
                issues=[
                    EngineIssue("MP4_DECODE_FAILED", str(exc))
                ],
            ) from exc
        if decode.returncode:
            raise RenderError(
                "MP4 decode failed",
                issues=[
                    EngineIssue(
                        "MP4_DECODE_FAILED",
                        (decode.stderr or decode.stdout)[-4000:],
                    )
                ],
            )
        black_duration = sum(
            float(value)
            for value in re.findall(
                r"black_duration:(\d+(?:\.\d+)?)",
                decode.stderr or decode.stdout,
            )
        )
        if black_duration >= expected_duration * 0.95:
            raise RenderError(
                "MP4 contains only empty or black frames",
                issues=[
                    EngineIssue(
                        "BLACK_OR_EMPTY_VIDEO",
                        f"Detected {black_duration:g}s of black frames",
                    )
                ],
            )

        return {
            "exists": True,
            "size": output.stat().st_size,
            "codec": video.get("codec_name"),
            "width": width,
            "height": height,
            "fps": fps,
            "duration": duration,
            "frame_count": frame_count,
            "audio_stream": bool(audio),
            "decode_ok": True,
            "black_duration": black_duration,
        }


def _parse_fps(value: str | None) -> float:
    if not value or value == "0/0":
        return 0.0
    try:
        numerator, denominator = value.split("/", 1)
        return float(numerator) / float(denominator)
    except (ValueError, ZeroDivisionError):
        return 0.0
