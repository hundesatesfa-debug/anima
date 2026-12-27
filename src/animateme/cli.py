from __future__ import annotations

import argparse
import getpass
import json
import sys
from pathlib import Path

from .adapters import default_registry
from .ai.production import ProductionManager
from .ai.providers import ModelCapabilities, ProviderConfig, ProviderStore
from .ai.schemas import StoryRequest
from .capabilities import detect_capabilities
from .errors import AnimateMeError
from .render.manager import RenderManager
from .validation import validate_document


def _load(path: str):
    return default_registry().parse_file(path), Path(path).resolve().parent


def _print_error(exc: AnimateMeError) -> int:
    payload = {"ok": False, "error": str(exc), "issues": [issue.as_dict() for issue in exc.issues]}
    print(json.dumps(payload, indent=2))
    return 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="animateme", description="Universal AI-ready animation engine")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("capabilities")
    for name in ("validate", "ir", "generate-blender"):
        command = sub.add_parser(name)
        command.add_argument("input")
        if name == "ir": command.add_argument("--pretty", action="store_true")
        if name == "generate-blender": command.add_argument("--output", required=True)
    render = sub.add_parser("render")
    render.add_argument("input"); render.add_argument("--output", required=True); render.add_argument("--jobs-root", default="renders"); render.add_argument("--timeout", type=int, default=3600); render.add_argument("--quality", choices=("preview", "draft", "final"), default=None)
    serve = sub.add_parser("serve")
    serve.add_argument("--host", default="127.0.0.1"); serve.add_argument("--port", type=int, default=8765); serve.add_argument("--jobs-root", default="renders")
    providers = sub.add_parser("providers")
    provider_sub = providers.add_subparsers(dest="provider_command", required=True)
    provider_sub.add_parser("list")
    provider_add = provider_sub.add_parser("add")
    provider_add.add_argument("id"); provider_add.add_argument("--name", default=None); provider_add.add_argument("--kind", choices=("openai_compatible", "anthropic", "gemini"), default="openai_compatible"); provider_add.add_argument("--base-url", required=True); provider_add.add_argument("--model", required=True); provider_add.add_argument("--api-key", default=None); provider_add.add_argument("--structured-output", action="store_true")
    provider_remove = provider_sub.add_parser("remove"); provider_remove.add_argument("id")
    provider_test = provider_sub.add_parser("test"); provider_test.add_argument("id")
    produce = sub.add_parser("produce")
    produce.add_argument("--prompt", required=True); produce.add_argument("--style", default="stylized 3D"); produce.add_argument("--duration", type=float, default=16); produce.add_argument("--aspect-ratio", default="16:9"); produce.add_argument("--jobs-root", default="renders"); produce.add_argument("--output", default=None); produce.add_argument("--provider", default=None)
    args = parser.parse_args(argv)
    try:
        if args.command == "capabilities":
            print(json.dumps(detect_capabilities(), indent=2)); return 0
        if args.command == "serve":
            from .api import serve
            serve(args.host, args.port, jobs_root=args.jobs_root); return 0
        if args.command == "providers":
            store = ProviderStore()
            if args.provider_command == "list": print(json.dumps({"providers": store.list()}, indent=2)); return 0
            if args.provider_command == "remove": store.remove(args.id); print(json.dumps({"ok": True, "removed": args.id})); return 0
            if args.provider_command == "add":
                api_key = args.api_key or getpass.getpass("API key (input hidden, leave blank for local endpoints): ")
                config = ProviderConfig(args.id, args.name or args.id, args.kind, args.base_url, args.model, capabilities=ModelCapabilities(structured_output=True if args.structured_output else None))
                store.upsert(config, api_key); print(json.dumps({"ok": True, "provider": config.public_dict()}, indent=2)); return 0
            if args.provider_command == "test":
                manager = ProductionManager(provider_store=store); config, key = store.get(args.id); print(json.dumps(manager.providers.get(config.kind).test_connection(config, key), indent=2)); return 0
        if args.command == "produce":
            assignments = {task: args.provider for task in ("story", "storyboard", "animation_code")} if args.provider else {}
            request = StoryRequest.from_dict({"prompt": args.prompt, "style": args.style, "duration": args.duration, "aspect_ratio": args.aspect_ratio})
            result = ProductionManager(jobs_root=args.jobs_root).create(request, assignments=assignments, asynchronous=False)
            if args.output and result.get("output") and Path(result["output"]).resolve() != Path(args.output).resolve(): Path(result["output"]).replace(Path(args.output).resolve()); result["output"] = str(Path(args.output).resolve())
            print(json.dumps(result, indent=2)); return 0 if result.get("status") == "complete" else 2
        document, source_dir = _load(args.input)
        if args.command == "validate":
            issues = validate_document(document, source_dir=source_dir)
            print(json.dumps({"ok": not any(x.severity == "error" for x in issues), "issues": [x.as_dict() for x in issues]}, indent=2))
            return 0 if not any(x.severity == "error" for x in issues) else 2
        if args.command == "ir":
            print(json.dumps(document.to_dict(), indent=2 if args.pretty else None)); return 0
        if args.command == "generate-blender":
            from .render.blender_backend import BlenderBackend
            output = Path(args.output).resolve(); BlenderBackend().generate_script(document, output.parent); generated = output.parent / "blender_scene.py"; generated.replace(output); print(str(output)); return 0
        if args.command == "render":
            if args.quality:
                args_quality_samples = {"preview": 32, "draft": 64, "final": 128}
                document.render.quality = args.quality
                document.render.samples = args_quality_samples[args.quality]
            result = RenderManager(jobs_root=args.jobs_root, timeout_seconds=args.timeout).render(document, source_dir=source_dir, output=args.output, on_progress=print)
            print(json.dumps(result.as_dict(), indent=2)); return 0
    except AnimateMeError as exc:
        return _print_error(exc)
    except OSError as exc:
        print(json.dumps({"ok": False, "error": str(exc)})); return 2
    return 1
