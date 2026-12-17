"""
背景抠图 + 一键换底色

策略:
  1. 优先用 rembg (AI 抠图, 最准确, 需要 pip install rembg)
  2. fallback 到 OpenCV GrabCut + 人脸位置自动初始化 (无需额外依赖)

蒙版是 0~1 浮点单通道, 1=前景(人), 0=背景
"""
from __future__ import annotations

import threading

import numpy as np
import cv2

# 复用 standards 里的人脸检测
import standards as S


# rembg 可选 (更准但需要 ~170MB 模型)
_rembg_available = False
_rembg_session = None
_rembg_lock = threading.Lock()
try:
    from rembg import remove as _rembg_remove, new_session as _rembg_new_session
    _rembg_available = True
except Exception:
    pass


# 颜色定义 (BGR) + 标签 + 显示色 (RGB hex)
# 渐变类背景额外带 gradient_top / gradient_bot (BGR), 让 UI 显示颜色和实际渲染一致
BG_PRESETS = {
    "original":   {"bgr": None,            "label": "🚫 原图",      "hex": "#777777"},
    "white":      {"bgr": (255, 255, 255), "label": "⚪ 纯白",      "hex": "#ffffff"},
    "blue":       {"bgr": (219, 132, 67),  "label": "🔵 证件蓝",    "hex": "#4384db"},
    "red":        {"bgr": (44, 44, 220),   "label": "🔴 证件红",    "hex": "#dc2c2c"},
    "light_gray": {"bgr": (235, 235, 235), "label": "▫ 浅灰",       "hex": "#ebebeb"},
    "light_blue": {"bgr": (240, 220, 200), "label": "🟦 淡蓝",      "hex": "#c8dcf0"},
    "gradient_blue": {
        "bgr": "gradient",
        "gradient_top": (180, 130, 80),   # 顶部深蓝 BGR
        "gradient_bot": (240, 210, 180),  # 底部浅蓝 BGR
        "label": "🌈 蓝渐变",
        "hex": "#6ba8d6",
    },
}


def is_rembg_available() -> bool:
    return _rembg_available


def _get_rembg_session():
    global _rembg_session
    if _rembg_session is None and _rembg_available:
        with _rembg_lock:
            # double-check 防止多线程同时进入
            if _rembg_session is None:
                # u2net_human_seg 专为人像优化, 比通用 u2net 更准
                _rembg_session = _rembg_new_session("u2net_human_seg")
    return _rembg_session


# --------------------------- 蒙版计算 ---------------------------

def compute_mask_rembg(bgr: np.ndarray, alpha_matting: bool = True) -> np.ndarray | None:
    """
    AI 抠图. 返回 0~1 浮点蒙版.

    alpha_matting=True 时启用 FBA matting 后处理, 边缘会有半透明过渡 (头发丝、毛衣边
    更自然), 但慢 2-3 倍.
    """
    if not _rembg_available:
        return None
    from PIL import Image as _PIL
    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    pil = _PIL.fromarray(rgb)
    session = _get_rembg_session()
    kwargs = {"session": session}
    if alpha_matting:
        kwargs.update({
            "alpha_matting": True,
            "alpha_matting_foreground_threshold": 240,
            "alpha_matting_background_threshold": 15,
            "alpha_matting_erode_size": 10,
        })
    out = _rembg_remove(pil, **kwargs)  # RGBA
    return np.array(out)[..., 3].astype(np.float32) / 255.0


def compute_mask_grabcut(bgr: np.ndarray, iters: int = 3) -> np.ndarray:
    """
    GrabCut 抠图 - 两步法 (避免把衣服扣掉).

    步骤:
      1. 第一遍: 用足够大的 RECT 初始化, 包含整个人 (头到底, 含肩膀)
      2. 第二遍: 强化头部 + 躯干中心为"确定前景", 再迭代一次
      3. 后处理: 形态学闭运算填补衣服中的洞 + 保留最大连通区域
    """
    h, w = bgr.shape[:2]
    mask = np.zeros((h, w), dtype=np.uint8)

    face = S.detect_face(bgr)
    if face is not None:
        fx, fy, fw, fh = face
        face_cx = fx + fw // 2
        face_cy = fy + fh // 2
        # 大矩形: 包含整个人
        # 头顶到图底; 左右 ±2*fw (覆盖肩膀)
        rect_x = max(2, fx - int(fw * 1.5))
        rect_y = max(2, fy - int(fh * 0.75))
        rect_w = min(w - rect_x - 2, int(fw * 4.0))
        rect_h = h - rect_y - 2
    else:
        face_cx, face_cy, fw, fh = w // 2, h // 3, w // 5, w // 5
        rect_x, rect_y = w // 12, h // 12
        rect_w = w - 2 * rect_x
        rect_h = h - 2 * rect_y

    # 边界安全
    rect_w = max(10, min(rect_w, w - rect_x - 2))
    rect_h = max(10, min(rect_h, h - rect_y - 2))

    bgd_model = np.zeros((1, 65), np.float64)
    fgd_model = np.zeros((1, 65), np.float64)

    # ===== 第 1 遍: RECT 模式 =====
    try:
        cv2.grabCut(
            bgr, mask, (int(rect_x), int(rect_y), int(rect_w), int(rect_h)),
            bgd_model, fgd_model, iters, cv2.GC_INIT_WITH_RECT,
        )
    except cv2.error:
        return np.ones((h, w), dtype=np.float32)

    # ===== 第 2 遍: 强化确定前景区域, 再迭代 =====
    if face is not None:
        # 头部椭圆 → GC_FGD
        cv2.ellipse(
            mask, (face_cx, face_cy),
            (int(fw * 0.42), int(fh * 0.55)),
            0, 0, 360, int(cv2.GC_FGD), -1,
        )
        # 颈部 + 躯干中心 (从下巴到图底) → GC_FGD
        chin_y = fy + fh
        torso_half = int(fw * 0.45)
        cv2.rectangle(
            mask,
            (max(0, face_cx - torso_half), max(0, chin_y - int(fh * 0.1))),
            (min(w, face_cx + torso_half), h),
            int(cv2.GC_FGD), -1,
        )
        try:
            cv2.grabCut(bgr, mask, None, bgd_model, fgd_model, 2, cv2.GC_INIT_WITH_MASK)
        except cv2.error:
            pass

    fg = np.where((mask == cv2.GC_FGD) | (mask == cv2.GC_PR_FGD), 1, 0).astype(np.uint8)

    # ===== 后处理 =====
    # 形态学闭运算 (填补衣服上的小洞, 例如纽扣/Logo 处)
    kernel_close = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11))
    fg = cv2.morphologyEx(fg, cv2.MORPH_CLOSE, kernel_close)
    # 开运算 (去掉背景上的小斑点)
    kernel_open = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    fg = cv2.morphologyEx(fg, cv2.MORPH_OPEN, kernel_open)

    # 保留最大连通区域 + 必须与人脸重叠或面积 >= 主区域 15% (兼顾配饰, 避免误保留椅背等大块)
    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(fg, 8)
    if num_labels > 1:
        sizes = stats[1:, cv2.CC_STAT_AREA]
        largest = 1 + int(np.argmax(sizes))
        max_area = sizes[largest - 1]
        face_bbox = face  # 上面拿到的 (fx, fy, fw, fh) 或 None
        keep_labels = [largest]
        for i in range(1, num_labels):
            if i == largest:
                continue
            area = stats[i, cv2.CC_STAT_AREA]
            if area < max(max_area * 0.15, 300):
                continue
            # 若人脸已知, 只保留与人脸框相交的小区域 (避免椅背/书架被当作前景)
            if face_bbox is not None:
                fx, fy, fw, fh = face_bbox
                x, y, w_, h_ = (stats[i, cv2.CC_STAT_LEFT], stats[i, cv2.CC_STAT_TOP],
                                stats[i, cv2.CC_STAT_WIDTH], stats[i, cv2.CC_STAT_HEIGHT])
                intersects = not (x + w_ < fx or x > fx + fw or y + h_ < fy or y > fy + fh)
                if not intersects:
                    continue
            keep_labels.append(i)
        fg = np.isin(labels, keep_labels).astype(np.uint8)

    # 软化边缘
    fg_f = fg.astype(np.float32)
    fg_f = cv2.GaussianBlur(fg_f, (7, 7), 0)
    return fg_f


def compute_mask(bgr: np.ndarray, prefer_rembg: bool = True) -> np.ndarray:
    """优先 rembg, 失败/不可用 fallback 到 GrabCut."""
    if prefer_rembg and _rembg_available:
        try:
            return compute_mask_rembg(bgr)
        except Exception:
            pass
    return compute_mask_grabcut(bgr)


# --------------------------- 应用背景 ---------------------------

def _make_background(shape, preset: dict) -> np.ndarray:
    """生成纯色或渐变背景, 形状与原图一致 (h, w, 3) BGR.

    preset: BG_PRESETS 中的某一项. bgr=="gradient" 时使用 gradient_top/gradient_bot.
    """
    h, w = shape[:2]
    bgr_field = preset["bgr"]
    if bgr_field == "gradient":
        top_color = preset.get("gradient_top", (180, 130, 80))
        bot_color = preset.get("gradient_bot", (240, 210, 180))
        top = np.array(top_color, dtype=np.float32)
        bot = np.array(bot_color, dtype=np.float32)
        ratio = np.linspace(0, 1, h, dtype=np.float32)[:, None, None]
        bg = top[None, None, :] * (1 - ratio) + bot[None, None, :] * ratio
        bg = np.broadcast_to(bg, (h, w, 3)).astype(np.uint8)
        return bg.copy()
    color = tuple(bgr_field)
    return np.full((h, w, 3), color, dtype=np.uint8)


def _estimate_original_background_color(bgr: np.ndarray, mask: np.ndarray) -> np.ndarray | None:
    """估算原图的背景色 (取蒙版几乎为0的区域的中位数).

    紧凑人像截图中, 真正的"背景"像素可能只有 1-2%; 此时容易采到头发/暗影,
    导致 decontamination 时把"非背景"当背景脱色, 反而产生异常颜色. 加两道保护:
      - 至少需要 200 个背景像素
      - 至少占整图 3% (低于 3% 视为不可靠, 返回 None 跳过 decontamination)
    """
    bg_pixels = bgr[mask < 0.05]
    if len(bg_pixels) < 200:
        return None
    total = bgr.shape[0] * bgr.shape[1]
    bg_ratio = len(bg_pixels) / total
    if bg_ratio < 0.03:
        return None
    return np.median(bg_pixels.astype(np.float32), axis=0)


def _decontaminate_edges(bgr: np.ndarray, mask: np.ndarray, orig_bg: np.ndarray) -> np.ndarray:
    """
    Color decontamination: 在边缘半透明区域 (0 < alpha < 1) 反解出纯前景色.

    模型: observed = alpha * fg + (1 - alpha) * orig_bg
       =>  fg = (observed - (1 - alpha) * orig_bg) / alpha

    防止换底色后边缘出现"原背景色描边"(常见的抠图痕迹).
    阈值 0.15 是经验值: 太低会在 alpha~0.1 处产生彩色 halo, 太高会损失头发细节.
    """
    threshold = 0.15
    alpha = mask[..., None].astype(np.float32)
    safe_alpha = np.maximum(alpha, threshold)
    fg_est = (bgr.astype(np.float32) - (1 - alpha) * orig_bg.reshape(1, 1, 3)) / safe_alpha
    fg_est = np.clip(fg_est, 0, 255)
    # 只替换"明确边缘"区域 (threshold ~ 0.98) 的像素
    edge = ((mask > threshold) & (mask < 0.98))[..., None]
    return np.where(edge, fg_est, bgr.astype(np.float32))


def replace_background(bgr: np.ndarray, mask: np.ndarray, bg_key: str) -> np.ndarray:
    """根据蒙版替换背景为指定预设颜色.

    自动 color decontamination 去除边缘的原背景色残留.
    """
    if bg_key == "original" or bg_key not in BG_PRESETS:
        return bgr
    preset = BG_PRESETS[bg_key]
    if preset["bgr"] is None:
        return bgr

    # 蒙版可能因 resize 与图像尺寸略有出入, 强制对齐
    if mask.shape[:2] != bgr.shape[:2]:
        mask = cv2.resize(mask, (bgr.shape[1], bgr.shape[0]), interpolation=cv2.INTER_LINEAR)

    # 1. 估算原背景色 (用于去污)
    orig_bg = _estimate_original_background_color(bgr, mask)

    # 2. 边缘颜色脱污 (消除原背景色残留)
    if orig_bg is not None:
        bgr_clean = _decontaminate_edges(bgr, mask, orig_bg)
    else:
        bgr_clean = bgr.astype(np.float32)

    # 3. 合成新背景
    new_bg = _make_background(bgr.shape, preset).astype(np.float32)
    m3 = cv2.merge([mask, mask, mask])
    out = bgr_clean * m3 + new_bg * (1 - m3)
    return np.clip(out, 0, 255).astype(np.uint8)


def upscale_mask(mask_small: np.ndarray, target_shape) -> np.ndarray:
    """把小图蒙版上采样到原图尺寸 (用于保存时复用预览的蒙版, 避免重算 GrabCut)."""
    h, w = target_shape[:2]
    up = cv2.resize(mask_small, (w, h), interpolation=cv2.INTER_LINEAR)
    # 重新平滑边缘
    return cv2.GaussianBlur(up, (5, 5), 0)
