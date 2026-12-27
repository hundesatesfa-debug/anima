from animateme.dsl import animation

animation({
    "ir_version": "1.0",
    "title": "Safe Python DSL Character",
    "render": {"width": 960, "height": 540, "fps": 24, "quality": "preview"},
    "materials": [{"name": "floor", "base_color": [0.12, 0.18, 0.2, 1]}],
    "scenes": [{
        "id": "gesture", "name": "Gesture", "duration": 6,
        "objects": [{"id": "floor", "kind": "plane", "dimensions": [12, 12, 1], "material": "floor"}],
        "characters": [{"id": "aria", "name": "Aria", "color": [0.72, 0.18, 0.42, 1], "actions": [{"type": "wave", "start": 1, "end": 80}], "expressions": [{"type": "smile", "start": 1, "end": 120}]}],
        "cameras": [{"id": "camera", "transform": {"location": [7, -10, 5], "rotation": [0.95, 0, 0.6]}, "target": "aria"}],
        "lights": [{"id": "key", "kind": "AREA", "transform": {"location": [3, -4, 7]}, "energy": 1100, "size": 5}]
    }]
})
