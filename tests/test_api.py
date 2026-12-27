import json
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

from animateme.api import create_server
from animateme.ai.providers import ProviderStore


class ApiIntegrationTests(unittest.TestCase):
    def _server(self, jobs_root: Path, store: ProviderStore):
        server = create_server(
            "127.0.0.1",
            0,
            jobs_root=jobs_root,
            provider_store=store,
        )
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        return server, thread

    def _request(self, server, path: str, method: str = "GET", payload=None):
        url = f"http://127.0.0.1:{server.server_address[1]}{path}"
        body = None
        headers = {}
        if payload is not None:
            body = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(
            url,
            data=body,
            headers=headers,
            method=method,
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            return json.loads(response.read().decode("utf-8"))

    def test_provider_persistence_default_and_last_selection(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            store_path = root / "providers.json"
            server, thread = self._server(root, ProviderStore(store_path))
            try:
                saved = self._request(
                    server,
                    "/v1/providers",
                    "POST",
                    {
                        "id": "test-provider",
                        "display_name": "Test Provider",
                        "kind": "openai_compatible",
                        "base_url": "http://127.0.0.1:9999/v1",
                        "model": "test-model",
                        "api_key": "test-secret",
                    },
                )
                self.assertTrue(saved["ok"])
                self._request(
                    server,
                    "/v1/providers/test-provider/default",
                    "POST",
                )
                self._request(
                    server,
                    "/v1/providers/test-provider/select",
                    "POST",
                )
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)

            restarted = ProviderStore(store_path)
            server, thread = self._server(root, restarted)
            try:
                data = self._request(server, "/v1/providers")
                self.assertEqual(data["default_provider"], "test-provider")
                self.assertEqual(data["last_selected"], "test-provider")
                self.assertEqual(data["providers"][0]["model"], "test-model")
                self.assertEqual(restarted.get("test-provider")[1], "test-secret")
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)

    def test_project_history_and_removal_use_real_production_state(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            job = root / "job-one"
            job.mkdir()
            (job / "production.json").write_text(
                json.dumps(
                    {
                        "job_id": "job-one",
                        "status": "complete",
                        "progress": 100,
                        "created_at": "2026-12-27T10:00:00+00:00",
                        "request": {
                            "prompt": "A real project",
                            "duration": 12,
                        },
                        "story_plan": {"title": "A real project"},
                        "output": str(job / "output.mp4"),
                    }
                ),
                encoding="utf-8",
            )
            server, thread = self._server(root, ProviderStore(root / "providers.json"))
            try:
                data = self._request(server, "/v1/productions")
                self.assertEqual(data["projects"][0]["title"], "A real project")
                self.assertEqual(data["projects"][0]["duration"], 12)
                self._request(server, "/v1/productions/job-one", "DELETE")
                self.assertFalse(job.exists())
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)


if __name__ == "__main__":
    unittest.main()
