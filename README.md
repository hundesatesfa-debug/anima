# AnimateMe

AnimateMe is a universal, AI-ready animation engine. It turns safe, structured animation descriptions into an Animation Intermediate Representation (Animation IR), generates a Blender scene, and assembles a real H.264 MP4 with FFmpeg.

The first milestone is intentionally honest about its runtime boundary: Python, Blender, and FFmpeg are detected at startup. If Blender or FFmpeg is unavailable, validation and scene-generation remain usable, but rendering returns a structured capability error instead of a fake video.

## Quick start

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev,yaml]"
animateme capabilities
animateme validate examples\multi_scene.json
animateme render examples\multi_scene.json --output renders\multi_scene.mp4 --quality preview
```

Install Blender and FFmpeg separately and put both executables on `PATH` (or set `ANIMATEME_BLENDER` and `ANIMATEME_FFMPEG`). The engine uses Blender in background mode and FFmpeg for final H.264 assembly.

## Input formats

The adapter layer supports:

- JSON and optional YAML documents containing Animation IR.
- JavaScript modules that export a JSON-compatible object (`module.exports = {...}` or `export default {...}`). They are parsed as data, never executed.
- Python scripts using the safe `animateme.dsl` builder. The AST adapter permits only imports from `animateme.dsl`, assignments, calls, literals, and simple list/dict construction. Arbitrary Python is rejected.

Every adapter emits the same validated `AnimationDocument`. Unsupported syntax produces an error with a source location and remediation hint.

## Architecture

`ir.py` defines the versioned schema. `adapters/` turns input into IR. `scene/` resolves assets and validates scene references. `render/blender_backend.py` emits a Blender Python program and runs it headlessly. `render/ffmpeg.py` assembles rendered shots and audio. `api.py` provides a small localhost JSON API for AI agents, with job status and structured errors.

The initial backend implements procedural environments, articulated subjects, keyframed transforms, camera shots, lighting, materials, particles, scene transitions, and WAV/MP3 audio references. Imported assets use Blender's native GLB/glTF, FBX, OBJ, PNG, JPEG, and SVG importers when the referenced file exists. Advanced rig retargeting and phoneme-level lip sync are represented by explicit IR fields and return capability-aware warnings until a rig/phoneme provider is configured.

## CLI

```text
animateme capabilities
animateme validate <input>
animateme ir <input> [--pretty]
animateme generate-blender <input> --output scene.py
animateme render <input> --output movie.mp4 [--quality preview|draft|final]
animateme serve [--host 127.0.0.1] [--port 8765]
```

The project includes `examples/multi_scene.json`, `examples/character_scene.py`, and `examples/javascript_scene.js`. Run the tests with `pytest`.

## AI production mode

The AI layer is an orchestration layer over the same `AnimationDocument` validator and `RenderManager`; it does not create a second renderer. Configure a provider, then start the local UI/API:

```powershell
animateme providers add openai --base-url https://api.example.com/v1 --model your-model --structured-output
animateme serve --port 8765
```

Open `http://127.0.0.1:8765/`. The provider form stores API keys with Windows DPAPI and never returns them from the API. The production pipeline runs story development, storyboard generation, asset planning, Animation IR generation, validation/repair, and the existing Blender/FFmpeg render manager. Providers may be OpenAI-compatible, Anthropic Messages, Gemini, or a future adapter registered in `ProviderRegistry`; the provider list is intentionally not a closed enum.

The API endpoints are:

```text
GET  /v1/providers
POST /v1/providers
DELETE /v1/providers/{id}
POST /v1/providers/{id}/test
POST /v1/productions
GET  /v1/productions/{job_id}
GET  /v1/productions/{job_id}/download
POST /v1/productions/{job_id}/scenes/{scene_id}/regenerate
```

No AI provider is bundled or mocked. A real provider credential is required to run an end-to-end natural-language production. Image-generation providers have an extension point, while the first production path intentionally prefers procedural assets so generated scenes remain renderable by the current Blender backend.

## Security model

Code adapters parse scripts into a constrained data model. The renderer launches only the generated Blender script with a sanitized environment, an optional timeout, and an output directory rooted under the job workspace. Untrusted source code is never imported into the rendering process.

## Current status

Implemented now: versioned IR, validation, JSON/YAML/JavaScript/Python DSL adapters, asset checks, Blender scene generation, headless render orchestration, FFmpeg H.264 assembly, audio references, progress events, API endpoints, capability detection, examples, and tests.

Explicitly not claimed as complete: production facial rig retargeting, generic arbitrary-code execution, cloud job isolation, and a full asset marketplace. These have interfaces or validation paths and are documented as capability gaps rather than silently approximated.
