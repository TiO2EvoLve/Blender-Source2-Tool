# NOTE: do not add "from __future__ import annotations" here: the framework's
# auto_load evaluates annotations of Blender classes with empty globals.
import bpy

from ..operators.AddonOperators import ChangeLanguage, ChangeHammerUnit, AddOutline, ExportModel
from ....common.types.framework import reg_order
from ..config import __addon_name__


class BasePanel:
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Source 2"

    @classmethod
    def poll(cls, context: bpy.types.Context):
        return True


def _get_preferences(context):
    addon = context.preferences.addons.get(__addon_name__)
    if addon is None:
        return None
    return addon.preferences


@reg_order(0)
class Source2ToolPanel(BasePanel, bpy.types.Panel):
    bl_label = "Source 2 Tools"
    bl_idname = "SOURCE2_PT_main"

    def draw(self, context: bpy.types.Context):
        layout = self.layout
        column = layout.column(align=True)
        column.operator(ChangeHammerUnit.bl_idname)
        column.operator(AddOutline.bl_idname)


@reg_order(1)
class ExportPanel(BasePanel, bpy.types.Panel):
    bl_label = "Export"
    bl_idname = "SOURCE2_PT_export"

    def draw(self, context: bpy.types.Context):
        layout = self.layout
        prefs = _get_preferences(context)
        if prefs is None:
            layout.label(text="Addon preferences not available", icon='ERROR')
            return

        layout.prop(prefs, "filepath", text="Output Folder")
        meshes = [obj for obj in context.selected_objects if obj.type == 'MESH']
        layout.label(text="Selected meshes: %d" % len(meshes))

        row = layout.row()
        row.scale_y = 1.4
        row.enabled = len(meshes) > 0
        row.operator(ExportModel.bl_idname, icon='EXPORT')


@reg_order(2)
class OtherToolsPanel(BasePanel, bpy.types.Panel):
    bl_label = "Other Tools"
    bl_idname = "SOURCE2_PT_other"

    def draw(self, context: bpy.types.Context):
        layout = self.layout
        layout.operator(ChangeLanguage.bl_idname)
