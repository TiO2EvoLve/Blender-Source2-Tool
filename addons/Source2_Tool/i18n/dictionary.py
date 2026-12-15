from common.i18n.dictionary import preprocess_dictionary

dictionary = {
    "zh_CN": {
        ("*", "Source 2 Tools"): "Source 2 工具",
        ("*", "Export"): "导出",
        ("*", "Other Tools"): "其他工具",
        ("*", "Output Folder"): "导出目录",
        ("*", "Selected meshes: %d"): "已选网格: %d",
        ("Operator", "Change Language"): "切换语言",
        ("Operator", "Convert to Hammer Units"): "转换为 Hammer 单位",
        ("Operator", "Add Outline"): "添加描边",
        ("Operator", "Export Model"): "导出模型",
        ("Operator", "Thickness"): "厚度",
        ("Operator", "Outline Color"): "描边颜色",
    }
}

dictionary = preprocess_dictionary(dictionary)

dictionary["zh_HANS"] = dictionary["zh_CN"]
