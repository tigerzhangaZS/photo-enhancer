"""轻量中英文双语支持 (Lightweight zh/en i18n).

用法: 以中文原文作为 key, tr(中文) 在英文模式下返回对应译文, 中文模式或
未收录时原样返回中文, 因此覆盖不全也能安全降级.

Usage: Chinese source text is the key. tr(zh) returns the English string in
English mode; in Chinese mode (or when a key is missing) it returns the
original text, so partial coverage degrades gracefully.
"""
from __future__ import annotations

_lang = "zh"          # "zh" | "en"


def set_lang(lang: str) -> None:
    global _lang
    _lang = "en" if str(lang).lower().startswith("en") else "zh"


def get_lang() -> str:
    return _lang


def toggle_lang() -> str:
    set_lang("zh" if _lang == "en" else "en")
    return _lang


# --------------------------- 词条表 (zh -> en) ---------------------------
_EN: dict[str, str] = {
    # 窗口 / 通用
    "人像照片增强工具": "Portrait Enhancer",
    "错误": "Error",
    "提示": "Notice",
    "完成": "Done",
    "无法加载图片:": "Failed to load image:",
    "已加载:": "Loaded:",
    "处理全分辨率图片中... 请稍候": "Processing full-resolution image... please wait",
    "保存失败": "Save failed",
    "请先打开一张图片": "Please open a photo first",
    "请先打开图片": "Please open a photo first",

    # 顶部工具栏
    "📁  打开图片  (Ctrl+O)": "📁  Open  (Ctrl+O)",
    "↺  重置参数  (R)": "↺  Reset  (R)",
    "效果预设:": "Presets:",
    "🌿 自然": "🌿 Natural",
    "⭐ 标准": "⭐ Standard",
    "💎 精修": "💎 Retouch",
    "💾  导出照片  (Ctrl+S)": "💾  Export  (Ctrl+S)",
    "🎨  一键多底色": "🎨  Multi-BG",
    "📚  批量处理": "📚  Batch",

    # 预览工具栏
    "  📷 预览  ": "  📷 Preview  ",
    "裁剪:": "Crop:",
    "全图+框": "Full+Box",
    "仅裁剪": "Cropped",
    "⧉ 单图": "⧉ Single",
    "⧉ 并排": "⧉ Split",
    "A/B 翻转": "A/B Flip",
    "👁 按住对比": "👁 Hold to Compare",
    "💡 滚轮缩放·拖动平移·双击复位": "💡 Wheel=zoom · Drag=pan · Dbl-click=reset",
    "适应": "Fit",
    "原图": "Original",
    "增强后": "Enhanced",

    # 侧栏分区
    "  📋 步骤 1  证件标准  ": "  📋 Step 1  ID Standard  ",
    "  🎨 步骤 2  背景颜色 (一键替换)  ": "  🎨 Step 2  Background (one-click)  ",
    "🔄 重新抠图": "🔄 Re-cutout",
    "引擎:": "Engine:",
    "  💎 步骤 3  美颜参数  ": "  💎 Step 3  Beauty  ",
    "  🎯 画质参数  ": "  🎯 Quality  ",
    "  📦 输出选项  ": "  📦 Output  ",
    "导出为透明背景 PNG (抠出人像, 背景透明)": "Export transparent PNG (cut out subject)",
    "实时预览 (Space 切换)": "Live Preview (Space)",
    "刷新 (F5)": "Refresh (F5)",

    # 参数标签
    "肌肤平滑度": "Skin Smooth",
    "肤色提亮": "Brighten",
    "暖色调": "Warmth",
    "去红血丝": "De-redness",
    "去噪强度": "Denoise",
    "锐化强度": "Sharpen",
    "对比度": "Contrast",
    "JPG 质量": "JPG Quality",

    # 状态栏 / 提示
    "✨ 准备就绪  ·  按 Ctrl+O 或点 📁 打开图片开始":
        "✨ Ready  ·  Press Ctrl+O or click 📁 to open a photo",
    "点击  📁 打开图片  /  按 Ctrl+O  /  直接拖入图片或文件夹":
        "Click 📁 Open / Press Ctrl+O / Drag an image or folder here",
    "支持 JPG / PNG / WEBP / TIFF / BMP": "Supports JPG / PNG / WEBP / TIFF / BMP",
    "选择图片": "Choose an image",
    "图片": "Images",
    "所有文件": "All files",
    "保存为": "Save as",
    "JPG 图片": "JPG image",
    "PNG 图片 (透明)": "PNG image (transparent)",
    "PNG 图片 (无损)": "PNG image (lossless)",

    # 导出流水线
    "对原图全分辨率重新抠图 (rembg AI matting)...":
        "Re-cutting at full resolution (rembg AI matting)...",
    "应用增强效果 (去噪/磨皮/锐化)...":
        "Applying enhancements (denoise / smooth / sharpen)...",
    "按证件标准裁剪...": "Cropping to ID standard...",
    "编码为无损 PNG...": "Encoding lossless PNG...",
    "编码为高质量 JPG...": "Encoding high-quality JPG...",

    # 保存完成
    "JPG质量": "JPG quality",
    "已保存 (有警告)": "Saved (with warnings)",
    "✅ 已保存:": "✅ Saved:",
    "已保存:": "Saved:",

    # 多底色
    "选择多底色输出文件夹": "Choose output folder for multi-background export",
    "正在生成": "Generating",
    "多底色导出完成": "Multi-BG export done",
    "已生成图片到:": "Generated images →",
    "多底色导出失败": "Multi-background export failed",

    # 批量
    "选择要批量处理的文件夹": "Choose a folder to batch process",
    "文件夹中没有图片:": "No images in folder:",
    "批量处理": "Batch Process",
    "准备...": "Preparing...",
    "❌ 取消": "❌ Cancel",
    "📂 打开输出文件夹": "📂 Open Output Folder",
    "正在取消... (当前图处理完后停止)": "Cancelling... (stops after current image)",
    "❌ 关闭": "❌ Close",
    "✕ 关闭": "✕ Close",
    "读取中": "Reading",
    "AI 抠图中": "AI cutout",
    "增强 + 编码": "Enhance + encode",
    "(已取消)": "(Cancelled)",
    "(完成)": "(Done)",
    "标准:": "Standard:",
    "底色:": "Background:",
    "输出:": "Output:",
    "共": "Total",
    "张": "photos",
    "成功": "OK",
    "失败": "Failed",

    # 撤销/重做/抠图 状态
    "已经是最早状态, 无法再撤销": "Already at the earliest state; nothing to undo",
    "已经是最新状态, 无法重做": "Already at the latest state; nothing to redo",
    "↶ 已撤销": "↶ Undone",
    "↷ 已重做": "↷ Redone",
    "A/B 翻转仅在单图模式可用 (点「⧉ 单图」切换)":
        "A/B flip works only in single view (click ⧉ Single to switch)",
    "AI 抠图": "AI matting",
    "正在计算抠图蒙版": "Computing cutout mask",
    "请稍候": "please wait",
    "✅ 蒙版已生成, 现在可以一键换底色":
        "✅ Mask ready — you can now change the background",
    "蒙版已过期 (用户已切换图片), 已丢弃": "Mask outdated (image changed) — discarded",
    "抠图失败": "Cutout failed",
    "蒙版生成失败": "Mask generation failed",

    # 渲染标签
    "🅰 原图": "🅰 Original",
    "单图模式 · 显示【原图 A】 · 点「⇄ A/B」切换":
        "Single view · showing Original (A) · click ⇄ A/B",
    "裁剪后": "Cropped",
    "增强后  绿框=裁剪范围 →": "Enhanced  green box = crop area →",
    "绿框=裁剪范围 →": "green box = crop area →",
    "🔍 对比中 (松开恢复)": "🔍 Comparing (release to restore)",
    "预览": "preview",
    "标准": "Standard",
    "背景": "Background",
    "背景:": "BG:",
    "无裁剪": "No crop",

    # 菜单
    "文件(F)": "File",
    "打开图片…": "Open Image…",
    "导出照片…": "Export Photo…",
    "一键多底色…": "Multi-background…",
    "批量处理…": "Batch Process…",
    "退出": "Exit",
    "编辑(E)": "Edit",
    "撤销": "Undo",
    "重做": "Redo",
    "重置参数": "Reset Params",
    "效果预设": "Presets",
    "视图(V)": "View",
    "并排 / 单图切换": "Split / Single Toggle",
    "A/B 翻转 (单图模式)": "A/B Flip (single view)",
    "放大": "Zoom In",
    "缩小": "Zoom Out",
    "适应窗口": "Fit Window",
    "刷新预览": "Refresh Preview",
    "帮助(H)": "Help",
    "快捷键说明": "Shortcuts",
    "关于": "About",
    "🌐 语言 / Language": "🌐 语言 / Language",
    "中文": "中文",
    "English": "English",
    "关于 人像照片增强工具": "About Portrait Enhancer",
    "rembg AI 抠图": "rembg AI matting",
    "GrabCut 抠图": "GrabCut",

    # 证件标准 - 分类
    "通用": "General",
    "中国": "China",
    "美洲": "Americas",
    "欧洲": "Europe",
    "亚洲": "Asia",
    "大洋洲": "Oceania",
    "国际组织": "International",
    "社交平台": "Social",

    # 证件标准 - 名称
    "🚫 不裁剪 (保持原图比例)": "🚫 No crop (keep original ratio)",
    "🇨🇳 中国身份证": "🇨🇳 China ID Card",
    "🇨🇳 中国护照/签证": "🇨🇳 China Passport/Visa",
    "🇨🇳 中国一寸照": "🇨🇳 China 1-inch",
    "🇨🇳 中国二寸照": "🇨🇳 China 2-inch",
    "🇨🇳 小二寸 (签证常用)": "🇨🇳 Small 2-inch (visa)",
    "🇺🇸 美国护照/签证 (DS-160)": "🇺🇸 US Passport/Visa (DS-160)",
    "🇨🇦 加拿大护照": "🇨🇦 Canada Passport",
    "🇬🇧 英国护照": "🇬🇧 UK Passport",
    "🇪🇺 申根签证 (欧盟通用)": "🇪🇺 Schengen Visa (EU)",
    "🇩🇪 德国护照": "🇩🇪 Germany Passport",
    "🇯🇵 日本护照": "🇯🇵 Japan Passport",
    "🇰🇷 韩国护照": "🇰🇷 Korea Passport",
    "🇮🇳 印度护照": "🇮🇳 India Passport",
    "🇭🇰 香港特区护照": "🇭🇰 Hong Kong SAR Passport",
    "🇸🇬 新加坡护照": "🇸🇬 Singapore Passport",
    "🇦🇺 澳大利亚护照": "🇦🇺 Australia Passport",
    "🌏 APEC 商务旅行卡 (ABTC)": "🌏 APEC Business Travel Card (ABTC)",
    "🌐 ICAO 国际标准 (电子护照)": "🌐 ICAO Standard (e-Passport)",
    "💼 LinkedIn 头像": "💼 LinkedIn Avatar",
    "💬 微信头像": "💬 WeChat Avatar",

    # 证件标准 - 规格说明 (notes)
    "不调整尺寸,直接输出增强后的图": "No resizing — output the enhanced image directly",
    "26×32 mm @350DPI · 白底 · JPG ≤ 30 KB": "26×32 mm @350DPI · white bg · JPG ≤ 30 KB",
    "33×48 mm · 白底 · 头部 28-33 mm · JPG 30-200 KB":
        "33×48 mm · white bg · head 28-33 mm · JPG 30-200 KB",
    "25×35 mm · 可选白/蓝/红底": "25×35 mm · white/blue/red bg",
    "35×49 mm · 可选白/蓝/红底": "35×49 mm · white/blue/red bg",
    "35×45 mm · 多种签证通用尺寸": "35×45 mm · common visa size",
    "2×2 inch (600×600) · 白底 · 头部 25-35 mm · JPG 54-240 KB":
        "2×2 inch (600×600) · white bg · head 25-35 mm · JPG 54-240 KB",
    "50×70 mm · 白底 · 脸部 31-36 mm": "50×70 mm · white bg · face 31-36 mm",
    "35×45 mm · 浅灰/奶白底 · 头部 29-34 mm":
        "35×45 mm · light gray/cream bg · head 29-34 mm",
    "35×45 mm · 浅灰/白底 · 头部 32-36 mm":
        "35×45 mm · light gray/white bg · head 32-36 mm",
    "35×45 mm · 浅灰底 · 生物特征照": "35×45 mm · light gray bg · biometric photo",
    "35×45 mm · 白/淡蓝底 · 头部 32-36 mm":
        "35×45 mm · white/light blue bg · head 32-36 mm",
    "35×45 mm · 白底": "35×45 mm · white bg",
    "51×51 mm · 白底": "51×51 mm · white bg",
    "40×50 mm · 白底": "40×50 mm · white bg",
    "35×45 mm · 白底 · JPG ≤ 60 KB": "35×45 mm · white bg · JPG ≤ 60 KB",
    "35×45 mm · 白底 · 正面照 · 商务着装":
        "35×45 mm · white bg · front-facing · business attire",
    "ICAO 9303 · 35×45 mm · 白底 · 头部 32-36 mm":
        "ICAO 9303 · 35×45 mm · white bg · head 32-36 mm",
    "400×400 px · 方形 · 建议头部占 60%": "400×400 px · square · head ~60%",
    "640×640 px · 方形": "640×640 px · square",

    # 背景预设标签
    "🚫 原图": "🚫 Original BG",
    "⚪ 纯白": "⚪ White",
    "🔵 证件蓝": "🔵 Photo Blue",
    "🔴 证件红": "🔴 Photo Red",
    "▫ 浅灰": "▫ Light Gray",
    "🟦 淡蓝": "🟦 Light Blue",
    "🌈 蓝渐变": "🌈 Blue Gradient",
}


def tr(s: str) -> str:
    """翻译一个中文原文. 未收录或中文模式时原样返回."""
    if _lang == "zh" or s is None:
        return s
    return _EN.get(s, s)


# --------------------------- 长文本对话框 ---------------------------
_SHORTCUTS = {
    "zh": (
        "文件\n"
        "  Ctrl+O   打开图片\n"
        "  Ctrl+S   导出照片\n\n"
        "编辑\n"
        "  Ctrl+Z   撤销\n"
        "  Ctrl+Y   重做\n"
        "  R        重置参数\n\n"
        "视图\n"
        "  滚轮      缩放预览 (以光标为中心)\n"
        "  拖动      平移预览\n"
        "  双击      复位缩放 (适应窗口)\n"
        "  Ctrl+0   适应窗口\n"
        "  B / 右键  单图模式下 A/B 翻转\n"
        "  Space    切换实时预览\n"
        "  F5       手动刷新\n\n"
        "对比\n"
        "  按住「👁 按住对比」按钮查看原图\n\n"
        "参数\n"
        "  双击参数名 → 复位该项\n"
        "  数值框可直接输入 / 滚轮微调"
    ),
    "en": (
        "File\n"
        "  Ctrl+O   Open image\n"
        "  Ctrl+S   Export photo\n\n"
        "Edit\n"
        "  Ctrl+Z   Undo\n"
        "  Ctrl+Y   Redo\n"
        "  R        Reset params\n\n"
        "View\n"
        "  Wheel    Zoom preview (centered on cursor)\n"
        "  Drag     Pan preview\n"
        "  Dbl-clk  Reset zoom (fit window)\n"
        "  Ctrl+0   Fit window\n"
        "  B / R-click  A/B flip in single view\n"
        "  Space    Toggle live preview\n"
        "  F5       Manual refresh\n\n"
        "Compare\n"
        "  Hold the 「👁 Hold to Compare」 button to view the original\n\n"
        "Params\n"
        "  Double-click a param name → reset it\n"
        "  Type directly in the number box / wheel to fine-tune"
    ),
}

_ABOUT = {
    "zh": (
        "人像照片增强工具\n\n"
        "• 实时预览 · 撤销重做 · 缩放平移\n"
        "• 证件标准裁剪 · 一键换底色 · 批量处理\n"
        "• 导出 JPG / PNG (支持透明底)\n\n"
        "当前抠图引擎: {engine}\n"
        "配置文件: {cfg}"
    ),
    "en": (
        "Portrait Enhancer\n\n"
        "• Live preview · Undo/redo · Zoom & pan\n"
        "• ID-standard crop · One-click background · Batch\n"
        "• Export JPG / PNG (transparent supported)\n\n"
        "Cutout engine: {engine}\n"
        "Config file: {cfg}"
    ),
}


def shortcuts_text() -> str:
    return _SHORTCUTS[_lang]


def about_text(engine: str, cfg: str) -> str:
    return _ABOUT[_lang].format(engine=engine, cfg=cfg)
