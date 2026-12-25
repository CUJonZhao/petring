"""Optimize a Rodin GLB and package it as DeskPet's USDZ model.

Run with Blender 5.2+: blender --background --python scripts/prepare_rodin_model.py \
    -- .work/rodin_delta_2026-12-25/Delta-Rodin-pbr.glb Resources/Delta-Rodin.usdz
"""

import argparse
import sys
from pathlib import Path

import bpy


arguments = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
parser = argparse.ArgumentParser()
parser.add_argument("source", type=Path)
parser.add_argument("output", type=Path)
parser.add_argument("--target-faces", type=int, default=100_000)
options = parser.parse_args(arguments)

if options.target_faces < 1:
    parser.error("--target-faces must be positive")
if not options.source.is_file():
    parser.error(f"source file does not exist: {options.source}")

bpy.ops.object.select_all(action="SELECT")
bpy.ops.object.delete(use_global=False)
bpy.ops.import_scene.gltf(filepath=str(options.source.resolve()))
meshes = [item for item in bpy.context.scene.objects if item.type == "MESH"]
if not meshes:
    raise RuntimeError("Rodin GLB has no mesh")

original_faces = sum(len(item.data.polygons) for item in meshes)
ratio = min(1.0, options.target_faces / original_faces)
for item in meshes:
    bpy.ops.object.select_all(action="DESELECT")
    item.select_set(True)
    bpy.context.view_layer.objects.active = item
    if ratio < 1:
        modifier = item.modifiers.new("DeskPet face budget", "DECIMATE")
        modifier.ratio = ratio
        modifier.use_collapse_triangulate = True
        bpy.ops.object.modifier_apply(modifier=modifier.name)

optimized_faces = sum(len(item.data.polygons) for item in meshes)
options.output.parent.mkdir(parents=True, exist_ok=True)
bpy.ops.wm.usd_export(
    filepath=str(options.output.resolve()),
    selected_objects_only=False,
    export_animation=False,
    export_lights=False,
    export_cameras=False,
    export_materials=True,
    generate_preview_surface=True,
    convert_orientation=False,
)
print(f"[rodin] faces: {original_faces} -> {optimized_faces}")
print(f"[rodin] wrote {options.output.resolve()}")
