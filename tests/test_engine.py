import unittest
from pathlib import Path

from animateme.adapters import default_registry
from animateme.errors import InputAdapterError
from animateme.ir import AnimationDocument
from animateme.validation import validate_document


ROOT = Path(__file__).parent.parent


class EngineTests(unittest.TestCase):
    def test_json_round_trip_and_multi_scene_duration(self):
        document = default_registry().parse_file(ROOT / "examples" / "multi_scene.json")
        self.assertEqual(len(document.scenes), 2)
        self.assertEqual(sum(scene.duration for scene in document.scenes), 16)
        self.assertFalse(validate_document(document))
        self.assertEqual(AnimationDocument.from_dict(document.to_dict()).title, document.title)

    def test_safe_python_adapter_accepts_dsl(self):
        document = default_registry().parse_file(ROOT / "examples" / "character_scene.py")
        self.assertEqual(document.scenes[0].characters[0].name, "Aria")

    def test_javascript_adapter_is_data_only(self):
        document = default_registry().parse_file(ROOT / "examples" / "javascript_scene.js")
        self.assertEqual(document.title, "JavaScript Data Adapter")

    def test_python_adapter_rejects_execution(self):
        with self.assertRaises(InputAdapterError):
            default_registry()._by_extension[".py"].parse("import os\nos.system('bad')")

    def test_invalid_ir_has_actionable_issue(self):
        document = AnimationDocument.from_dict({"title": "bad", "scenes": [{"id": "s", "duration": 0}]})
        issues = validate_document(document)
        self.assertTrue(any(issue.code == "INVALID_DURATION" for issue in issues))


if __name__ == "__main__":
    unittest.main()
