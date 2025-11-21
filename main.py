#!/usr/bin/env python3
"""
Combine multiple FBX animations onto a single character and export as GLB.

Requirements:
    - Blender's Python module "bpy" must be available
      (either run inside Blender or install "bpy" from PyPI).
"""

import argparse
import os
import sys

try:
    import bpy  # type: ignore
except ImportError:
    print(
        "Error: this script requires Blender's 'bpy' module.\n"
        "Run it from Blender, or install 'bpy' into your Python environment.",
        file=sys.stderr,
    )
    sys.exit(1)


def parse_args(argv=None) -> argparse.Namespace:
    """
    Parse CLI arguments.

    Supports both:
        - python3 script.py ...
        - blender --background --python script.py -- ...
    """
    if argv is None:
        argv = sys.argv[1:]

    # If running under Blender, everything after '--' belongs to us
    if "--" in argv:
        argv = argv[argv.index("--") + 1 :]

    parser = argparse.ArgumentParser(
        description="Combine FBX animations into a single GLB file."
    )
    parser.add_argument(
        "--model",
        required=True,
        help="Base FBX file with the character mesh and skeleton.",
    )
    parser.add_argument(
        "--animations",
        nargs="+",
        required=True,
        help="One or more FBX files that contain animations for the same rig.",
    )
    parser.add_argument(
        "--output",
        required=True,
        help="Path to the resulting GLB file (e.g. final.glb).",
    )
    return parser.parse_args(argv)


def clear_scene() -> None:
    """Remove all existing objects and unused data from the scene."""
    # Delete all objects
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete()

    # Clean up unused data-blocks (optional but keeps file tidy)
    for collection in (
        bpy.data.meshes,
        bpy.data.armatures,
        bpy.data.materials,
        bpy.data.actions,
        bpy.data.images,
    ):
        for block in list(collection):
            if not block.users:
                collection.remove(block)


def import_fbx(filepath: str):
    """
    Import an FBX file and return the list of newly created objects.
    """
    if not os.path.isfile(filepath):
        raise FileNotFoundError(filepath)

    before_objects = set(bpy.data.objects)
    bpy.ops.import_scene.fbx(filepath=filepath)
    after_objects = set(bpy.data.objects)

    new_objects = [obj for obj in after_objects - before_objects]
    return new_objects


def choose_main_armature(objects) -> bpy.types.Object:
    """
    Given a list of objects, choose the armature that looks like the main rig:
    the one with the largest number of bones.
    """
    armatures = [obj for obj in objects if obj.type == "ARMATURE"]
    if not armatures:
        raise RuntimeError("No armature found in the imported base model.")

    # Choose armature with most bones (works well for Mixamo-style rigs)
    main = max(armatures, key=lambda a: len(a.data.bones))
    return main


def import_base_model(model_path: str):
    """
    Import the base character FBX and return (armature, meshes).

    Meshes are all meshes parented to that armature. If none are parented,
    all meshes from the imported set are returned.
    """
    print(f"[INFO] Importing base model: {model_path}")
    new_objects = import_fbx(model_path)

    armature = choose_main_armature(new_objects)

    meshes = [
        obj for obj in new_objects if obj.type == "MESH" and obj.parent == armature
    ]
    if not meshes:
        meshes = [obj for obj in new_objects if obj.type == "MESH"]

    if not meshes:
        print(
            "[WARN] No mesh objects found in the base model; "
            "only the armature will be exported."
        )

    print(f"[INFO] Using armature: {armature.name}")
    for m in meshes:
        print(f"[INFO] Using mesh: {m.name}")

    return armature, meshes


def add_animations_from_fbx(base_armature: bpy.types.Object, anim_path: str):
    """
    Import a FBX that contains an animation and copy its actions to the base armature.

    Assumes that the animation FBX has the same rig structure (e.g. Mixamo).
    """
    print(f"[INFO] Importing animation FBX: {anim_path}")

    if not os.path.isfile(anim_path):
        raise FileNotFoundError(anim_path)

    # Track which actions and objects are new after import
    actions_before = set(bpy.data.actions)
    objects_before = set(bpy.data.objects)

    bpy.ops.import_scene.fbx(filepath=anim_path)

    new_actions = [a for a in bpy.data.actions if a not in actions_before]
    new_objects = [o for o in bpy.data.objects if o not in objects_before]

    base_name = os.path.splitext(os.path.basename(anim_path))[0]
    created_actions = []

    if not new_actions:
        print(
            f"[WARN] No new actions detected from '{anim_path}'. "
            "Is this FBX actually containing animation?"
        )

    # Make sure the armature has animation data
    if base_armature.animation_data is None:
        base_armature.animation_data_create()

    for idx, src_action in enumerate(new_actions):
        # Duplicate the action so we can safely delete imported objects later
        new_action = src_action.copy()

        if len(new_actions) == 1:
            new_action.name = base_name
        else:
            new_action.name = f"{base_name}_{idx}"

        # Ensure Blender keeps this action and knows it belongs to an armature
        new_action.use_fake_user = True
        new_action.id_root = "ARMATURE"

        # Briefly assign it to the base armature to establish the link
        base_armature.animation_data.action = new_action

        print(f"[INFO] Added action: {new_action.name}")
        created_actions.append(new_action)

    # Remove imported temporary objects (their skeleton+mesh are no longer needed)
    for obj in new_objects:
        # Safety: base_armature should not be among new_objects, but check anyway
        if obj == base_armature:
            continue
        bpy.data.objects.remove(obj, do_unlink=True)

    return created_actions


def export_glb(output_path: str) -> None:
    """
    Export the current scene as a single GLB file.
    """
    output_path = os.path.abspath(output_path)
    out_dir = os.path.dirname(output_path)
    if out_dir and not os.path.exists(out_dir):
        os.makedirs(out_dir, exist_ok=True)

    print(f"[INFO] Exporting GLB to: {output_path}")

    # Minimal glTF export call; defaults are usually fine for Godot
    bpy.ops.export_scene.gltf(
        filepath=output_path,
        export_format="GLB",
    )

    print("[INFO] Export complete.")


def main():
    args = parse_args()

    model_path = os.path.abspath(args.model)
    anim_paths = [os.path.abspath(p) for p in args.animations]
    output_path = os.path.abspath(args.output)

    clear_scene()

    base_armature, _meshes = import_base_model(model_path)

    for anim_path in anim_paths:
        add_animations_from_fbx(base_armature, anim_path)

    # At this point:
    # - we have one armature + (optionally) meshes from base model
    # - multiple Actions targeting that armature
    # Blender's glTF exporter will create one animation per Action.
    export_glb(output_path)


if __name__ == "__main__":
    main()
