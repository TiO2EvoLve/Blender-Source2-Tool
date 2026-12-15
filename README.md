# Blender Source2 Tool

Blender → s&box（Source 2）一键导出工具。选中的网格会导出为 FBX、贴图、`.vmat` 与 `.vmdl`，并生成可直接放进 s&box 内容目录的资源路径引用。

> 本仓库使用 BlenderAddonPackageTool 模板管理：`addons/Source2_Tool` 才是插件本体，`common/` 是模板框架。请通过 `python test.py` / `python release.py Source2_Tool` 进行测试与打包，不要把 `addons/Source2_Tool` 文件夹单独拷进 Blender（它依赖同级的 `common/` 以及框架打包时的导入重写）。

## 使用方法

1. 在 3D 视图侧栏的 **Source 2 → 导出** 面板（或插件偏好设置）中，把「导出目录」设为 s&box 内容根目录下的 `models` 文件夹，例如 `.../content/models`。
2. 选中一个或多个**网格**物体（非网格物体会被忽略）。
3. 点击 **导出模型**。每个物体输出到 `models/<物体名>/`：

```
models/<object>/
├── <object>.fbx        # 模型本体（保留现有修改器，X 前 / Z 上）
├── <object>.vmdl       # 模型文档：引用 FBX 与各材质 vmat
├── materials/
│   └── <material>.vmat # 每个材质一个
└── texture/
    ├── <material>_diffuse.png
    ├── <material>_normal.png
    ├── <material>_roughness.png
    ├── <material>_metalness.png
    ├── <material>_opacity.png
    └── <material>_emission.png
```

- 路径中的物体名/材质名会被转为小写，并把空格、中文等替换为 `_`；重名时自动追加 `_2`。
- 导出根目录必须对应资源系统的 `models/` 目录，vmat/vmdl 内的路径固定以 `models/` 开头。
- 每个物体独立导出，某个物体失败不会中断其余物体；警告与失败会汇总显示在 Blender 的状态提示里。
- 导出不会改变你原来贴图数据块的路径，也不会改变当前的物体选择。

## 材质支持

通过 **Principled BSDF** 的输入连线自动识别贴图，不再要求手动给节点改名字（旧版按节点 `label` 识别的方式已移除）。

| 通道 | 支持情况 | 备注 |
|---|---|---|
| 基础色 Base Color | ✅ | 连接贴图 → `TextureColor`；纯色 → `g_vColorTint` |
| 法线 Normal | ✅ | 可直接连贴图，或经 Normal Map 节点；写入 `TextureNormal` |
| 粗糙度 Roughness | ✅ | 贴图 → `TextureRoughness`；纯数值 → `g_flRoughnessScaleFactor` |
| 金属度 Metallic | ⚠️ | 支持贴图 → `TextureMetalness` + `F_METALNESS_TEXTURE`；纯数值金属度不支持 |
| 不透明度 Alpha | ✅ | 贴图 → `TextureTranslucency` + `F_TRANSLUCENT`；数值 < 1 → `g_flOpacityScale` |
| 自发光 Emission | ⚠️ | 贴图 → `TextureSelfIllumMask` + `F_SELF_ILLUM=1`（Emission Strength > 0 时）；纯颜色自发光不支持 |
| AO | ❌ | 未导出 |

- 连线回溯支持直接连接，以及穿过 `Normal Map`、`Separate Color / Separate RGB`（会按所选输出通道导出一张灰度 PNG）、`Mix`、`Color Ramp`、`RGB Curves` 等节点：在节点的着色输入里找到的第一张图片即为来源。非常复杂的混合（多张贴图权重混合）仍会退化为“取第一张图”，并在需要时给出警告。
- 若使用打包的 ORM 贴图（如 R=AO、G=Roughness、B=Metallic），经由 `Separate Color` 分别连到 Roughness / Metallic 时会各自拆分导出正确的通道。
- 法线/粗糙度/金属度贴图的色彩空间若不是 Non-Color，导出时会给出警告，但不会替你修改原图。
- 原贴图是 PNG/JPEG/TGA 时尽量保留原格式（JPEG 不会被强行转成 PNG）；按通道拆分时统一输出 PNG。
- 没有任何可识别贴图的材质会得到一份使用 `materials/default/*.tga` 默认贴图的合法 vmat，不再残留示例路径。
- s&box complex shader 的 `F_TRANSLUCENT` / `TextureTranslucency` 与 Blender 的 Alpha 并不完全等价，透明效果请以 s&box 内实际编译结果为准。

## 其他工具

- **添加描边**：为所有选中的网格添加/更新 Solidify 描边修改器与背面剔除的描边材质（默认黑色，可调厚度与颜色）。重复点击不会叠加；自动兼容已有多个材质槽的物体。生成的是普通 Solidify 修改器与材质，导出 FBX 时会随修改器一起烘焙。
- **转换为 Hammer 单位**：把选中网格的几何尺寸按 `1 m = 39.37` Hammer 单位缩小并烘焙进网格数据（物体原点位置不变）。已转换过的对象会被跳过，避免重复点击反复缩小。
- **切换语言**：在简体中文与英文界面间切换（使用 `zh_HANS`，不会自动保存用户偏好）。

## 已知限制

- 仅导出静态网格：不支持骨骼、蒙皮、动画；vmdl 模板固定为 `static_prop_model` / `prop_static`。
- 不自动生成碰撞体（vmdl 中没有 `PhysicsShapeList`）。
- 同一材质被多个对象使用时，每个对象目录下仍会各自导出一份；暂未做跨对象去重/增量导出。
- 不支持置换贴图（Source 2 不使用）。
- 导出根目录固定按 `models/` 资源前缀生成，不能直接选 `content/` 根目录。

## 依赖

不依赖任何第三方 Python 库。原先的 `keyvalues3` 已移除，`.vmdl` 使用插件内置的纯文本 KV3 读写器（`operators/kv3_text.py`）；`.vmat` 使用简单的 KeyValues 文本写出器。

## 更新说明（0.1.0）

- 移除 `keyvalues3` 依赖，修复在没有安装该库的 Blender 中插件加载失败的问题。
- 重写材质导出：按 Principled BSDF 连线识别贴图，支持 ORM 通道拆分、纯色 tint / 粗糙度、自发光 flag；贴图保存不再改动原始 Image 数据块；输出目录自动创建；模板默认路径修正。
- 重写导出流程：跳过空材质槽、材质/物体文件名清理去重、vmdl 重映射去重、逐物体错误隔离与进度条、保留用户选择、导出后恢复。
- 描边：不再依赖本地化的修改器名，修复无材质槽时的越界，默认黑色可调，支持多选与幂等。
- 单位换算：作用于全部选中网格并烘焙进网格数据，可幂等。
- 语言切换改用 `zh_HANS` 并去掉 `save_userpref()` 副作用。
- 更新 `bl_info` 与扩展清单的元数据、翻译与界面文案。
