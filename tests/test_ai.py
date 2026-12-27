import json
import os
import tempfile
import unittest
import urllib.request
import urllib.error
from pathlib import Path
from unittest.mock import patch

from animateme.ai.production import ProductionManager, _normalize_ai_document, _parse_json, _project_title
from animateme.ai import production as production_module
from animateme.ai.assets import ProceduralAssetGenerator
from animateme.ai.providers import GeminiAdapter, ModelCapabilities, ProviderConfig, ProviderStore
from animateme.errors import ProviderError
from animateme.ai.schemas import StoryRequest


class AiLayerTests(unittest.TestCase):
    def test_story_request_resolution_and_validation(self):
        request = StoryRequest.from_dict({"prompt": "A fox finds a lantern", "aspect_ratio": "9:16", "duration": 20})
        self.assertEqual((request.width, request.height), (720, 1280))
        with self.assertRaises(ValueError): StoryRequest.from_dict({"prompt": "", "duration": 20})

    def test_provider_store_does_not_return_credentials(self):
        with tempfile.TemporaryDirectory() as directory:
            store = ProviderStore(Path(directory) / "providers.json")
            config = ProviderConfig("local", "Local model", base_url="http://127.0.0.1:11434/v1", model="llama", capabilities=ModelCapabilities(structured_output=True))
            store.upsert(config, "secret-test-key")
            public = store.list()[0]
            self.assertNotIn("api_key", public)
            self.assertEqual(store.get("local")[1], "secret-test-key")

    def test_procedural_assets_accept_string_requirements_and_generate_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            result = ProceduralAssetGenerator().generate(
                ["characters", "environments", "effects"],
                workspace=directory,
                context={
                    "characters": [
                        {"name": "Leo", "description": "A young boy"}
                    ],
                    "environments": [
                        {
                            "name": "Abandoned City",
                            "description": "A rainy city",
                        }
                    ],
                },
            )

            self.assertEqual(result.status, "procedural")
            self.assertIn(
                "Leo",
                [asset["name"] for asset in result.assets if "name" in asset],
            )
            manifest = Path(directory) / "assets" / "procedural_manifest.json"
            self.assertTrue(manifest.is_file())
            self.assertIn("Abandoned City", manifest.read_text())

    def test_gemini_provider_save_retrieval_and_selection(self):
        with tempfile.TemporaryDirectory() as directory:
            store = ProviderStore(Path(directory) / "providers.json")
            config = ProviderConfig.from_dict({
                "id": "gemini",
                "display_name": "Gemini",
                "kind": "gemini",
                "base_url": "https://generativelanguage.googleapis.com",
                "model": "gemini-test-model",
                "capabilities": {"structured_output": True},
            })
            store.upsert(config, "test-api-key")

            saved_config, saved_key = store.get("gemini")
            self.assertEqual(saved_config, config)
            self.assertEqual(saved_key, "test-api-key")

            manager = ProductionManager(jobs_root=directory, provider_store=store)
            adapter, selected_config, selected_key = manager._provider(
                "story", {"story": "gemini"}
            )
            self.assertIsInstance(adapter, GeminiAdapter)
            self.assertEqual(selected_config, config)
            self.assertEqual(selected_key, "test-api-key")

    def test_gemini_complete_constructs_absolute_request_url(self):
        config = ProviderConfig(
            "gemini",
            "Gemini",
            kind="gemini",
            base_url="https://generativelanguage.googleapis.com",
            model="gemini-test-model",
        )
        self.assertEqual(
            GeminiAdapter.build_request_url(config, "test-api-key").split("?")[0],
            "https://generativelanguage.googleapis.com/v1beta/models/"
            "gemini-test-model:generateContent",
        )
        response = {
            "candidates": [
                {"content": {"parts": [{"text": "ok"}]}}
            ]
        }

        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return None

            def read(self):
                return json.dumps(response).encode("utf-8")

        with patch.object(urllib.request, "urlopen", return_value=Response()) as urlopen:
            result = GeminiAdapter().complete(
                config, "test-api-key", [{"role": "user", "content": "hello"}]
            )

        request = urlopen.call_args.args[0]
        self.assertEqual(
            request.full_url,
            "https://generativelanguage.googleapis.com/v1beta/models/"
            "gemini-test-model:generateContent?key=test-api-key",
        )
        self.assertEqual(result.text, "ok")

    def test_gemini_connection_test_and_production_use_same_endpoint(self):
        config = ProviderConfig(
            "gemini",
            "Gemini",
            kind="gemini",
            base_url="https://generativelanguage.googleapis.com/v1beta",
            model="gemini-test-model",
        )

        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return None

            def read(self):
                return json.dumps({
                    "candidates": [
                        {"content": {"parts": [{"text": "ok"}]}}
                    ]
                }).encode("utf-8")

        with patch.object(
            urllib.request,
            "urlopen",
            side_effect=[Response(), Response()],
        ) as urlopen:
            GeminiAdapter().test_connection(config, "test-api-key")
            GeminiAdapter().complete(
                config,
                "test-api-key",
                [
                    {"role": "system", "content": "Return JSON."},
                    {"role": "user", "content": "Create a story."},
                ],
                json_mode=True,
            )

        connection_url = urlopen.call_args_list[0].args[0].full_url
        production_url = urlopen.call_args_list[1].args[0].full_url
        self.assertEqual(connection_url, production_url)
        self.assertEqual(
            connection_url,
            "https://generativelanguage.googleapis.com/v1beta/models/"
            "gemini-test-model:generateContent?key=test-api-key",
        )

    def test_gemini_url_does_not_duplicate_v1beta_base_path(self):
        config = ProviderConfig(
            "gemini",
            "Gemini",
            kind="gemini",
            base_url="https://generativelanguage.googleapis.com/v1beta/",
            model="gemini-test-model",
        )

    def test_http_error_captures_redacted_url_and_response_body(self):
        error = urllib.error.HTTPError(
            "https://generativelanguage.googleapis.com/v1beta/models/test:generateContent?key=secret",
            404,
            "Not Found",
            {},
            None,
        )
        error.read = lambda: b'{"error":{"message":"endpoint not found"}}'

        with patch.object(
            urllib.request,
            "urlopen",
            side_effect=error,
        ):
            with self.assertRaises(ProviderError) as raised:
                GeminiAdapter()._request(
                    "https://generativelanguage.googleapis.com/v1beta/models/"
                    "test:generateContent?key=secret",
                    "",
                    {},
                    {},
                    retries=0,
                )

        details = raised.exception.issues[0].details
        self.assertIn("key=%5BREDACTED%5D", details["url"])
        self.assertNotIn("secret", details["url"])
        self.assertEqual(
            details["response_body"],
            '{"error":{"message":"endpoint not found"}}',
        )

    def test_gemini_missing_configuration_reports_clear_issues(self):
        config = ProviderConfig(
            "gemini",
            "Gemini",
            kind="gemini",
            base_url="",
            model="",
        )

        with self.assertRaises(ProviderError) as raised:
            GeminiAdapter.build_request_url(config, "")

        codes = {issue.code for issue in raised.exception.issues}
        self.assertEqual(
            codes,
            {
                "MISSING_PROVIDER_BASE_URL",
                "MISSING_PROVIDER_MODEL",
                "MISSING_PROVIDER_API_KEY",
            },
        )

    def test_project_title_uses_real_title_and_removes_markdown(self):
        self.assertEqual(
            _project_title({
                "story_plan": {"title": "## **The Last Light**"},
                "request": {"prompt": "A different prompt"},
            }),
            "The Last Light",
        )
        self.assertEqual(
            _project_title({
                "request": {"prompt": "Create a story titled 'The Last Light'"},
            }),
            "The Last Light",
        )

    def test_failed_production_preserves_details_and_failed_stage(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = ProductionManager(
                jobs_root=directory,
                provider_store=ProviderStore(
                    Path(directory) / "providers.json"
                ),
            )
            state = {
                "job_id": "failed-job",
                "status": "running",
                "stage": "story",
                "progress": 5,
                "request": {"prompt": "The Last Light"},
                "assignments": {},
                "stages": {"story": "running"},
                "scene_status": {},
                "issues": [],
                "output": None,
            }
            manager._save(state)
            with patch.object(
                manager,
                "_run",
                side_effect=RuntimeError("actual backend failure"),
            ):
                manager._run_guarded("failed-job")

            failed = manager.get("failed-job")
            self.assertEqual(failed["status"], "failed")
            self.assertEqual(failed["failed_stage"], "story")
            self.assertEqual(failed["error"], "actual backend failure")
            self.assertEqual(failed["request"]["prompt"], "The Last Light")

    def test_production_state_save_retries_windows_replace_lock(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = ProductionManager(
                jobs_root=directory,
                provider_store=ProviderStore(
                    Path(directory) / "providers.json"
                ),
            )
            real_replace = os.replace
            attempts = 0

            def replace_with_one_lock(source, destination):
                nonlocal attempts
                attempts += 1
                if attempts == 1:
                    raise PermissionError("transient Windows file lock")
                return real_replace(source, destination)

            with patch.object(
                production_module.os,
                "replace",
                side_effect=replace_with_one_lock,
            ), patch.object(production_module.time, "sleep"):
                manager._save(
                    {
                        "job_id": "retry-save",
                        "status": "running",
                        "stage": "story",
                    }
                )

            self.assertEqual(attempts, 2)
            self.assertEqual(
                manager.get("retry-save")["stage"],
                "story",
            )

    def test_provider_registry_capabilities_are_explicit(self):
        config = ProviderConfig.from_dict({"id": "x", "base_url": "https://example.test/v1", "model": "m", "capabilities": {"image_generation": True}})
        self.assertTrue(config.capabilities.image_generation)

    def test_json_parser_accepts_markdown_fence_but_requires_object(self):
        self.assertEqual(_parse_json("```json\n{\"title\": \"ok\"}\n```"), {"title": "ok"})
        with self.assertRaises(json.JSONDecodeError): _parse_json("not json")

    def test_ai_document_normalizes_known_effect_aliases(self):
        document = {
            "title": "Aliases",
            "ir_version": "1.0",
            "scenes": [{
                "id": "scene",
                "name": "Scene",
                "duration": 1,
                "characters": [{
                    "id": "hero",
                    "name": "Hero",
                    "actions": [{"type": "walk", "start": 0, "end": 24}],
                    "expressions": [{"type": "blink", "start": 0, "end": 12}],
                }],
                "cameras": [],
                "lights": [],
                "objects": [],
                "audio": [],
                "background": [0, 0, 0, 1],
                "environment": {},
                "effects": [
                    {"type": "none", "start": 1, "end": 2, "description": "No effect"},
                    {"type": "motion_blur", "start": 1, "end": 2, "description": "Motion blur"},
                    {"type": "dust_kickup", "start": 0, "end": 24, "description": "Dust"},
                ],
            }],
            "materials": [],
            "assets": [],
            "textures": [],
            "render": {
                "width": 320,
                "height": 180,
                "fps": 24,
                "engine": "BLENDER_EEVEE_NEXT",
                "samples": 16,
                "output_format": "FFMPEG",
                "codec": "H264",
                "quality": "preview",
                "motion_blur": False,
                "transparent": False,
            },
            "metadata": {},
        }
        from animateme.ir import AnimationDocument

        parsed = AnimationDocument.from_dict(document)
        _normalize_ai_document(parsed)
        self.assertTrue(parsed.render.motion_blur)
        self.assertEqual(parsed.scenes[0].effects[0]["type"], "dust")
        self.assertEqual(parsed.scenes[0].effects[0]["start"], 1)
        self.assertEqual(parsed.scenes[0].characters[0].actions[0]["start"], 1)
        self.assertEqual(parsed.scenes[0].characters[0].expressions[0]["start"], 1)


if __name__ == "__main__": unittest.main()
