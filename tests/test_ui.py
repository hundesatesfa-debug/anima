import unittest
from pathlib import Path


ROOT = Path(__file__).parent.parent


class UiDesignTests(unittest.TestCase):
    def test_redesign_contains_all_required_workspaces(self):
        html = (ROOT / "src" / "animateme" / "ui" / "index.html").read_text(
            encoding="utf-8"
        )
        for text in (
            "AI Provider Settings",
            "Create Animation",
            "My Projects",
            "Story Director",
            "Storyboard Generation",
            "Blender Rendering",
            "FFmpeg Video Export",
            "Failed ·",
            "retryProduction",
            "projectTitle",
            "cleanTitle",
            "/v1/providers",
            "/v1/productions",
        ):
            self.assertIn(text, html)

    def test_ui_does_not_contain_hardcoded_provider_credentials(self):
        html = (ROOT / "src" / "animateme" / "ui" / "index.html").read_text(
            encoding="utf-8"
        )
        self.assertNotIn("AIza", html)
        self.assertNotIn("sk-", html)


if __name__ == "__main__":
    unittest.main()
