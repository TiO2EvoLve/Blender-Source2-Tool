"""Blender operators for the Source 2 Tool addon."""
# NOTE: do not add "from __future__ import annotations" here: the framework's
# auto_load evaluates annotations of Blender classes with empty globals.
import os
import traceback

import bpy
from mathutils import Matrix

from ..config import __addon_name__
from .exporter import export_object, sanitize_asset_name, unique_name


# ---------------------------------------------------------------------------
# 界面语言
# ---------------------------------------------------------------------------
class ChangeLanguage(bpy.types.Operator):
    """切换 Blender 界面语言（简体中文 / 英文）"""

    bl_idname = "source2_tool.change_language"
    bl_label = "Change Language"
    bl_description = "在简体中文与英文界面之间切换（不会自动保存用户偏好设置）"
    bl_options = {'REGISTER'}

    @classmethod
    def poll(cls, context):
        return True

    def execute(self, context):
        view = context.preferences.view
        # Blender 4.x / 5.x 使用 zh_HANS 作为简体中文的语言标识。
        view.language = 'en_US' if view.language == 'zh_HANS' else 'zh_HANS'
        view.use_translate_interface = True
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# 单位换算
# ---------------------------------------------------------------------------
class ChangeHammerUnit(bpy.types.Operator):
    """按 1 m = 39.37 Hammer 单位缩小选中的网格"""

    bl_idname = "source2_tool.change_hammer_unit"
    bl_label = "Convert to Hammer Units"
    bl_description = "把选中网格的几何尺寸从米换算为 Hammer 单位（1 m = 39.37），并烘焙进网格数据；已转换过的物体会被跳过"
    bl_options = {'REGISTER', 'UNDO'}

    UNIT_SCALE = 1.0 / 39.3700787
    _FLAG = "source2_hammer_units_converted"

    @classmethod
    def poll(cls, context):
        return any(obj.type == 'MESH' for obj in context.selected_editable_objects)

    def execute(self, context):
        converted = 0
        skipped = 0
        for obj in [o for o in context.selected_editable_objects if o.type == 'MESH']:
            if obj.get(self._FLAG, False):
                skipped += 1
                continue
            if obj.data.users > 1:
                obj.data = obj.data.copy()
            obj.data.transform(Matrix.Scale(self.UNIT_SCALE, 4))
            obj.data.update()
            obj[self._FLAG] = True
            converted += 1

        if converted == 0:
            self.report({'INFO'}, "选中的网格已经换算过了")
        elif skipped:
            self.report({'INFO'}, "已换算 %d 个物体，跳过 %d 个已换算过的物体" % (converted, skipped))
        else:
            self.report({'INFO'}, "已换算 %d 个物体的尺寸（物体原点位置保持不变）" % converted)
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# 描边
# ---------------------------------------------------------------------------
_OUTLINE_MODIFIER_NAME = "Source2 Outline"
_OUTLINE_MATERIAL_NAME = "Source2_Outline"
_OUTLINE_MATERIAL_TAG = "source2_outline_material"


def _get_outline_material(color):
    material = None
    for candidate in bpy.data.materials:
        if candidate.get(_OUTLINE_MATERIAL_TAG, False):
            material = candidate
            break

    if material is None:
        material = bpy.data.materials.new(_OUTLINE_MATERIAL_NAME)
        material[_OUTLINE_MATERIAL_TAG] = True
        material.use_nodes = True

    material.use_backface_culling = True
    material.diffuse_color = (color[0], color[1], color[2], 1.0)

    if material.node_tree is not None:
        principled = next(
            (node for node in material.node_tree.nodes if node.type == 'BSDF_PRINCIPLED'), None
        )
        if principled is not None:
            principled.inputs["Base Color"].default_value = (color[0], color[1], color[2], 1.0)
            if "Roughness" in principled.inputs:
                principled.inputs["Roughness"].default_value = 1.0
            if "Metallic" in principled.inputs:
                principled.inputs["Metallic"].default_value = 0.0
            specular = principled.inputs.get("Specular IOR Level")
            if specular is None:
                specular = principled.inputs.get("Specular")
            if specular is not None:
                specular.default_value = 0.0

    return material


def _add_outline_to_object(obj, outline_material, thickness):
    mesh = obj.data
    if mesh.users > 1:
        obj.data = mesh.copy()
        mesh = obj.data

    slots = obj.material_slots
    if len(slots) > 0 and slots[-1].material is outline_material:
        slot_index = len(slots) - 1
    else:
        slot_index = len(slots)
        mesh.materials.append(outline_material)

    modifier = obj.modifiers.get(_OUTLINE_MODIFIER_NAME)
    if modifier is None or modifier.type != 'SOLIDIFY':
        modifier = obj.modifiers.new(_OUTLINE_MODIFIER_NAME, 'SOLIDIFY')
    modifier.thickness = thickness
    modifier.use_flip_normals = True
    modifier.use_quality_normals = True
    modifier.use_rim = True
    # Solidify adds this offset to the face material index; Blender clamps the
    # result to the last slot, so every generated shell face uses the outline.
    modifier.material_offset = slot_index
    modifier.material_offset_rim = slot_index


class AddOutline(bpy.types.Operator):
    """一键添加/更新描边：Solidify 修改器 + 背面剔除的描边材质"""

    bl_idname = "source2_tool.add_outline"
    bl_label = "Add Outline"
    bl_description = "为选中的网格添加或更新描边修改器与描边材质，可重复点击而不会叠加"
    bl_options = {'REGISTER', 'UNDO'}

    thickness: bpy.props.FloatProperty(
        name="Thickness",
        description="描边厚度（Blender 单位）",
        default=0.05,
        min=0.0,
        soft_max=1.0,
        precision=4,
        unit='LENGTH',
    )
    color: bpy.props.FloatVectorProperty(
        name="Outline Color",
        description="描边颜色",
        subtype='COLOR',
        size=3,
        default=(0.0, 0.0, 0.0),
        min=0.0,
        max=1.0,
    )

    @classmethod
    def poll(cls, context):
        return any(obj.type == 'MESH' for obj in context.selected_editable_objects)

    def execute(self, context):
        targets = [obj for obj in context.selected_editable_objects if obj.type == 'MESH']
        if not targets:
            self.report({'ERROR'}, "请选择至少一个网格物体")
            return {'CANCELLED'}

        outline_material = _get_outline_material(tuple(self.color))
        for obj in targets:
            _add_outline_to_object(obj, outline_material, self.thickness)
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# 导出
# ---------------------------------------------------------------------------
class ExportModel(bpy.types.Operator):
    """一键导出选中的网格为 s&box 可用的模型与材质"""

    bl_idname = "source2_tool.export_model"
    bl_label = "Export Model"
    bl_description = "为每个选中的网格导出 FBX、贴图、vmat 和 vmdl 到设置的 models 目录"
    bl_options = {'REGISTER'}

    @classmethod
    def poll(cls, context):
        return any(obj.type == 'MESH' for obj in context.selected_objects)

    def execute(self, context):
        addon = context.preferences.addons.get(__addon_name__)
        if addon is None or addon.preferences is None:
            self.report({'ERROR'}, "找不到插件偏好设置")
            return {'CANCELLED'}
        addon_prefs = addon.preferences

        raw_path = (addon_prefs.filepath or "").strip()
        if not raw_path:
            self.report({'ERROR'}, "请先在面板或插件偏好设置中设置导出目录（s&box 内容根目录下的 models 文件夹）")
            return {'CANCELLED'}

        output_root = os.path.abspath(bpy.path.abspath(raw_path))
        try:
            os.makedirs(output_root, exist_ok=True)
        except OSError as exc:
            self.report({'ERROR'}, "无法创建导出目录: %s" % exc)
            return {'CANCELLED'}

        objects = [obj for obj in context.selected_objects if obj.type == 'MESH']
        if not objects:
            self.report({'ERROR'}, "请选择至少一个网格物体")
            return {'CANCELLED'}

        warnings = []
        if os.path.basename(os.path.normpath(output_root)).lower() != "models":
            warnings.append(
                "导出目录名不是 models：vmat/vmdl 中的资源路径固定以 models/ 开头，"
                "请把导出目录设为 s&box 内容根目录下的 models 文件夹"
            )

        used_object_names = set()
        failures = []
        exported = 0

        window_manager = getattr(context, "window_manager", None)
        if window_manager is not None:
            window_manager.progress_begin(0, len(objects))
        try:
            for index, obj in enumerate(objects):
                safe_object_name = unique_name(sanitize_asset_name(obj.name, "model"), used_object_names)
                try:
                    warnings.extend(export_object(context, obj, output_root, safe_object_name))
                    exported += 1
                except Exception as exc:  # keep exporting the remaining objects
                    failures.append("%s: %s" % (obj.name, exc))
                    traceback.print_exc()
                if window_manager is not None:
                    window_manager.progress_update(index + 1)
        finally:
            if window_manager is not None:
                window_manager.progress_end()

        if warnings:
            self.report({'WARNING'}, "；".join(warnings[:8]))
        if failures:
            self.report({'ERROR'}, "部分物体导出失败 (%d 个): %s" % (len(failures), " | ".join(failures[:8])))
            return {'CANCELLED'}

        self.report({'INFO'}, "已导出 %d 个模型到 %s" % (exported, output_root))
        return {'FINISHED'}
