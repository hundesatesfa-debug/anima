"""Local API and browser UI for AnimateMe."""

from __future__ import annotations

import json
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from .ai.production import ProductionManager
from .ai.providers import ProviderConfig, ProviderStore
from .ai.schemas import StoryRequest
from .capabilities import detect_capabilities
from .errors import AnimateMeError, EngineIssue
from .ir import AnimationDocument
from .render.manager import RenderManager
from .validation import validate_document


def create_server(
    host: str = "127.0.0.1",
    port: int = 8765,
    *,
    jobs_root: str | Path = "renders",
    provider_store: ProviderStore | None = None,
) -> ThreadingHTTPServer:
    legacy_state: dict[str, dict] = {}
    manager = RenderManager(jobs_root=jobs_root)
    production_manager = ProductionManager(
        jobs_root=jobs_root,
        provider_store=provider_store,
        render_manager=manager,
    )
    ui_path = Path(__file__).parent / "ui" / "index.html"

    class Handler(BaseHTTPRequestHandler):
        server_version = "AnimateMe/0.2"

        def _json(self, status: int, payload: dict) -> None:
            body = json.dumps(payload, indent=2).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _body(self) -> dict:
            length = int(self.headers.get("Content-Length", 0))
            if length > 10 * 1024 * 1024:
                raise ValueError("request body exceeds 10 MiB")
            value = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(value, dict):
                raise ValueError("request body must be a JSON object")
            return value

        def _path(self) -> str:
            return urlsplit(self.path).path.rstrip("/") or "/"

        def _ui(self) -> None:
            if not ui_path.is_file():
                self._json(404, {"ok": False, "error": "UI file not found"})
                return
            body = ui_path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            path = self._path()
            if path == "/":
                self._ui()
                return
            if path == "/health":
                self._json(
                    200,
                    {
                        "ok": True,
                        "service": "AnimateMe",
                        "capabilities": detect_capabilities(),
                    },
                )
                return
            if path == "/v1/providers":
                store = production_manager.provider_store
                self._json(
                    200,
                    {
                        "ok": True,
                        "providers": store.list(),
                        "default_provider": store.default_id(),
                        "last_selected": store.last_selected_id(),
                    },
                )
                return
            if path == "/v1/productions":
                self._json(200, {"ok": True, "projects": production_manager.list()})
                return
            if path.startswith("/v1/jobs/"):
                job_id = path.rsplit("/", 1)[-1]
                result = legacy_state.get(job_id)
                self._json(
                    404 if result is None else 200,
                    {"ok": False, "error": "job not found"}
                    if result is None
                    else result,
                )
                return
            if path.startswith("/v1/productions/"):
                pieces = path.split("/")
                job_id = pieces[3] if len(pieces) > 3 else ""
                if len(pieces) == 5 and pieces[4] in {"download", "preview"}:
                    self._download(job_id, inline=pieces[4] == "preview")
                    return
                try:
                    self._json(200, production_manager.get(job_id))
                except AnimateMeError as exc:
                    self._error(exc)
                return
            self._json(404, {"ok": False, "error": "unknown endpoint"})

        def _download(self, job_id: str, *, inline: bool = False) -> None:
            try:
                state = production_manager.get(job_id)
            except AnimateMeError as exc:
                self._error(exc)
                return
            output = Path(str(state.get("output", ""))).resolve()
            if state.get("status") != "complete" or not output.is_file():
                self._json(
                    409,
                    {"ok": False, "error": "production output is not ready"},
                )
                return
            disposition = "inline" if inline else "attachment"
            self.send_response(200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header(
                "Content-Disposition",
                f'{disposition}; filename="{output.name}"',
            )
            self.send_header("Content-Length", str(output.stat().st_size))
            self.end_headers()
            with output.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    self.wfile.write(chunk)

        def do_POST(self) -> None:
            try:
                path = self._path()
                payload = self._body()
                if path == "/v1/validate":
                    document = AnimationDocument.from_dict(
                        payload.get("document", payload)
                    )
                    issues = validate_document(document)
                    self._json(
                        200,
                        {
                            "ok": not issues,
                            "issues": [issue.as_dict() for issue in issues],
                        },
                    )
                    return
                if path == "/v1/render":
                    document = AnimationDocument.from_dict(payload["document"])
                    job_id = uuid.uuid4().hex[:12]
                    legacy_state[job_id] = {
                        "job_id": job_id,
                        "status": "queued",
                    }
                    output = Path(
                        payload.get("output", f"renders/{job_id}.mp4")
                    )

                    def run_legacy() -> None:
                        legacy_state[job_id]["status"] = "running"
                        try:
                            legacy_state[job_id].update(
                                status="complete",
                                result=manager.render(
                                    document,
                                    source_dir=Path.cwd(),
                                    output=output,
                                ).as_dict(),
                            )
                        except AnimateMeError as exc:
                            legacy_state[job_id].update(
                                status="failed",
                                issues=[
                                    issue.as_dict() for issue in exc.issues
                                ],
                                error=str(exc),
                            )

                    threading.Thread(
                        target=run_legacy,
                        daemon=True,
                    ).start()
                    self._json(202, legacy_state[job_id])
                    return
                if path == "/v1/providers":
                    config = ProviderConfig.from_dict(payload)
                    api_key = payload.get("api_key")
                    production_manager.provider_store.upsert(
                        config,
                        str(api_key) if api_key else None,
                    )
                    self._json(
                        201,
                        {"ok": True, "provider": config.public_dict()},
                    )
                    return
                if path.startswith("/v1/providers/"):
                    pieces = path.split("/")
                    provider_id = pieces[3]
                    if path.endswith("/test"):
                        config, key = production_manager.provider_store.get(
                            provider_id
                        )
                        adapter = production_manager.providers.get(config.kind)
                        self._json(
                            200,
                            adapter.test_connection(config, key)
                            | {"provider_id": provider_id},
                        )
                        return
                    if path.endswith("/default"):
                        production_manager.provider_store.set_default(provider_id)
                        self._json(
                            200,
                            {"ok": True, "default_provider": provider_id},
                        )
                        return
                    if path.endswith("/select"):
                        production_manager.provider_store.set_last_selected(
                            provider_id
                        )
                        self._json(
                            200,
                            {"ok": True, "last_selected": provider_id},
                        )
                        return
                if path == "/v1/productions":
                    request = StoryRequest.from_dict(
                        payload.get("request", payload)
                    )
                    result = production_manager.create(
                        request,
                        assignments=payload.get("assignments", {}),
                        asynchronous=True,
                    )
                    self._json(202, result)
                    return
                if path.startswith("/v1/productions/"):
                    pieces = path.split("/")
                    job_id = pieces[3] if len(pieces) > 3 else ""
                    if path.endswith("/retry"):
                        self._json(
                            202,
                            production_manager.retry(job_id),
                        )
                        return
                    if path.endswith("/resume"):
                        self._json(
                            202,
                            production_manager.resume(job_id),
                        )
                        return
                    if path.endswith("/cancel"):
                        self._json(
                            200,
                            production_manager.cancel(job_id),
                        )
                        return
                if (
                    path.startswith("/v1/productions/")
                    and "/scenes/" in path
                    and path.endswith("/regenerate")
                ):
                    pieces = path.split("/")
                    job_id = pieces[3]
                    scene_id = pieces[5]
                    instruction = str(
                        payload.get(
                            "instruction",
                            "Improve this scene while preserving continuity.",
                        )
                    )
                    self._json(
                        202,
                        {
                            "job_id": job_id,
                            "status": "queued",
                            "scene_id": scene_id,
                        },
                    )
                    threading.Thread(
                        target=production_manager.regenerate_scene_guarded,
                        args=(job_id, scene_id, instruction),
                        daemon=True,
                    ).start()
                    return
                self._json(404, {"ok": False, "error": "unknown endpoint"})
            except (ValueError, KeyError, json.JSONDecodeError) as exc:
                self._json(
                    400,
                    {
                        "ok": False,
                        "error": str(exc),
                        "issues": [
                            EngineIssue("INVALID_REQUEST", str(exc)).as_dict()
                        ],
                    },
                )
            except AnimateMeError as exc:
                self._error(exc)

        def do_DELETE(self) -> None:
            path = self._path()
            if path.startswith("/v1/providers/"):
                provider_id = path.split("/")[3]
                try:
                    production_manager.provider_store.remove(provider_id)
                    self._json(
                        200,
                        {"ok": True, "removed": provider_id},
                    )
                except AnimateMeError as exc:
                    self._error(exc)
                return
            if path.startswith("/v1/productions/"):
                job_id = path.split("/")[3]
                try:
                    production_manager.remove(job_id)
                    self._json(200, {"ok": True, "removed": job_id})
                except AnimateMeError as exc:
                    self._error(exc)
                return
            self._json(404, {"ok": False, "error": "unknown endpoint"})

        def _error(self, exc: AnimateMeError) -> None:
            self._json(
                422,
                {
                    "ok": False,
                    "error": str(exc),
                    "issues": [issue.as_dict() for issue in exc.issues],
                },
            )

        def log_message(self, *_args) -> None:
            return

    server = ThreadingHTTPServer((host, port), Handler)
    server.production_manager = production_manager  # type: ignore[attr-defined]
    return server


def serve(
    host: str = "127.0.0.1",
    port: int = 8765,
    *,
    jobs_root: str | Path = "renders",
) -> None:
    server = create_server(host, port, jobs_root=jobs_root)
    print(f"AnimateMe API listening on http://{host}:{port}")
    server.serve_forever()
