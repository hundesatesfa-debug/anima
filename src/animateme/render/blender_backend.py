"""Headless Blender backend.

The generated program is plain Blender Python and is intentionally kept
separate from the adapter process. It is fed only validated JSON data.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Callable

from ..capabilities import detect_capabilities
from ..errors import CapabilityError, EngineIssue, RenderError
from ..ir import AnimationDocument


BLENDER_SCRIPT = r'''
import bpy, json, math, os, random, sys
from mathutils import Vector

DATA = json.loads(r"""__DATA__""")
JOB_DIR = r"""__JOB_DIR__"""
ASSET_ROOT = r"""__ASSET_ROOT__"""

def color_material(name, color, metallic=0.0, roughness=0.5, emission=None):
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    mat.diffuse_color = tuple(color)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf:
        bsdf.inputs["Base Color"].default_value = tuple(color)
        bsdf.inputs["Metallic"].default_value = metallic
        bsdf.inputs["Roughness"].default_value = roughness
        if emission and max(emission[:3]) > 0:
            bsdf.inputs["Emission Color"].default_value = tuple(emission)
            bsdf.inputs["Emission Strength"].default_value = 1.5
    return mat

def apply_mat(obj, materials, name):
    if name and name in materials and getattr(obj, "data", None) is not None:
        obj.data.materials.append(materials[name])

def keyframe_vec(obj, channel, frames):
    path = {"location": "location", "rotation": "rotation_euler", "scale": "scale"}.get(channel)
    if not path: return
    for item in frames:
        setattr(obj, path, item["value"])
        obj.keyframe_insert(data_path=path, frame=int(item["frame"]))
    if obj.animation_data and obj.animation_data.action:
        for fc in getattr(obj.animation_data.action, "fcurves", []):
            for kp in fc.keyframe_points:
                kp.interpolation = frames[0].get("interpolation", "BEZIER")

def add_primitive(spec, materials):
    kind = spec.get("kind", "cube")
    loc = spec["transform"]["location"]
    rot = spec["transform"]["rotation"]
    scale = spec["transform"]["scale"]
    if kind in ("cube", "building", "vehicle"):
        bpy.ops.mesh.primitive_cube_add(location=loc, rotation=rot)
    elif kind == "sphere": bpy.ops.mesh.primitive_uv_sphere_add(segments=32, ring_count=16, location=loc, rotation=rot)
    elif kind == "cylinder" or kind == "tree": bpy.ops.mesh.primitive_cylinder_add(vertices=32, location=loc, rotation=rot)
    elif kind == "plane": bpy.ops.mesh.primitive_plane_add(size=2, location=loc, rotation=rot)
    elif kind == "torus": bpy.ops.mesh.primitive_torus_add(major_radius=1, minor_radius=.25, location=loc, rotation=rot)
    elif kind == "text":
        bpy.ops.object.text_add(location=loc, rotation=rot)
        bpy.context.object.data.body = spec.get("metadata", {}).get("text", spec["id"])
        bpy.context.object.data.align_x = "CENTER"
        bpy.context.object.data.size = spec.get("dimensions", [1,1,1])[0]
    else: bpy.ops.object.empty_add(type="PLAIN_AXES", location=loc)
    obj = bpy.context.object
    obj.name = spec["id"]
    obj.scale = tuple(scale[i] * spec.get("dimensions", [1,1,1])[i] for i in range(3))
    apply_mat(obj, materials, spec.get("material"))
    for channel, frames in spec.get("keyframes", {}).items(): keyframe_vec(obj, channel, frames)
    obj.hide_render = not spec.get("visible", True)
    return obj

def import_asset(asset_id, asset_path, spec):
    path = os.path.abspath(os.path.join(ASSET_ROOT, asset_path)) if not os.path.isabs(asset_path) else asset_path
    suffix = os.path.splitext(path)[1].lower()
    if suffix in (".png", ".jpg", ".jpeg"):
        bpy.ops.mesh.primitive_plane_add(size=2, location=spec["transform"]["location"], rotation=spec["transform"]["rotation"])
        obj = bpy.context.object; obj.name = spec["id"]; obj.scale = tuple(spec["transform"]["scale"][i] * spec.get("dimensions", [1,1,1])[i] for i in range(3))
        image = bpy.data.images.load(path, check_existing=True)
        mat = bpy.data.materials.new(spec["id"] + "_image"); mat.use_nodes = True
        nodes = mat.node_tree.nodes; links = mat.node_tree.links; bsdf = nodes.get("Principled BSDF"); texture = nodes.new("ShaderNodeTexImage"); texture.image = image
        links.new(texture.outputs["Color"], bsdf.inputs["Base Color"])
        obj.data.materials.append(mat)
        return obj
    if suffix == ".svg":
        if hasattr(bpy.ops.import_curve, "svg"): bpy.ops.import_curve.svg(filepath=path)
        else: return add_primitive(spec, {})
        imported = list(bpy.context.selected_objects)
        root = bpy.data.objects.new(spec["id"], None); bpy.context.collection.objects.link(root)
        root.location = spec["transform"]["location"]; root.rotation_euler = spec["transform"]["rotation"]; root.scale = spec["transform"]["scale"]
        for obj in imported: obj.parent = root
        return root
    before = set(bpy.data.objects)
    if suffix in (".glb", ".gltf"): bpy.ops.import_scene.gltf(filepath=path)
    elif suffix == ".fbx": bpy.ops.import_scene.fbx(filepath=path)
    elif suffix == ".obj":
        if hasattr(bpy.ops.wm, "obj_import"): bpy.ops.wm.obj_import(filepath=path)
        else: bpy.ops.import_scene.obj(filepath=path)
    else: return None
    imported = [obj for obj in bpy.data.objects if obj not in before]
    root = bpy.data.objects.new(spec["id"], None); bpy.context.collection.objects.link(root)
    root.location = spec["transform"]["location"]; root.rotation_euler = spec["transform"]["rotation"]; root.scale = spec["transform"]["scale"]
    for obj in imported: obj.parent = root
    return root

def add_character(char, materials):
    root = bpy.data.objects.new(char["id"], None)
    bpy.context.collection.objects.link(root)
    root.location = char["transform"]["location"]
    root.rotation_euler = char["transform"]["rotation"]
    root.scale = char["transform"]["scale"]
    mat = color_material(char["id"] + "_skin", char.get("color", [0.2,.5,.9,1]), .05, .45)
    def part(name, primitive, location, scale):
        if primitive == "sphere": bpy.ops.mesh.primitive_uv_sphere_add(segments=24, ring_count=12, location=location)
        else: bpy.ops.mesh.primitive_cylinder_add(vertices=20, location=location)
        obj = bpy.context.object; obj.name = char["id"] + "_" + name; obj.scale = scale; obj.data.materials.append(mat); obj.parent = root; return obj
    body = part("body", "cylinder", (0,0,1.1), (.48,.32,.9))
    head = part("head", "sphere", (0,0,2.25), (.48,.48,.48))
    eye_mat = color_material(char["id"] + "_eyes", (0.02,0.02,0.02,1), 0, .2)
    for side in (-1,1):
        eye = part("eye" + str(side), "sphere", (side*.17,-.43,2.34), (.07,.04,.07)); eye.data.materials.clear(); eye.data.materials.append(eye_mat)
    mouth = part("mouth", "cylinder", (0,-.45,2.13), (.13,.025,.035)); mouth.rotation_euler[0] = math.pi/2
    left = part("arm_L", "cylinder", (-.62,0,1.22), (.12,.12,.62)); right = part("arm_R", "cylinder", (.62,0,1.22), (.12,.12,.62))
    left.rotation_euler[1] = -.35; right.rotation_euler[1] = .35
    for action in char.get("actions", []):
        start = int(action.get("start", 1)); end = int(action.get("end", start + 24)); kind = action.get("type", "idle")
        if kind in ("wave", "gesture"):
            right.rotation_euler = (0, .35, -.9); right.keyframe_insert("rotation_euler", frame=start)
            right.rotation_euler = (0, .35, .9); right.keyframe_insert("rotation_euler", frame=(start+end)//2)
            right.rotation_euler = (0, .35, -.9); right.keyframe_insert("rotation_euler", frame=end)
        elif kind in ("walk", "run"):
            for obj, sign in ((left,1),(right,-1)):
                obj.rotation_euler = (0, .35, .5*sign); obj.keyframe_insert("rotation_euler", frame=start)
                obj.rotation_euler = (0, .35, -.5*sign); obj.keyframe_insert("rotation_euler", frame=end)
            root.location = (root.location.x, root.location.y, root.location.z); root.keyframe_insert("location", frame=start)
            root.location = (root.location.x + float(action.get("distance", 2)), root.location.y, root.location.z); root.keyframe_insert("location", frame=end)
        elif kind == "jump":
            root.location.z = 0; root.keyframe_insert("location", frame=start)
            root.location.z = float(action.get("height", 1.2)); root.keyframe_insert("location", frame=(start+end)//2)
            root.location.z = 0; root.keyframe_insert("location", frame=end)
        elif kind in ("kneel","crouch"):
            root.location.z = 0; root.keyframe_insert("location", frame=start)
            root.location.z = -.45; root.keyframe_insert("location", frame=end)
            body.scale = (.48,.32,.55); body.keyframe_insert("scale", frame=start)
            body.scale = (.48,.32,.55); body.keyframe_insert("scale", frame=end)
        elif kind in ("idle","breathe","shiver"):
            root.location.z = 0; root.keyframe_insert("location", frame=start)
            root.location.z = .08; root.keyframe_insert("location", frame=(start+end)//2)
            root.location.z = 0; root.keyframe_insert("location", frame=end)
        elif kind in ("reach","hold","strike_match"):
            right.rotation_euler = (0,.35,-.9); right.keyframe_insert("rotation_euler", frame=start)
            right.rotation_euler = (0,.35,.9); right.keyframe_insert("rotation_euler", frame=(start+end)//2)
            right.rotation_euler = (0,.35,-.9); right.keyframe_insert("rotation_euler", frame=end)
    for expression in char.get("expressions", []):
        start = int(expression.get("start",1)); end = int(expression.get("end",start+12)); value = expression.get("type", "smile")
        mouth.scale = (.18,.025,.07 if value in ("smile","happy") else .025); mouth.keyframe_insert("scale", frame=start); mouth.scale = (.18,.025,.025); mouth.keyframe_insert("scale", frame=end)
    return root

def add_camera(camera, objects):
    bpy.ops.object.camera_add(location=camera["transform"]["location"], rotation=camera["transform"]["rotation"])
    obj = bpy.context.object; obj.name = camera["id"]; obj.data.lens = camera.get("lens", 50); bpy.context.scene.camera = obj
    for channel, frames in camera.get("keyframes", {}).items(): keyframe_vec(obj, channel, frames)
    target_name = camera.get("target")
    if target_name and target_name in objects:
        constraint = obj.constraints.new(type="TRACK_TO"); constraint.target = objects[target_name]; constraint.track_axis="TRACK_NEGATIVE_Z"; constraint.up_axis="UP_Y"
    dof = camera.get("depth_of_field", {})
    if dof.get("enabled"): obj.data.dof.use_dof = True; obj.data.dof.focus_distance = float(dof.get("distance", 10)); obj.data.dof.aperture_fstop = float(dof.get("fstop", 2.8))
    return obj

def setup_world(scene, settings):
    world = bpy.data.worlds.new(scene["id"] + "_World") if not bpy.data.worlds else bpy.data.worlds[0]
    bpy.context.scene.world = world; world.use_nodes = True
    world.node_tree.nodes["Background"].inputs["Color"].default_value = tuple(scene.get("background", [.03,.04,.08,1])); world.node_tree.nodes["Background"].inputs["Strength"].default_value = .25
    try: bpy.context.scene.render.engine = settings.get("engine", "BLENDER_EEVEE_NEXT")
    except (TypeError, ValueError): bpy.context.scene.render.engine = "BLENDER_EEVEE"
    bpy.context.scene.render.resolution_x = int(settings["width"]); bpy.context.scene.render.resolution_y = int(settings["height"]); bpy.context.scene.render.resolution_percentage = 100
    bpy.context.scene.render.image_settings.file_format = "PNG"; bpy.context.scene.render.fps = int(settings["fps"])
    bpy.context.scene.render.film_transparent = bool(settings.get("transparent", False))
    bpy.context.scene.render.use_file_extension = True

def add_ground(scene, materials):
    env = scene.get("environment", {})
    ground = env.get("ground", {})
    if not ground and not env:
        return
    size = float(ground.get("size", 40)) if isinstance(ground, dict) else 40.0
    bpy.ops.mesh.primitive_plane_add(size=size, location=(0,0,-.02))
    obj = bpy.context.object
    obj.name = scene["id"] + "_ground"
    mat = color_material(scene["id"] + "_ground", (0.055,.065,.09,1), .15, .7)
    obj.data.materials.append(mat)

def add_environment_objects(scene, materials):
    env = scene.get("environment", {})
    elements = env.get("elements", []) if isinstance(env, dict) else []
    for index, element in enumerate(elements):
        if not isinstance(element, dict):
            continue
        spec = dict(element)
        spec.setdefault("id", scene["id"] + "_environment_" + str(index + 1))
        spec.setdefault("kind", "cube")
        spec.setdefault("transform", {"location":[0,0,0],"rotation":[0,0,0],"scale":[1,1,1]})
        spec.setdefault("dimensions",[1,1,1])
        spec.setdefault("metadata",{})
        spec.setdefault("keyframes",{})
        add_primitive(spec, materials)

def add_rain(scene, total_frames, count=12):
    count = max(1, min(int(count), 12))
    seed = sum(ord(char) for char in scene["id"])
    random.seed(seed)
    mat = color_material(scene["id"]+"_rain",(.18,.38,.62,1),0,.22,emission=(.08,.18,.32,1))
    for index in range(count):
        x = random.uniform(-12,12)
        y = random.uniform(-12,12)
        z = random.uniform(2,12)
        bpy.ops.mesh.primitive_cylinder_add(vertices=8,radius=.018,depth=.42,location=(x,y,z))
        drop=bpy.context.object
        drop.name=scene["id"]+"_rain_"+str(index)
        drop.data.materials.append(mat)
        drop.keyframe_insert("location",frame=1)
        drop.location.z=-1
        drop.keyframe_insert("location",frame=max(2,total_frames))

def add_match_flame(scene, effect, total_frames):
    start = max(1,int(effect.get("start",1)))
    end = min(max(start+1,int(effect.get("end",start+24))),total_frames)
    location = effect.get("location",[0,0,1.6])
    bpy.ops.mesh.primitive_uv_sphere_add(segments=16,ring_count=8,radius=.16,location=location)
    flame=bpy.context.object
    flame.name=scene["id"]+"_match_flame"
    mat=color_material(flame.name,(1,.24,.03,1),0,.2,emission=(1,.18,.02,1))
    flame.data.materials.append(mat)
    flame.scale=(.01,.01,.01); flame.keyframe_insert("scale",frame=start)
    flame.scale=(1,1,1); flame.keyframe_insert("scale",frame=(start+end)//2)
    flame.scale=(.01,.01,.01); flame.keyframe_insert("scale",frame=end)
    bpy.ops.object.light_add(type="POINT",location=location)
    light=bpy.context.object
    light.name=scene["id"]+"_match_light"
    light.data.energy=0; light.data.keyframe_insert("energy",frame=start)
    light.data.energy=900; light.data.keyframe_insert("energy",frame=(start+end)//2)
    light.data.energy=0; light.data.keyframe_insert("energy",frame=end)
    light.data.color=(1,.45,.12)

def add_window_lights(scene, effect, total_frames):
    start=max(1,int(effect.get("start",1)))
    end=min(max(start+1,int(effect.get("end",start+24))),total_frames)
    random.seed(sum(ord(char) for char in scene["id"]))
    mat=color_material(scene["id"]+"_window_light",(1,.45,.08,1),.2,.35,emission=(1,.35,.04,1))
    for index in range(24):
        x=random.uniform(-10,10)
        y=random.uniform(-10,10)
        z=random.uniform(1,8)
        bpy.ops.mesh.primitive_cube_add(size=.18,location=(x,y,z))
        window=bpy.context.object
        window.name=scene["id"]+"_window_"+str(index)
        window.data.materials.append(mat)
        window.scale=(.01,.01,.01)
        window.keyframe_insert("scale",frame=start)
        window.scale=(.5,.12,.4); window.keyframe_insert("scale",frame=end)

def setup_environment(scene, settings, total_frames):
    env=scene.get("environment",{})
    materials={m["name"]: color_material(m["name"],m["base_color"],m.get("metallic",0),m.get("roughness",.5),m.get("emission")) for m in DATA.get("materials",[])}
    add_ground(scene,materials)
    add_environment_objects(scene,materials)
    weather=str(env.get("weather","")).lower()
    rain_added=False
    for particle in scene.get("particles",[]):
        if "rain" in str(particle.get("type","")).lower():
            add_rain(scene,total_frames,particle.get("count",60))
            rain_added=True
    if "rain" in weather and not rain_added:
        add_rain(scene,total_frames,env.get("rain_count",60))
    for effect in scene.get("effects",[]):
        kind=str(effect.get("type","")).lower()
        if "match" in kind or "flame" in kind:
            add_match_flame(scene,effect,total_frames)
        elif "window" in kind or "light" in kind:
            add_window_lights(scene,effect,total_frames)

def make_scene(scene, settings, shot_number):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    setup_world(scene, settings)
    materials = {m["name"]: color_material(m["name"], m["base_color"], m.get("metallic",0), m.get("roughness",.5), m.get("emission")) for m in DATA.get("materials", [])}
    objects = {}
    assets = {item["id"]: item for item in DATA.get("assets", [])}
    for spec in scene.get("objects", []):
        objects[spec["id"]] = import_asset(spec["asset"], assets[spec["asset"]]["path"], spec) if spec.get("asset") in assets else add_primitive(spec, materials)
    for char in scene.get("characters", []): objects[char["id"]] = add_character(char, materials)
    for light in scene.get("lights", []):
        kind = str(light.get("kind", "AREA")).upper()
        kind = {"DIRECTIONAL":"SUN","POINT_LIGHT":"POINT","SPOT_LIGHT":"SPOT","AREA_LIGHT":"AREA"}.get(kind, kind)
        if kind not in ("POINT","SUN","SPOT","AREA"): kind = "AREA"
        bpy.ops.object.light_add(type=kind, location=light["transform"]["location"], rotation=light["transform"]["rotation"])
        obj=bpy.context.object; obj.name=light["id"]; obj.data.energy=light.get("energy",1000); obj.data.color=light.get("color",[1,1,1])
        if hasattr(obj.data, "shape"): obj.data.shape="DISK"
        if hasattr(obj.data, "size"): obj.data.size=light.get("size",5)
    cameras = scene.get("cameras", [])
    if cameras: add_camera(cameras[0], objects)
    else:
        add_camera({"id":"AutoCamera","transform":{"location":[8,-12,7],"rotation":[.95,0,.58]},"lens":45}, objects)
    total_frames = max(1, int(round(float(scene["duration"]) * settings["fps"])))
    setup_environment(scene, settings, total_frames)
    bpy.context.scene.frame_start = 1; bpy.context.scene.frame_end = total_frames
    output_dir = os.path.join(JOB_DIR, "shot_%03d" % shot_number); os.makedirs(output_dir, exist_ok=True)
    bpy.context.scene.render.filepath = os.path.join(output_dir, "frame_")
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(JOB_DIR, "shot_%03d.blend" % shot_number))
    print("ANIMATEME_PROGRESS shot=%d frames=%d" % (shot_number, total_frames), flush=True)
    bpy.ops.render.render(animation=True)

for i, scene in enumerate(DATA["scenes"]): make_scene(scene, DATA["render"], DATA.get("shot_numbers", [i + 1] * len(DATA["scenes"]))[i])
print("ANIMATEME_COMPLETE", flush=True)
'''


class BlenderBackend:
    def __init__(self, *, timeout_seconds: int = 3600, on_progress: Callable[[str], None] | None = None):
        self.timeout_seconds = timeout_seconds
        self.on_progress = on_progress

    def generate_script(self, document: AnimationDocument, job_dir: str | Path, *, asset_root: str | Path | None = None, scene_indices: list[int] | None = None) -> Path:
        job_dir = Path(job_dir).resolve()
        job_dir.mkdir(parents=True, exist_ok=True)
        payload_data = document.to_dict()
        selected = list(range(len(document.scenes))) if scene_indices is None else list(scene_indices)
        payload_data["scenes"] = [payload_data["scenes"][index] for index in selected]
        payload_data["shot_numbers"] = [index + 1 for index in selected]
        payload = json.dumps(payload_data, separators=(",", ":"))
        root = str(Path(asset_root or job_dir).resolve())
        script = BLENDER_SCRIPT.replace("__DATA__", payload.replace('\\', '\\\\').replace('"""', '\\"\\"\\"')).replace("__JOB_DIR__", str(job_dir).replace('\\', '\\\\').replace('"""', '\\"\\"\\"')).replace("__ASSET_ROOT__", root.replace('\\', '\\\\').replace('"""', '\\"\\"\\"'))
        path = job_dir / "blender_scene.py"
        path.write_text(script, encoding="utf-8")
        return path

    def render(self, document: AnimationDocument, job_dir: str | Path, *, asset_root: str | Path | None = None, scene_indices: list[int] | None = None) -> list[Path]:
        caps = detect_capabilities()["blender"]
        if not caps["available"] or not caps.get("executable"):
            raise CapabilityError("Blender is required for rendering", issues=[EngineIssue("BLENDER_NOT_AVAILABLE", caps.get("detail", "Blender was not found"), hint="Install Blender and set ANIMATEME_BLENDER if it is not on PATH.")])
        script = self.generate_script(document, job_dir, asset_root=asset_root, scene_indices=scene_indices)
        command = [caps["executable"], "--background", "--factory-startup", "--python", str(script)]
        try:
            process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, cwd=str(Path(job_dir)))
            output, _ = process.communicate(timeout=self.timeout_seconds)
        except subprocess.TimeoutExpired as exc:
            process.kill(); process.communicate()
            raise RenderError("Blender render exceeded the configured timeout", issues=[EngineIssue("BLENDER_TIMEOUT", f"Timeout after {self.timeout_seconds} seconds")]) from exc
        if self.on_progress:
            for line in output.splitlines():
                if "ANIMATEME_" in line: self.on_progress(line.strip())
        if process.returncode != 0:
            tail = "\n".join(output.splitlines()[-30:])
            raise RenderError("Blender failed while rendering", issues=[EngineIssue("BLENDER_RENDER_FAILED", tail or "Blender returned a non-zero exit code")])
        if "ANIMATEME_COMPLETE" not in output:
            tail = "\n".join(output.splitlines()[-30:])
            raise RenderError("Blender did not complete the generated animation", issues=[EngineIssue("BLENDER_INCOMPLETE", tail or "The Blender completion marker was not produced")])
        selected = list(range(len(document.scenes))) if scene_indices is None else list(scene_indices)
        return [Path(job_dir) / f"shot_{index + 1:03d}" for index in selected]
