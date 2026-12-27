"""Headless Blender backend.

The generated program is plain Blender Python and is intentionally kept
separate from the adapter process. It is fed only validated JSON data.
"""

from __future__ import annotations

import json
import os
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable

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
    metadata = char.get("metadata", {})
    skin = color_material(char["id"] + "_skin", char.get("color", [0.2,.5,.9,1]), .05, .45)
    clothing = color_material(char["id"] + "_clothing", metadata.get("clothing_color", [.12,.18,.35,1]), .05, .55)
    hair = color_material(char["id"] + "_hair", metadata.get("hair_color", [.05,.025,.015,1]), .05, .55)
    eye_mat = color_material(char["id"] + "_eyes", (0.02,0.02,0.02,1), 0, .2)
    def part(name, primitive, location, scale, mat=None):
        if primitive == "sphere": bpy.ops.mesh.primitive_uv_sphere_add(segments=24, ring_count=12, location=location)
        elif primitive == "cube": bpy.ops.mesh.primitive_cube_add(size=1, location=location)
        else: bpy.ops.mesh.primitive_cylinder_add(vertices=20, location=location)
        obj = bpy.context.object
        obj.name = char["id"] + "_" + name
        obj.scale = scale
        obj.data.materials.append(mat or skin)
        obj.parent = root
        return obj
    parts = {}
    parts["torso"] = part("torso","cylinder",(0,0,1.18),(.48,.32,.78),clothing)
    parts["neck"] = part("neck","cylinder",(0,0,1.92),(.16,.16,.18),skin)
    parts["head"] = part("head","sphere",(0,0,2.24),(.48,.48,.48),skin)
    parts["hair"] = part("hair","sphere",(0,.04,2.53),(.50,.50,.24),hair)
    parts["nose"] = part("nose","sphere",(0,-.47,2.22),(.07,.09,.10),skin)
    parts["mouth"] = part("mouth","cylinder",(0,-.45,2.09),(.13,.025,.035),skin)
    parts["mouth"].rotation_euler[0] = math.pi/2
    parts["eye_L"] = part("eye_L","sphere",(-.17,-.43,2.34),(.07,.04,.07),eye_mat)
    parts["eye_R"] = part("eye_R","sphere",( .17,-.43,2.34),(.07,.04,.07),eye_mat)
    parts["brow_L"] = part("brow_L","cube",(-.17,-.47,2.48),(.16,.025,.025),hair)
    parts["brow_R"] = part("brow_R","cube",( .17,-.47,2.48),(.16,.025,.025),hair)
    parts["upper_arm_L"] = part("upper_arm_L","cylinder",(-.62,0,1.50),(.12,.12,.42),skin)
    parts["lower_arm_L"] = part("lower_arm_L","cylinder",(-.62,0,.92),(.11,.11,.40),skin)
    parts["hand_L"] = part("hand_L","sphere",(-.62,0,.48),(.15,.15,.15),skin)
    parts["upper_arm_R"] = part("upper_arm_R","cylinder",( .62,0,1.50),(.12,.12,.42),skin)
    parts["lower_arm_R"] = part("lower_arm_R","cylinder",( .62,0,.92),(.11,.11,.40),skin)
    parts["hand_R"] = part("hand_R","sphere",( .62,0,.48),(.15,.15,.15),skin)
    parts["upper_leg_L"] = part("upper_leg_L","cylinder",(-.22,0,.42),(.16,.16,.48),clothing)
    parts["lower_leg_L"] = part("lower_leg_L","cylinder",(-.22,0,-.15),(.14,.14,.43),clothing)
    parts["foot_L"] = part("foot_L","cube",(-.22,-.12,-.63),(.22,.38,.12),clothing)
    parts["upper_leg_R"] = part("upper_leg_R","cylinder",( .22,0,.42),(.16,.16,.48),clothing)
    parts["lower_leg_R"] = part("lower_leg_R","cylinder",( .22,0,-.15),(.14,.14,.43),clothing)
    parts["foot_R"] = part("foot_R","cube",( .22,-.12,-.63),(.22,.38,.12),clothing)
    armature_data = bpy.data.armatures.new(char["id"] + "_rig")
    rig = bpy.data.objects.new(char["id"] + "_rig", armature_data)
    bpy.context.collection.objects.link(rig)
    rig.parent = root
    rig.show_in_front = True
    bpy.context.view_layer.objects.active = rig
    rig.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    bone_specs = [
        ("pelvis",(0,0,.9),(0,0,1.5),None),
        ("torso",(0,0,1.5),(0,0,1.9),"pelvis"),
        ("head",(0,0,1.9),(0,0,2.55),"torso"),
        ("upper_arm_L",(-.40,0,1.70),(-.75,0,1.30),"torso"),
        ("lower_arm_L",(-.75,0,1.30),(-.65,0,.65),"upper_arm_L"),
        ("hand_L",(-.65,0,.65),(-.65,0,.40),"lower_arm_L"),
        ("upper_arm_R",( .40,0,1.70),( .75,0,1.30),"torso"),
        ("lower_arm_R",( .75,0,1.30),( .65,0,.65),"upper_arm_R"),
        ("hand_R",( .65,0,.65),( .65,0,.40),"lower_arm_R"),
        ("upper_leg_L",(-.22,0,.75),(-.22,0,.10),"pelvis"),
        ("lower_leg_L",(-.22,0,.10),(-.22,0,-.50),"upper_leg_L"),
        ("foot_L",(-.22,-.12,-.50),(-.22,-.45,-.50),"lower_leg_L"),
        ("upper_leg_R",( .22,0,.75),( .22,0,.10),"pelvis"),
        ("lower_leg_R",( .22,0,.10),( .22,0,-.50),"upper_leg_R"),
        ("foot_R",( .22,-.12,-.50),( .22,-.45,-.50),"lower_leg_R"),
    ]
    edit_bones = {}
    for name, head, tail, parent in bone_specs:
        bone = armature_data.edit_bones.new(name)
        bone.head = head; bone.tail = tail
        if parent: bone.parent = edit_bones[parent]
        edit_bones[name] = bone
    bpy.ops.object.mode_set(mode="OBJECT")
    rig.select_set(False)

    supported_actions = {
        "idle","breathe","shiver","walk","run","turn","look_around","look_down","look_up",
        "sit","stand","kneel","crouch","reach","pick_up","hold","hug","cry","laugh",
        "wave","gesture","fall","surprise","jump","strike_match"
    }
    supported_expressions = {"blink","smile","happy","sad","surprise","fear","anger","crying","laugh","neutral"}

    def key_obj(obj, channel, value, frame):
        setattr(obj, channel, value)
        obj.keyframe_insert(channel, frame=frame)

    def key_pose(name, value, frame):
        bone = rig.pose.bones.get(name)
        if bone:
            bone.rotation_mode = "XYZ"
            bone.rotation_euler = value
            bone.keyframe_insert("rotation_euler", frame=frame)

    def action_pose(kind, start, end, intensity):
        middle = (start + end) // 2
        if kind in ("walk","run"):
            run = kind == "run"
            swing = (1.0 if run else .55) * intensity
            for frame, sign in ((start,1),(middle,-1),(end,1)):
                key_obj(parts["upper_leg_L"],"rotation_euler",(swing*sign,0,0),frame)
                key_obj(parts["upper_leg_R"],"rotation_euler",(-swing*sign,0,0),frame)
                key_obj(parts["lower_leg_L"],"rotation_euler",(-.35*swing*sign,0,0),frame)
                key_obj(parts["lower_leg_R"],"rotation_euler",( .35*swing*sign,0,0),frame)
                key_obj(parts["foot_L"],"rotation_euler",(-.15*swing*sign,0,0),frame)
                key_obj(parts["foot_R"],"rotation_euler",( .15*swing*sign,0,0),frame)
                key_obj(parts["upper_arm_L"],"rotation_euler",(-swing*.65*sign,0,0),frame)
                key_obj(parts["upper_arm_R"],"rotation_euler",(swing*.65*sign,0,0),frame)
                key_pose("upper_leg_L",(swing*sign,0,0),frame)
                key_pose("upper_leg_R",(-swing*sign,0,0),frame)
                key_pose("lower_leg_L",(-.35*swing*sign,0,0),frame)
                key_pose("lower_leg_R",( .35*swing*sign,0,0),frame)
                key_pose("foot_L",(-.15*swing*sign,0,0),frame)
                key_pose("foot_R",( .15*swing*sign,0,0),frame)
                key_pose("upper_arm_L",(-swing*.65*sign,0,0),frame)
                key_pose("upper_arm_R",(swing*.65*sign,0,0),frame)
                key_obj(parts["torso"],"rotation_euler",(0,0,.06*sign),frame)
            root.location = char["transform"]["location"]
            root.keyframe_insert("location",frame=start)
            root.location = (root.location.x + float(action.get("distance", 2 if kind == "walk" else 4))*intensity, root.location.y, root.location.z)
            root.keyframe_insert("location",frame=end)
        elif kind == "turn":
            key_obj(root,"rotation_euler",char["transform"]["rotation"],start)
            key_obj(root,"rotation_euler",(0,0,float(action.get("angle",math.pi/2))*intensity),end)
        elif kind in ("look_around","look_down","look_up"):
            target = (0,0,.35) if kind=="look_down" else (0,0,-.35) if kind=="look_up" else (0,.35,0)
            key_obj(parts["head"],"rotation_euler",(0,0,0),start)
            key_obj(parts["head"],"rotation_euler",target,end)
            key_pose("head",target,end)
        elif kind in ("sit","stand","kneel","crouch"):
            z = -.55 if kind in ("sit","kneel","crouch") else 0
            key_obj(root,"location",(root.location.x,root.location.y,z),start)
            key_obj(root,"location",(root.location.x,root.location.y,z),end)
            key_obj(parts["upper_leg_L"],"rotation_euler",(1.1 if z else 0,0,0),end)
            key_obj(parts["upper_leg_R"],"rotation_euler",(1.1 if z else 0,0,0),end)
        elif kind in ("reach","pick_up","hold","strike_match"):
            key_obj(parts["upper_arm_R"],"rotation_euler",(0,.35,-.9*intensity),start)
            key_obj(parts["upper_arm_R"],"rotation_euler",(0,.35,.9*intensity),middle)
            key_obj(parts["upper_arm_R"],"rotation_euler",(0,.35,-.9*intensity),end)
        elif kind in ("hug","wave","gesture"):
            for frame, sign in ((start,1),(middle,-1),(end,1)):
                key_obj(parts["upper_arm_L"],"rotation_euler",(0,.35,.9*sign*intensity),frame)
                key_obj(parts["upper_arm_R"],"rotation_euler",(0,.35,-.9*sign*intensity),frame)
        elif kind in ("cry","laugh","surprise"):
            key_obj(parts["mouth"],"scale",(.18,.025,.08 if kind!="cry" else .04),middle)
            key_obj(parts["head"],"rotation_euler",(0,.18 if kind=="cry" else -.12,0),middle)
        elif kind == "fall":
            key_obj(root,"rotation_euler",char["transform"]["rotation"],start)
            key_obj(root,"rotation_euler",(0,0,math.pi/2*intensity),end)
            key_obj(root,"location",(root.location.x,root.location.y,-.55),end)
        elif kind in ("idle","breathe","shiver","jump"):
            z = float(action.get("height",1.2))*intensity if kind=="jump" else (.08*intensity if kind!="shiver" else .03)
            key_obj(root,"location",(root.location.x,root.location.y,0),start)
            key_obj(root,"location",(root.location.x,root.location.y,z),middle)
            key_obj(root,"location",(root.location.x,root.location.y,0),end)

    for action in char.get("actions", []):
        start = int(action.get("start",1))
        end = max(start+1,int(action.get("end",start+24)))
        kind = str(action.get("type","idle")).lower()
        if kind not in supported_actions:
            raise RuntimeError("Unsupported character action: " + kind)
        intensity = max(.1,float(action.get("intensity",1)))
        action_pose(kind,start,end,intensity)
        path = action.get("path",[])
        if isinstance(path,list):
            for point in path:
                if isinstance(point,dict) and "frame" in point and "value" in point:
                    key_obj(root,"location",point["value"],int(point["frame"]))

    for expression in char.get("expressions", []):
        start = int(expression.get("start",1)); end = max(start+1,int(expression.get("end",start+12)))
        kind = str(expression.get("type","neutral")).lower()
        if kind not in supported_expressions:
            raise RuntimeError("Unsupported character expression: " + kind)
        if kind == "blink":
            key_obj(parts["eye_L"],"scale",(.07,.04,.07),start)
            key_obj(parts["eye_R"],"scale",(.07,.04,.07),start)
            key_obj(parts["eye_L"],"scale",(.07,.004,.07),(start+end)//2)
            key_obj(parts["eye_R"],"scale",(.07,.004,.07),(start+end)//2)
            key_obj(parts["eye_L"],"scale",(.07,.04,.07),end)
            key_obj(parts["eye_R"],"scale",(.07,.04,.07),end)
        elif kind in ("smile","happy","laugh"):
            key_obj(parts["mouth"],"scale",(.18,.025,.09),end)
        elif kind in ("sad","crying","fear"):
            key_obj(parts["mouth"],"scale",(.18,.025,.025),end)
            key_obj(parts["brow_L"],"rotation_euler",(0,0,.25),end)
            key_obj(parts["brow_R"],"rotation_euler",(0,0,-.25),end)
        elif kind in ("surprise","anger"):
            key_obj(parts["mouth"],"scale",(.12,.025,.12 if kind=="surprise" else .04),end)
            key_obj(parts["brow_L"],"rotation_euler",(0,0,-.25 if kind=="surprise" else .25),end)
            key_obj(parts["brow_R"],"rotation_euler",(0,0,.25 if kind=="surprise" else -.25),end)
        elif kind == "neutral":
            key_obj(parts["mouth"],"scale",(.13,.025,.035),end)

    for dialogue in char.get("dialogue", []):
        if not isinstance(dialogue,dict): continue
        start=int(dialogue.get("start",1)); end=max(start+1,int(dialogue.get("end",start+24)))
        middle=(start+end)//2
        key_obj(parts["mouth"],"scale",(.13,.025,.035),start)
        key_obj(parts["mouth"],"scale",(.13,.025,.11),middle)
        key_obj(parts["mouth"],"scale",(.13,.025,.035),end)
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
    behavior = str(camera.get("behavior","tracking")).lower()
    if behavior == "orbit" and target_name and target_name in objects:
        target = objects[target_name]
        for frame, angle in ((1,0),(24,math.pi),(48,math.pi*2)):
            obj.location=(target.location.x+8*math.cos(angle),target.location.y+8*math.sin(angle),target.location.z+4)
            obj.keyframe_insert("location",frame=frame)
    if dof.get("focus_keyframes"):
        for item in dof["focus_keyframes"]:
            obj.data.dof.focus_distance=float(item.get("value",10))
            obj.data.dof.keyframe_insert("focus_distance",frame=int(item.get("frame",1)))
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
    if hasattr(bpy.context.scene, "eevee"):
        bpy.context.scene.eevee.taa_render_samples = int(settings.get("samples",32))
    bpy.context.scene.render.use_motion_blur = bool(settings.get("motion_blur",False))

def add_ground(scene, materials):
    env = scene.get("environment", {})
    ground = env.get("ground", {})
    if not ground and not env:
        return
    size = float(ground.get("size", 40)) if isinstance(ground, dict) else 40.0
    bpy.ops.mesh.primitive_plane_add(size=size, location=(0,0,-.02))
    obj = bpy.context.object
    obj.name = scene["id"] + "_ground"
    weather = str(env.get("weather","")).lower()
    wet = "rain" in weather or "storm" in weather
    mat = color_material(scene["id"] + "_ground", (0.055,.065,.09,1), .35 if wet else .15, .35 if wet else .7)
    obj.data.materials.append(mat)

def add_city_preset(scene, materials):
    env=scene.get("environment",{})
    env_type=str(env.get("type","")).lower()
    if "city" not in env_type and "street" not in env_type:
        return
    random.seed(sum(ord(char) for char in scene["id"]))
    road_mat=color_material(scene["id"]+"_road",(0.035,.04,.05,1),.15,.55)
    sidewalk_mat=color_material(scene["id"]+"_sidewalk",(0.28,.30,.31,1),.05,.65)
    building_mat=color_material(scene["id"]+"_building",(0.12,.14,.17,1),.05,.65)
    window_mat=color_material(scene["id"]+"_window",(0.08,.12,.16,1),.05,.25,emission=(.03,.05,.08,1))
    bpy.ops.mesh.primitive_cube_add(size=1,location=(0,0,-.03))
    road=bpy.context.object; road.name=scene["id"]+"_road"; road.scale=(8,24,.05); road.data.materials.append(road_mat)
    for side in (-1,1):
        bpy.ops.mesh.primitive_cube_add(size=1,location=(side*9,0,.08))
        sidewalk=bpy.context.object; sidewalk.name=scene["id"]+"_sidewalk_"+str(side); sidewalk.scale=(2,24,.18); sidewalk.data.materials.append(sidewalk_mat)
    for index in range(12):
        side=-1 if index%2==0 else 1
        x=side*(11+random.uniform(-1,1))
        y=-10+(index//2)*4
        height=random.uniform(4,10)
        bpy.ops.mesh.primitive_cube_add(size=1,location=(x,y,height/2))
        building=bpy.context.object; building.name=scene["id"]+"_building_"+str(index); building.scale=(3,3,height/2); building.data.materials.append(building_mat)
        for floor in range(2,int(height)):
            for column in (-1,1):
                bpy.ops.mesh.primitive_cube_add(size=.25,location=(x+column*.85,y-side*.2,floor))
                window=bpy.context.object; window.name=scene["id"]+"_window_"+str(index)+"_"+str(floor)+"_"+str(column); window.scale=(.35,.08,.35); window.data.materials.append(window_mat)
    for index in range(6):
        x=-7 if index%2==0 else 7
        y=-10+index*4
        bpy.ops.mesh.primitive_cylinder_add(vertices=12,radius=.08,depth=3,location=(x,y,1.5))
        pole=bpy.context.object; pole.name=scene["id"]+"_streetlight_"+str(index)
        bpy.ops.object.light_add(type="POINT",location=(x,y,3))
        light=bpy.context.object; light.name=scene["id"]+"_streetlight_light_"+str(index); light.data.energy=80; light.data.color=(1,.55,.25)
    for index in range(8):
        bpy.ops.mesh.primitive_plane_add(size=1,location=(random.uniform(-7,7),random.uniform(-10,10),.01))
        puddle=bpy.context.object; puddle.name=scene["id"]+"_puddle_"+str(index); puddle.scale=(random.uniform(.8,2),random.uniform(.3,.8),1)
        puddle.data.materials.append(road_mat)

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
    count = max(1, min(int(count), 120))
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

def add_snow(scene, total_frames, count=40):
    count = max(1,min(int(count),80))
    random.seed(sum(ord(char) for char in scene["id"]))
    mat = color_material(scene["id"]+"_snow",(0.9,.95,1,1),0,.25,emission=(.15,.18,.25,1))
    for index in range(count):
        bpy.ops.mesh.primitive_uv_sphere_add(segments=8,ring_count=4,radius=.045,location=(random.uniform(-12,12),random.uniform(-12,12),random.uniform(2,12)))
        flake=bpy.context.object
        flake.name=scene["id"]+"_snow_"+str(index)
        flake.data.materials.append(mat)
        flake.keyframe_insert("location",frame=1)
        flake.location.z=-1
        flake.keyframe_insert("location",frame=max(2,total_frames))

def add_fog(scene, total_frames):
    mat=bpy.data.materials.new(scene["id"]+"_fog")
    mat.use_nodes=True
    nodes=mat.node_tree.nodes; links=mat.node_tree.links
    nodes.clear()
    output=nodes.new("ShaderNodeOutputMaterial")
    volume=nodes.new("ShaderNodeVolumePrincipled")
    volume.inputs["Density"].default_value=.035
    volume.inputs["Color"].default_value=(.45,.55,.65,1)
    links.new(volume.outputs["Volume"],output.inputs["Volume"])
    bpy.ops.mesh.primitive_cube_add(size=1,location=(0,0,4))
    fog=bpy.context.object
    fog.name=scene["id"]+"_fog"
    fog.scale=(18,18,5)
    fog.data.materials.append(mat)
    fog.hide_render=False

def add_sparks(scene,effect,total_frames):
    start=max(1,int(effect.get("start",1)))
    end=min(max(start+1,int(effect.get("end",start+24))),total_frames)
    location=effect.get("location",[0,0,1])
    random.seed(sum(ord(char) for char in scene["id"]))
    mat=color_material(scene["id"]+"_sparks",(1,.35,.03,1),0,.2,emission=(1,.25,.02,1))
    for index in range(24):
        bpy.ops.mesh.primitive_uv_sphere_add(segments=8,ring_count=4,radius=.035,location=location)
        spark=bpy.context.object
        spark.name=scene["id"]+"_spark_"+str(index)
        spark.data.materials.append(mat)
        spark.keyframe_insert("location",frame=start)
        spark.location=(location[0]+random.uniform(-2,2),location[1]+random.uniform(-2,2),location[2]+random.uniform(-1,3))
        spark.keyframe_insert("location",frame=end)

def add_explosion(scene,effect,total_frames):
    start=max(1,int(effect.get("start",1)))
    end=min(max(start+1,int(effect.get("end",start+24))),total_frames)
    location=effect.get("location",[0,0,1])
    bpy.ops.mesh.primitive_uv_sphere_add(segments=24,ring_count=12,radius=.2,location=location)
    blast=bpy.context.object
    blast.name=scene["id"]+"_explosion"
    mat=color_material(blast.name,(1,.12,.02,1),0,.2,emission=(1,.08,.01,1))
    blast.data.materials.append(mat)
    blast.scale=(.01,.01,.01); blast.keyframe_insert("scale",frame=start)
    blast.scale=(4,4,4); blast.keyframe_insert("scale",frame=(start+end)//2)
    blast.scale=(.01,.01,.01); blast.keyframe_insert("scale",frame=end)

def add_dust(scene,effect,total_frames):
    start=max(1,int(effect.get("start",1)))
    end=min(max(start+1,int(effect.get("end",start+24))),total_frames)
    location=effect.get("location",[0,0,.2])
    random.seed(sum(ord(char) for char in scene["id"]))
    mat=color_material(scene["id"]+"_dust",(0.55,.42,.28,1),0,.7)
    for index in range(36):
        bpy.ops.mesh.primitive_uv_sphere_add(segments=8,ring_count=4,radius=.035,location=location)
        dust=bpy.context.object
        dust.name=scene["id"]+"_dust_"+str(index)
        dust.data.materials.append(mat)
        dust.keyframe_insert("location",frame=start)
        dust.location=(location[0]+random.uniform(-2,2),location[1]+random.uniform(-2,2),location[2]+random.uniform(.2,2))
        dust.scale=(.01,.01,.01); dust.keyframe_insert("scale",frame=start)
        dust.scale=(1,1,1); dust.keyframe_insert("scale",frame=(start+end)//2)
        dust.scale=(.01,.01,.01); dust.keyframe_insert("scale",frame=end)

def add_speed_lines(scene,effect,total_frames):
    start=max(1,int(effect.get("start",1)))
    end=min(max(start+1,int(effect.get("end",start+24))),total_frames)
    random.seed(sum(ord(char) for char in scene["id"]))
    mat=color_material(scene["id"]+"_speed_lines",(1,1,1,1),0,.2,emission=(.8,.8,.8,1))
    for index in range(18):
        x=random.uniform(-8,8); y=random.uniform(-8,8); z=random.uniform(.2,5)
        bpy.ops.mesh.primitive_cube_add(size=1,location=(x,y,z))
        line=bpy.context.object
        line.name=scene["id"]+"_speed_line_"+str(index)
        line.scale=(.02,.02,random.uniform(1,4))
        line.data.materials.append(mat)
        line.hide_render=True; line.keyframe_insert("hide_render",frame=start)
        line.hide_render=False; line.keyframe_insert("hide_render",frame=(start+end)//2)
        line.hide_render=True; line.keyframe_insert("hide_render",frame=end)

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
    add_city_preset(scene,materials)
    add_environment_objects(scene,materials)
    weather=str(env.get("weather","")).lower()
    rain_added=False
    for particle in scene.get("particles",[]):
        if "rain" in str(particle.get("type","")).lower():
            add_rain(scene,total_frames,particle.get("count",60))
            rain_added=True
    if "rain" in weather and not rain_added:
        add_rain(scene,total_frames,env.get("rain_count",60))
    if "snow" in weather:
        add_snow(scene,total_frames,env.get("snow_count",40))
    if "fog" in weather:
        add_fog(scene,total_frames)
    for effect in scene.get("effects",[]):
        kind=str(effect.get("type","")).lower()
        if "match" in kind or "flame" in kind:
            add_match_flame(scene,effect,total_frames)
        elif "window" in kind or "light" in kind:
            add_window_lights(scene,effect,total_frames)
        elif "spark" in kind:
            add_sparks(scene,effect,total_frames)
        elif "explosion" in kind:
            add_explosion(scene,effect,total_frames)
        elif "dust" in kind:
            add_dust(scene,effect,total_frames)
        elif "speed" in kind:
            add_speed_lines(scene,effect,total_frames)
        elif "snow" in kind:
            add_snow(scene,total_frames,effect.get("count",40))
        elif "fog" in kind:
            add_fog(scene,total_frames)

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
        source_fps = int(document.metadata.get("source_fps", document.render.fps))
        target_fps = int(document.render.fps)
        source_start = 1
        normalized_scenes = []
        for index, scene in enumerate(payload_data["scenes"]):
            if index in selected:
                normalized_scenes.append(
                    _normalize_scene_frames(
                        scene,
                        source_start=source_start,
                        source_fps=source_fps,
                        target_fps=target_fps,
                    )
                )
            source_start += max(
                1,
                int(round(float(scene["duration"]) * source_fps)),
            )
        payload_data["scenes"] = normalized_scenes
        payload_data["shot_numbers"] = [index + 1 for index in selected]
        payload = json.dumps(payload_data, separators=(",", ":"))
        root = str(Path(asset_root or job_dir).resolve())
        script = BLENDER_SCRIPT.replace("__DATA__", payload.replace('\\', '\\\\').replace('"""', '\\"\\"\\"')).replace("__JOB_DIR__", str(job_dir).replace('\\', '\\\\').replace('"""', '\\"\\"\\"')).replace("__ASSET_ROOT__", root.replace('\\', '\\\\').replace('"""', '\\"\\"\\"'))
        path = job_dir / "blender_scene.py"
        path.write_text(script, encoding="utf-8")
        return path

    def render(self, document: AnimationDocument, job_dir: str | Path, *, asset_root: str | Path | None = None, scene_indices: list[int] | None = None, cancel_event: threading.Event | None = None) -> list[Path]:
        caps = detect_capabilities()["blender"]
        if not caps["available"] or not caps.get("executable"):
            raise CapabilityError("Blender is required for rendering", issues=[EngineIssue("BLENDER_NOT_AVAILABLE", caps.get("detail", "Blender was not found"), hint="Install Blender and set ANIMATEME_BLENDER if it is not on PATH.")])
        script = self.generate_script(document, job_dir, asset_root=asset_root, scene_indices=scene_indices)
        command = [caps["executable"], "--background", "--factory-startup", "--python", str(script)]
        try:
            process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, cwd=str(Path(job_dir)))
            deadline = time.monotonic() + self.timeout_seconds
            output = ""
            while True:
                if cancel_event and cancel_event.is_set():
                    process.kill()
                    process.communicate()
                    raise RenderError("Blender render was cancelled", issues=[EngineIssue("BLENDER_CANCELLED", "The production was cancelled")])
                try:
                    output, _ = process.communicate(timeout=0.25)
                    break
                except subprocess.TimeoutExpired:
                    if time.monotonic() >= deadline:
                        process.kill()
                        process.communicate()
                        raise RenderError("Blender render exceeded the configured timeout", issues=[EngineIssue("BLENDER_TIMEOUT", f"Timeout after {self.timeout_seconds} seconds")])
        except OSError as exc:
            raise RenderError("Blender could not be executed", issues=[EngineIssue("BLENDER_EXECUTION_FAILED", str(exc))]) from exc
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


def _normalize_scene_frames(
    scene: dict,
    *,
    source_start: int,
    source_fps: int,
    target_fps: int,
) -> dict:
    scene = json.loads(json.dumps(scene))
    source_end = source_start + max(
        1,
        int(round(float(scene["duration"]) * source_fps)),
    ) - 1

    def remap(frame: Any) -> int:
        frame_value = int(frame)
        relative = max(0, min(frame_value, source_end) - source_start)
        return max(
            1,
            int(round(relative * target_fps / source_fps)) + 1,
        )

    def normalize_keyframes(value: Any) -> None:
        if not isinstance(value, dict):
            return
        for channel in value.values():
            if not isinstance(channel, list):
                continue
            for keyframe in channel:
                if isinstance(keyframe, dict) and "frame" in keyframe:
                    keyframe["frame"] = remap(keyframe["frame"])

    for item in scene.get("objects", []):
        normalize_keyframes(item.get("keyframes", {}))
    for character in scene.get("characters", []):
        normalize_keyframes(character.get("keyframes", {}))
        for action in character.get("actions", []):
            if isinstance(action, dict):
                if "start" in action:
                    action["start"] = remap(action["start"])
                if "end" in action:
                    action["end"] = remap(action["end"])
        for expression in character.get("expressions", []):
            if isinstance(expression, dict):
                if "start" in expression:
                    expression["start"] = remap(expression["start"])
                if "end" in expression:
                    expression["end"] = remap(expression["end"])
    for camera in scene.get("cameras", []):
        normalize_keyframes(camera.get("keyframes", {}))
    for item in scene.get("particles", []):
        if isinstance(item, dict):
            if "start" in item:
                item["start"] = remap(item["start"])
            if "end" in item:
                item["end"] = remap(item["end"])
    for item in scene.get("effects", []):
        if isinstance(item, dict):
            if "start" in item:
                item["start"] = remap(item["start"])
            if "end" in item:
                item["end"] = remap(item["end"])
    return scene
