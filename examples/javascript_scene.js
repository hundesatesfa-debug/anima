module.exports = {
  "ir_version": "1.0",
  "title": "JavaScript Data Adapter",
  "render": {"width": 640, "height": 360, "fps": 24, "quality": "preview"},
  "scenes": [{
    "id": "js_shot", "name": "JS Shot", "duration": 3,
    "objects": [{"id": "orb", "kind": "sphere", "transform": {"location": [0, 0, 1]}, "keyframes": {"location": [{"frame": 1, "value": [0, 0, 1]}, {"frame": 72, "value": [0, 0, 3]}]}}],
    "cameras": [{"id": "camera", "transform": {"location": [6, -8, 4], "rotation": [0.9, 0, 0.6]}, "target": "orb"}],
    "lights": [{"id": "key", "kind": "AREA", "transform": {"location": [3, -4, 6]}, "energy": 900}]
  }]
};
