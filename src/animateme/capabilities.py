"""Runtime capability discovery for external production tools."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from dataclasses import asdict, dataclass


@dataclass
class ToolCapability:
    name: str
    available: bool
    executable: str | None = None
    version: str | None = None
    detail: str | None = None


def _tool(name: str, env_name: str, version_args: list[str]) -> ToolCapability:
    executable = os.environ.get(env_name) or shutil.which(name)
    if not executable:
        candidates = []
        if name == "blender" and os.name == "nt":
            candidates.extend(Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")).glob("Blender Foundation/Blender */blender.exe"))
            candidates.extend(Path(os.environ.get("LOCALAPPDATA", r"C:\Users\Public")).glob("Programs/Blender Foundation/Blender */blender.exe"))
        if name == "ffmpeg" and os.name == "nt":
            candidates.extend([Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "ffmpeg" / "bin" / "ffmpeg.exe", Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "chocolatey" / "bin" / "ffmpeg.exe"])
        if name == "ffprobe":
            candidates.extend([Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "ffmpeg" / "bin" / "ffprobe.exe", Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "chocolatey" / "bin" / "ffprobe.exe"])
            ffmpeg = os.environ.get("ANIMATEME_FFMPEG")
            if ffmpeg:
                candidates.append(Path(ffmpeg).with_name("ffprobe.exe"))
        existing = next((path for path in candidates if path.is_file()), None)
        executable = str(existing) if existing else None
    if not executable:
        return ToolCapability(name, False, detail=f"{name} was not found on PATH or in {env_name}")
    try:
        output = subprocess.run([executable, *version_args], capture_output=True, text=True, timeout=10, check=False)
        text = (output.stdout or output.stderr).splitlines()
        return ToolCapability(name, True, executable, text[0].strip() if text else None)
    except (OSError, subprocess.SubprocessError) as exc:
        return ToolCapability(name, False, executable, detail=str(exc))


def detect_capabilities() -> dict[str, dict]:
    return {"python": asdict(_tool("python", "ANIMATEME_PYTHON", ["--version"])), "blender": asdict(_tool("blender", "ANIMATEME_BLENDER", ["--version"])), "ffmpeg": asdict(_tool("ffmpeg", "ANIMATEME_FFMPEG", ["-version"])), "ffprobe": asdict(_tool("ffprobe", "ANIMATEME_FFPROBE", ["-version"]))}
