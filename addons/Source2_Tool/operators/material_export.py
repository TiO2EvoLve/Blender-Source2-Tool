"""Resolve Blender material node trees into s&box .vmat parameters and textures.

Textures are discovered by following links from the Principled BSDF inputs
(not by node labels), so a normal node graph works without renaming nodes.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Optional

import bpy

from . import kv3_text

TEMPLATE_PATH = os.path.join(os.path.dirname(__file__), "templates", "material.vmat")
RESOURCE_PREFIX = "models"
_PREFERRED_FORMATS = {"PNG": ".png", "JPEG": ".jpg", "TGA": ".tga"}

_SEPARATE_CHANNELS = {
    "Red": 0, "Green": 1, "Blue": 2, "Alpha": 3,
    "R": 0, "G": 1, "B": 2, "A": 3,
    "X": 0, "Y": 1, "Z": 2,
}


@dataclass
class Constant:
    value: object


@dataclass
class TextureRef:
    image: bpy.types.Image
    channel: Optional[int] = None  # 0 R, 1 G, 2 B, 3 A; None = use the whole image


# ---------------------------------------------------------------------------
# Node graph traversal
# ---------------------------------------------------------------------------
def _get_input(node, *names):
    for name in names:
        socket = node.inputs.get(name)
        if socket is not None:
            return socket
    return None


def _constant_from_socket(socket):
    value = getattr(socket, "default_value", None)
    if value is None:
        return None
    try:
        return Constant(tuple(value))
    except TypeError:
        return Constant(float(value))


def _trace_node(node, out_socket, channel, seen):
    if node is None:
        return None
    key = (node.name, getattr(out_socket, "name", ""), channel)
    if key in seen:
        return None
    seen.add(key)

    node_type = node.type
    if node_type == "TEX_IMAGE":
        image = getattr(node, "image", None)
        if image is None:
            return None
        if channel is None and out_socket is not None and out_socket.name == "Alpha":
            channel = 3
        return TextureRef(image, channel)

    if node_type == "NORMAL_MAP":
        return _trace_socket(_get_input(node, "Color"), None, seen)

    if node_type in {"SEPARATE_COLOR", "SEPARATE_RGB", "SEPARATE_XYZ"}:
        source_channel = _SEPARATE_CHANNELS.get(getattr(out_socket, "name", ""))
        incoming = _get_input(node, "Color", "Image")
        return _trace_socket(incoming, source_channel if source_channel is not None else channel, seen)

    # Generic pass-through (Mix, Color Ramp, RGB Curves, Bright/Contrast, ...).
    # Prefer linked color/vector inputs, then fall back to any other linked input.
    linked = [socket for socket in node.inputs
              if socket.is_linked and getattr(socket, "enabled", True)]
    preferred = [socket for socket in linked if socket.type in {"RGBA", "VECTOR"}]
    for socket in preferred or linked:
        result = _trace_socket(socket, channel, seen)
        if result is not None:
            return result
    return None


def _trace_socket(socket, channel, seen):
    if socket is None:
        return None
    if not socket.is_linked:
        return _constant_from_socket(socket)
    link = socket.links[0]
    return _trace_node(link.from_node, link.from_socket, channel, seen)


def find_principled(mat):
    """Return the Principled BSDF driving the material output, if any."""
    if mat is None or mat.node_tree is None:
        return None
    nodes = mat.node_tree.nodes
    for node in nodes:
        if node.type == 'OUTPUT_MATERIAL' and getattr(node, "is_active_output", True):
            surface = node.inputs.get("Surface")
            if surface is not None and surface.is_linked:
                source = surface.links[0].from_node
                if source.type == 'BSDF_PRINCIPLED':
                    return source
    for node in nodes:
        if node.type == 'BSDF_PRINCIPLED':
            return node
    return None


# ---------------------------------------------------------------------------
# Texture encoding helpers
# ---------------------------------------------------------------------------
def _warn_color_space(image, label, mat_name, warnings):
    try:
        space = image.colorspace_settings.name
    except Exception:
        return
    if space not in ("Non-Color", "Raw", "Linear Rec.709"):
        warnings.append(
            '材质 "%s": %s 贴图 "%s" 的色彩空间是 %s，数据贴图建议设为 Non-Color'
            % (mat_name, label, image.name, space)
        )


def _pick_format(image):
    fmt = getattr(image, "file_format", "PNG")
    if fmt in _PREFERRED_FORMATS:
        return fmt, _PREFERRED_FORMATS[fmt]
    return "PNG", ".png"


def _save_full_image(image, path, fmt):
    """Save a copy of ``image`` without permanently changing the original datablock."""
    temp = image.copy()
    try:
        temp.filepath_raw = path
        temp.file_format = fmt
        try:
            temp.save()
        except RuntimeError:
            # Some packed/generated images can only be saved from the original datablock.
            old_path, old_format = image.filepath_raw, image.file_format
            try:
                image.filepath_raw = path
                image.file_format = fmt
                image.save()
            finally:
                image.filepath_raw = old_path
                image.file_format = old_format
    finally:
        bpy.data.images.remove(temp)


def _save_channel_as_grayscale(image, path, channel):
    """Write a single channel of ``image`` as a grayscale PNG (e.g. ORM channels)."""
    import numpy as np  # bundled with Blender

    width, height = image.size
    buffer = np.empty(width * height * 4, dtype=np.float32)
    image.pixels.foreach_get(buffer)
    pixels = buffer.reshape((-1, 4))
    gray = pixels[:, channel].copy() if 0 <= channel < 4 else pixels[:, 0].copy()
    output = np.empty_like(pixels)
    output[:, 0] = gray
    output[:, 1] = gray
    output[:, 2] = gray
    output[:, 3] = 1.0

    temp = bpy.data.images.new(name="Source2Tool_channel", width=width, height=height, alpha=False)
    try:
        try:
            temp.colorspace_settings.name = image.colorspace_settings.name
        except Exception:
            pass
        temp.pixels.foreach_set(output.ravel())
        temp.filepath_raw = path
        temp.file_format = "PNG"
        temp.save()
    finally:
        bpy.data.images.remove(temp)


def _save_texture(image, texture_dir, stem, suffix, channel, warnings, mat_name):
    """Save ``image`` into ``texture_dir`` and return the file name, or None."""
    if image is None:
        return None
    try:
        if image.size[0] == 0 or image.size[1] == 0:
            warnings.append('材质 "%s": 贴图 "%s" 没有可读取的像素（文件缺失？），已跳过'
                            % (mat_name, image.name))
            return None
        if channel is not None:
            filename = "%s_%s.png" % (stem, suffix)
            _save_channel_as_grayscale(image, os.path.join(texture_dir, filename), channel)
        else:
            fmt, extension = _pick_format(image)
            filename = "%s_%s%s" % (stem, suffix, extension)
            _save_full_image(image, os.path.join(texture_dir, filename), fmt)
    except Exception as exc:
        warnings.append('材质 "%s": 保存贴图 "%s" 失败: %s' % (mat_name, image.name, exc))
        return None
    return filename


# ---------------------------------------------------------------------------
# vmat building
# ---------------------------------------------------------------------------
def _load_template_layer():
    with open(TEMPLATE_PATH, "r", encoding="utf-8-sig") as handle:
        data = json.load(handle)
    return data["Layer0"]


def _write_vmat(layer, export_dir, stem):
    materials_dir = os.path.join(export_dir, "materials")
    os.makedirs(materials_dir, exist_ok=True)
    text = kv3_text.dumps_vmat({"Layer0": layer})
    with open(os.path.join(materials_dir, stem + ".vmat"), "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def _vec(values):
    return "[" + " ".join("%.6f" % float(v) for v in values) + "]"


def _clamp01(value):
    return max(0.0, min(1.0, float(value)))


def _as_color(value):
    try:
        if len(value) >= 3:
            return tuple(float(v) for v in value[:3])
    except TypeError:
        pass
    return None


def export_material(mat, safe_object_name, export_dir, stem, warnings):
    """Export one material as ``materials/<stem>.vmat`` plus its textures.

    Returns the resource path of the vmat (``models/<object>/materials/<stem>.vmat``).
    """
    layer = _load_template_layer()
    resource_dir = "%s/%s" % (RESOURCE_PREFIX, safe_object_name)
    vmat_resource_path = "%s/materials/%s.vmat" % (resource_dir, stem)

    principled = find_principled(mat)
    if principled is None:
        warnings.append('材质 "%s": 未找到 Principled BSDF 节点，按默认参数导出（未导出贴图）' % mat.name)
        _write_vmat(layer, export_dir, stem)
        return vmat_resource_path

    texture_dir = os.path.join(export_dir, "texture")
    os.makedirs(texture_dir, exist_ok=True)

    def export_texture(source, suffix):
        filename = _save_texture(source.image, texture_dir, stem, suffix, source.channel, warnings, mat.name)
        if filename is None:
            return None
        return "%s/texture/%s" % (resource_dir, filename)

    def unresolved(socket, channel_name):
        if socket is not None and socket.is_linked:
            warnings.append('材质 "%s": 无法从 %s 输入的连接中解析出贴图，已跳过' % (mat.name, channel_name))

    # ---- Base Color ----
    base_socket = _get_input(principled, "Base Color")
    base = _trace_socket(base_socket, None, set()) if base_socket is not None else None
    if isinstance(base, TextureRef):
        path = export_texture(base, "diffuse")
        if path:
            layer["TextureColor"] = path
            layer["g_vColorTint"] = _vec((1.0, 1.0, 1.0, 1.0))
    elif isinstance(base, Constant):
        rgb = _as_color(base.value)
        if rgb is not None:
            layer["g_vColorTint"] = _vec((rgb[0], rgb[1], rgb[2], 1.0))
    else:
        unresolved(base_socket, "Base Color")

    # ---- Normal ----
    normal_socket = _get_input(principled, "Normal")
    normal = _trace_socket(normal_socket, None, set()) if normal_socket is not None else None
    if isinstance(normal, TextureRef):
        path = export_texture(normal, "normal")
        if path:
            layer["TextureNormal"] = path
        _warn_color_space(normal.image, "Normal", mat.name, warnings)
    elif normal is not None:
        pass  # constant normal input, nothing to export
    else:
        unresolved(normal_socket, "Normal")

    # ---- Roughness ----
    rough_socket = _get_input(principled, "Roughness")
    rough = _trace_socket(rough_socket, None, set()) if rough_socket is not None else None
    if isinstance(rough, TextureRef):
        path = export_texture(rough, "roughness")
        if path:
            layer["TextureRoughness"] = path
        _warn_color_space(rough.image, "Roughness", mat.name, warnings)
    elif isinstance(rough, Constant):
        try:
            layer["g_flRoughnessScaleFactor"] = "%.3f" % _clamp01(rough.value)
        except (TypeError, ValueError):
            pass
    else:
        unresolved(rough_socket, "Roughness")

    # ---- Metallic ----
    metal_socket = _get_input(principled, "Metallic")
    metal = _trace_socket(metal_socket, None, set()) if metal_socket is not None else None
    if isinstance(metal, TextureRef):
        path = export_texture(metal, "metalness")
        if path:
            layer["F_METALNESS_TEXTURE"] = "1"
            layer["TextureMetalness"] = path
        _warn_color_space(metal.image, "Metallic", mat.name, warnings)
    elif isinstance(metal, Constant):
        try:
            metal_value = float(metal.value)
        except (TypeError, ValueError):
            metal_value = 0.0
        if metal_value > 0.01:
            warnings.append('材质 "%s": 不支持常量金属度 (%.2f)，请连接金属度贴图；已跳过金属度'
                            % (mat.name, metal_value))
    else:
        unresolved(metal_socket, "Metallic")

    # ---- Alpha / opacity ----
    # NOTE: the complex shader's translucency is not identical to alpha blending;
    # exported values follow the original addon's mapping and should be checked in s&box.
    alpha_socket = _get_input(principled, "Alpha")
    alpha = _trace_socket(alpha_socket, None, set()) if alpha_socket is not None else None
    if isinstance(alpha, TextureRef):
        path = export_texture(alpha, "opacity")
        if path:
            layer["F_TRANSLUCENT"] = "1"
            layer["TextureTranslucency"] = path
    elif isinstance(alpha, Constant):
        try:
            alpha_value = _clamp01(alpha.value)
        except (TypeError, ValueError):
            alpha_value = 1.0
        if alpha_value < 0.999:
            layer["F_TRANSLUCENT"] = "1"
            layer["g_flOpacityScale"] = "%.3f" % alpha_value
    else:
        unresolved(alpha_socket, "Alpha")

    # ---- Emission ----
    emission_socket = _get_input(principled, "Emission Color", "Emission")
    emission = _trace_socket(emission_socket, None, set()) if emission_socket is not None else None
    strength_socket = _get_input(principled, "Emission Strength")
    strength = 1.0  # no strength socket (older Blender): emission is controlled by the colour alone
    if strength_socket is not None:
        if strength_socket.is_linked:
            strength = 1.0
        else:
            try:
                strength = float(strength_socket.default_value)
            except (TypeError, ValueError):
                strength = 1.0
    if isinstance(emission, TextureRef):
        if strength > 0.0:
            path = export_texture(emission, "emission")
            if path:
                layer["F_SELF_ILLUM"] = "1"
                layer["TextureSelfIllumMask"] = path
    elif isinstance(emission, Constant):
        rgb = _as_color(emission.value)
        if rgb is not None and strength > 0.0 and max(rgb) > 0.01:
            warnings.append('材质 "%s": 不支持常量自发光颜色，请给 Emission Color 连接贴图；已跳过自发光'
                            % mat.name)
    else:
        unresolved(emission_socket, "Emission")

    if strength_socket is not None and strength_socket.is_linked:
        warnings.append('材质 "%s": Emission Strength 连接了节点，导出时按 1.0 处理' % mat.name)

    _write_vmat(layer, export_dir, stem)
    return vmat_resource_path
