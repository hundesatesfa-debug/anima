import hashlib
import tempfile
import unittest
import wave
from pathlib import Path

from animateme.capabilities import detect_capabilities
from animateme.ir import AnimationDocument
from animateme.render.manager import RenderManager


def _document(*, audio: bool = False) -> AnimationDocument:
    scenes = []
    for index in range(3):
        scene = {
            "id": f"scene_{index + 1}",
            "name": f"Scene {index + 1}",
            "duration": 1,
            "objects": [
                {
                    "id": f"cube_{index + 1}",
                    "kind": "cube",
                    "transform": {
                        "location": [index * 2, 0, 0.5],
                        "rotation": [0, 0, 0],
                        "scale": [1, 1, 1],
                    },
                    "dimensions": [1, 1, 1],
                    "material": "",
                    "asset": "",
                    "parent": "",
                    "visible": True,
                    "keyframes": {
                        "location": [
                            {
                                "frame": 1,
                                "value": [index * 2, 0, 0.5],
                                "interpolation": "LINEAR",
                            },
                            {
                                "frame": 6,
                                "value": [index * 2 + 1, 0, 0.5],
                                "interpolation": "LINEAR",
                            },
                        ]
                    },
                    "metadata": {},
                }
            ],
            "characters": [],
            "cameras": [
                {
                    "id": f"camera_{index + 1}",
                    "transform": {
                        "location": [8, -10, 6],
                        "rotation": [0.8, 0, 0.6],
                        "scale": [1, 1, 1],
                    },
                    "lens": 50,
                    "target": "",
                    "keyframes": {
                        "location": [
                            {
                                "frame": 1,
                                "value": [8, -10, 6],
                                "interpolation": "LINEAR",
                            },
                            {
                                "frame": 6,
                                "value": [9, -10, 6],
                                "interpolation": "LINEAR",
                            },
                        ]
                    },
                    "depth_of_field": {},
                }
            ],
            "lights": [
                {
                    "id": f"light_{index + 1}",
                    "kind": "AREA",
                    "transform": {
                        "location": [0, 0, 8],
                        "rotation": [0, 0, 0],
                        "scale": [1, 1, 1],
                    },
                    "color": [1, 1, 1],
                    "energy": 500,
                    "size": 5,
                }
            ],
            "audio": (
                [
                    {
                        "id": "tone",
                        "path": "tone.wav",
                        "start": 0,
                        "volume": 0.25,
                        "kind": "ambient",
                    }
                ]
                if audio
                else []
            ),
            "background": [0.03, 0.04, 0.08, 1],
            "transition": {},
            "environment": {
                "type": "outdoor",
                "weather": "clear",
                "description": "A simple test environment",
                "lighting": "Area light",
                "elements": [],
            },
            "physics": [],
            "particles": [],
            "effects": [],
            "metadata": {},
        }
        scenes.append(scene)
    return AnimationDocument.from_dict(
        {
            "title": "Real integration",
            "ir_version": "1.0",
            "scenes": scenes,
            "materials": [],
            "assets": [],
            "textures": [],
            "render": {
                "width": 320,
                "height": 180,
                "fps": 6,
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
    )


def _hash_tree(path: Path) -> dict[str, str]:
    return {
        item.name: hashlib.sha256(item.read_bytes()).hexdigest()
        for item in sorted(path.glob("frame_*.png"))
    }


class RealIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        caps = detect_capabilities()
        if not caps["blender"]["available"] or not caps["ffmpeg"]["available"]:
            raise unittest.SkipTest("Blender and FFmpeg are required")

    def test_real_blender_ffmpeg_and_audio(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with wave.open(str(root / "tone.wav"), "wb") as audio:
                audio.setnchannels(1)
                audio.setsampwidth(2)
                audio.setframerate(44100)
                audio.writeframes(b"\x00\x00" * 44100)

            document = _document(audio=True)
            result = RenderManager(jobs_root=root / "jobs").render(
                document,
                source_dir=root,
                output=root / "output.mp4",
                work_dir=root / "work",
            )

            self.assertTrue(Path(result.output or "").is_file())
            self.assertTrue(result.verification["decode_ok"])
            self.assertTrue(result.verification["audio_stream"])
            self.assertEqual(result.verification["width"], 320)
            self.assertEqual(result.verification["height"], 180)
            self.assertEqual(result.verification["fps"], 6)

    def test_real_scene_regeneration_preserves_unchanged_scenes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            work = root / "work"
            manager = RenderManager(jobs_root=root / "jobs")
            document = _document()
            manager.render(
                document,
                source_dir=root,
                output=root / "initial.mp4",
                work_dir=work,
            )
            first_before = _hash_tree(work / "shot_001")
            second_before = _hash_tree(work / "shot_002")
            third_before = _hash_tree(work / "shot_003")

            replacement = _document()
            replacement.scenes[1].objects[0].transform.location = (
                99,
                0,
                0.5,
            )
            replacement.scenes[1].objects[0].keyframes["location"][0].value = (
                99,
                0,
                0.5,
            )
            replacement.scenes[1].objects[0].keyframes["location"][1].value = (
                100,
                0,
                0.5,
            )
            manager.render(
                replacement,
                source_dir=root,
                output=root / "regenerated.mp4",
                work_dir=work,
                scene_indices=[1],
            )

            self.assertEqual(first_before, _hash_tree(work / "shot_001"))
            self.assertEqual(third_before, _hash_tree(work / "shot_003"))
            self.assertNotEqual(second_before, _hash_tree(work / "shot_002"))

    def test_real_character_rig_actions_and_expressions(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            data = _document().to_dict()
            data["scenes"] = [data["scenes"][0]]
            data["scenes"][0]["objects"] = []
            data["scenes"][0]["characters"] = [
                {
                    "id": "hero",
                    "name": "Hero",
                    "transform": {
                        "location": [0, 0, 0],
                        "rotation": [0, 0, 0],
                        "scale": [1, 1, 1],
                    },
                    "style": "stylized",
                    "color": [0.2, 0.5, 0.9, 1],
                    "asset": "",
                    "actions": [
                        {
                            "type": "walk",
                            "start": 1,
                            "end": 6,
                            "distance": 2,
                            "intensity": 1,
                            "transition": 0,
                            "path": [],
                        }
                    ],
                    "expressions": [
                        {
                            "type": "blink",
                            "start": 1,
                            "end": 6,
                        }
                    ],
                    "dialogue": [
                        {
                            "text": "Hello",
                            "start": 0,
                            "end": 1,
                        }
                    ],
                    "metadata": {
                        "hair_color": [0.1, 0.03, 0.02, 1],
                        "clothing_color": [0.2, 0.1, 0.4, 1],
                    },
                }
            ]
            document = AnimationDocument.from_dict(data)
            result = RenderManager(jobs_root=root / "jobs").render(
                document,
                source_dir=root,
                output=root / "character.mp4",
                work_dir=root / "character_work",
            )
            hashes = _hash_tree(root / "character_work" / "shot_001")
            self.assertTrue(Path(result.output or "").is_file())
            self.assertTrue(result.verification["decode_ok"])
            self.assertNotEqual(
                hashes["frame_0001.png"],
                hashes["frame_0006.png"],
            )

    def test_real_city_weather_and_animated_window_effect(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            data = _document().to_dict()
            data["scenes"] = [data["scenes"][0]]
            scene = data["scenes"][0]
            scene["environment"] = {
                "type": "rainy city",
                "weather": "heavy rain",
                "description": "A wet abandoned city",
                "lighting": "Street lights",
                "elements": [],
            }
            scene["particles"] = [
                {
                    "type": "rain",
                    "count": 60,
                    "start": 1,
                    "end": 6,
                }
            ]
            scene["effects"] = [
                {
                    "type": "window_lights",
                    "start": 1,
                    "end": 6,
                    "description": "Windows illuminate",
                }
            ]
            document = AnimationDocument.from_dict(data)
            result = RenderManager(jobs_root=root / "jobs").render(
                document,
                source_dir=root,
                output=root / "city.mp4",
                work_dir=root / "city_work",
            )
            hashes = _hash_tree(root / "city_work" / "shot_001")
            self.assertTrue(result.verification["decode_ok"])
            self.assertNotEqual(
                hashes["frame_0001.png"],
                hashes["frame_0006.png"],
            )


if __name__ == "__main__":
    unittest.main()
