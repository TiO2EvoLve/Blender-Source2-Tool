import os

import bpy
from bpy.props import StringProperty
from bpy.types import AddonPreferences

from ..config import __addon_name__


class Source2ToolPreferences(AddonPreferences):
    # this must match the add-on name (the folder name of the unzipped file)
    bl_idname = __addon_name__

    filepath: StringProperty(
        name="Output Folder",
        description="s&box 内容目录下的 models 文件夹，例如 .../content/models",
        default="",
        subtype='DIR_PATH',
    )

    def draw(self, context: bpy.types.Context):
        layout = self.layout
        layout.prop(self, "filepath")
        if not self.filepath:
            layout.label(text="请选择 s&box 内容根目录下的 models 文件夹", icon='INFO')
        elif os.path.basename(os.path.normpath(bpy.path.abspath(self.filepath))).lower() != "models":
            layout.label(text="目录名不是 models：导出路径固定以 models/ 开头", icon='ERROR')
