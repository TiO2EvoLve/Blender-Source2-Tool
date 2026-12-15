"""High level export pipeline: one mesh object -> FBX + textures/vmat + vmdl."""
from __future__ import annotations

import os
import re

import bpy

from . import kv3_text
from .material_export import export_material

TEMPLATE_DIR = os.path.join(os.path.dirname(__file__), "templates")
MODEL_TEMPLATE_PATH = os.path.join(TEMPLATE_DIR, "model.vmdl")
RESOURCE_PREFIX = "models"

_INVALID_NAME_RE = re.compile(r"[^a-z0-9_-]+")


def sanitize_asset_name(name, fallback="asset"):
    """Turn an arbitrary Blender name into a lowercase, s&box friendly file name."""
    cleaned = _INVALID_NAME_RE.sub("_", str(name).strip().lower()).strip("_-")
    return cleaned or fallback


def unique_name(base, used):
    """Return ``base`` or ``base_2`` ... and remember it in ``used``."""
    if base not in used:
        used.add(base)
        return base
    index = 2
    while "%s_%d" % (base, index) in used:
        index += 1
    result = "%s_%d" % (base, index)
    used.add(result)
    return result


def collect_materials(obj, warnings):
    materials = []
    seen = set()
    for slot in obj.material_slots:
        material = slot.material
        if material is None:
            warnings.append('物体 "%s": 存在空的材质槽，已跳过' % obj.name)
            continue
        if material.name in seen:
            continue
        seen.add(material.name)
        materials.append(material)
    return materials


def export_fbx(context, obj, filepath):
    """Export a single mesh as FBX while preserving the user's selection."""
    try:
        export_operator = bpy.ops.export_scene.fbx
    except AttributeError as exc:
        raise RuntimeError("未找到内置 FBX 导出器（io_scene_fbx），请在 Blender 偏好设置中启用它") from exc

    view_layer = context.view_layer
    previous_selection = [other.name for other in view_layer.objects if other.select_get()]
    previous_active = view_layer.objects.active
    try:
        for other in view_layer.objects:
            other.select_set(False)
        obj.select_set(True)
        view_layer.objects.active = obj
        export_operator(
            filepath=filepath,
            use_selection=True,
            global_scale=1.0,
            axis_forward='X',
            axis_up='Z',
            object_types={'MESH'},
            bake_space_transform=True,
            use_mesh_modifiers=True,
        )
    finally:
        for other in view_layer.objects:
            try:
                other.select_set(other.name in previous_selection)
            except RuntimeError:
                pass
        view_layer.objects.active = previous_active


def export_vmdl(safe_object_name, material_plan, vmdl_path):
    """Patch the bundled model.vmdl template and write it next to the FBX."""
    data, header = kv3_text.load(MODEL_TEMPLATE_PATH)
    fbx_resource = "%s/%s/%s.fbx" % (RESOURCE_PREFIX, safe_object_name, safe_object_name)

    for child in data["rootNode"]["children"]:
        node_class = child.get("_class")
        if node_class == "RenderMeshList":
            for render_mesh in child.get("children", []):
                if "filename" in render_mesh:
                    render_mesh["filename"] = fbx_resource
        elif node_class == "MaterialGroupList":
            for group in child.get("children", []):
                if group.get("_class") != "DefaultMaterialGroup":
                    continue
                remaps = group.setdefault("remaps", [])
                for material, stem in material_plan:
                    remaps.append({
                        "from": "%s.vmat" % material.name,
                        "to": "%s/%s/materials/%s.vmat" % (RESOURCE_PREFIX, safe_object_name, stem),
                    })

    kv3_text.dump(data, vmdl_path, header=header)


def export_object(context, obj, output_root, safe_object_name):
    """Export one mesh object.  Returns a list of non-fatal warning strings."""
    warnings = []

    export_dir = os.path.join(output_root, safe_object_name)
    texture_dir = os.path.join(export_dir, "texture")
    materials_dir = os.path.join(export_dir, "materials")
    os.makedirs(texture_dir, exist_ok=True)
    os.makedirs(materials_dir, exist_ok=True)

    materials = collect_materials(obj, warnings)
    used_material_names = set()
    material_plan = []  # list[(material, stem)]
    for material in materials:
        stem = unique_name(sanitize_asset_name(material.name, "material"), used_material_names)
        material_plan.append((material, stem))

    for material, stem in material_plan:
        export_material(material, safe_object_name, export_dir, stem, warnings)

    if not obj.data.polygons:
        warnings.append('物体 "%s" 没有面，导出的 FBX 可能是空的' % obj.name)

    fbx_path = os.path.join(export_dir, safe_object_name + ".fbx")
    export_fbx(context, obj, fbx_path)

    vmdl_path = os.path.join(export_dir, safe_object_name + ".vmdl")
    export_vmdl(safe_object_name, material_plan, vmdl_path)

    return warnings
