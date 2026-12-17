"""
全球主要国家/地区证件照标准 + 智能裁剪算法

像素值按各标准实际 DPI 计算 (mm × DPI / 25.4)
"""
from __future__ import annotations

import io
import threading
from dataclasses import dataclass, field
from typing import Optional

import cv2
import numpy as np
from PIL import Image


# --------------------------- 标准定义 ---------------------------
# 字段说明:
#   size_mm: 物理尺寸 (宽, 高) mm
#   size_px: 像素尺寸 (宽, 高) - 已按 dpi 预算好
#   bg: 背景色推荐 ("white" / "light_gray" / "blue" / "red")
#   head_mm: 头部高度允许范围 (min, max) mm - None 表示未规定
#   max_kb: 文件大小上限 KB
#   notes: 显示给用户的简要规格说明

STANDARDS: dict[str, dict] = {
    "none": {
        "name": "🚫 不裁剪 (保持原图比例)",
        "category": "通用",
        "size_mm": None, "size_px": None, "dpi": 300,
        "bg": None, "head_mm": (None, None), "max_kb": None,
        "notes": "不调整尺寸,直接输出增强后的图",
    },
    # ----- 中国 -----
    "cn_id": {
        "name": "🇨🇳 中国身份证",
        "category": "中国",
        "size_mm": (26, 32), "size_px": (358, 441), "dpi": 350,
        "bg": "white", "head_mm": (21, 25), "max_kb": 30,
        "head_top_pct": 0.08,   # 头顶距顶 ~3mm/32mm
        "notes": "26×32 mm @350DPI · 白底 · JPG ≤ 30 KB",
    },
    "cn_passport": {
        "name": "🇨🇳 中国护照/签证",
        "category": "中国",
        "size_mm": (33, 48), "size_px": (390, 567), "dpi": 300,
        "bg": "white", "head_mm": (28, 33), "max_kb": 200,
        "head_top_pct": 0.083,  # 头顶距顶 ~4mm/48mm
        "notes": "33×48 mm · 白底 · 头部 28-33 mm · JPG 30-200 KB",
    },
    "cn_1inch": {
        "name": "🇨🇳 中国一寸照",
        "category": "中国",
        "size_mm": (25, 35), "size_px": (295, 413), "dpi": 300,
        "bg": "white", "head_mm": (22, 27), "max_kb": None,
        "head_top_pct": 0.10,
        "notes": "25×35 mm · 可选白/蓝/红底",
    },
    "cn_2inch": {
        "name": "🇨🇳 中国二寸照",
        "category": "中国",
        "size_mm": (35, 49), "size_px": (413, 579), "dpi": 300,
        "bg": "white", "head_mm": (30, 35), "max_kb": None,
        "head_top_pct": 0.08,
        "notes": "35×49 mm · 可选白/蓝/红底",
    },
    "cn_2inch_small": {
        "name": "🇨🇳 小二寸 (签证常用)",
        "category": "中国",
        "size_mm": (35, 45), "size_px": (413, 531), "dpi": 300,
        "bg": "white", "head_mm": (28, 33), "max_kb": None,
        "head_top_pct": 0.09,
        "notes": "35×45 mm · 多种签证通用尺寸",
    },
    # ----- 美洲 -----
    "us_passport": {
        "name": "🇺🇸 美国护照/签证 (DS-160)",
        "category": "美洲",
        "size_mm": (51, 51), "size_px": (600, 600), "dpi": 300,
        "bg": "white", "head_mm": (25, 35), "max_kb": 240,
        "head_top_pct": 0.16,   # 头顶距顶 ~8mm/51mm (头部 30mm 居中略偏上)
        "notes": "2×2 inch (600×600) · 白底 · 头部 25-35 mm · JPG 54-240 KB",
    },
    "ca_passport": {
        "name": "🇨🇦 加拿大护照",
        "category": "美洲",
        "size_mm": (50, 70), "size_px": (591, 827), "dpi": 300,
        "bg": "white", "head_mm": (31, 36), "max_kb": None,
        "head_top_pct": 0.10,   # 头顶距顶 ~7mm/70mm
        "notes": "50×70 mm · 白底 · 脸部 31-36 mm",
    },
    # ----- 欧洲 -----
    "uk_passport": {
        "name": "🇬🇧 英国护照",
        "category": "欧洲",
        "size_mm": (35, 45), "size_px": (413, 531), "dpi": 300,
        "bg": "light_gray", "head_mm": (29, 34), "max_kb": None,
        "head_top_pct": 0.07,   # 头顶距顶 ~3mm/45mm
        "notes": "35×45 mm · 浅灰/奶白底 · 头部 29-34 mm",
    },
    "schengen": {
        "name": "🇪🇺 申根签证 (欧盟通用)",
        "category": "欧洲",
        "size_mm": (35, 45), "size_px": (413, 531), "dpi": 300,
        "bg": "light_gray", "head_mm": (32, 36), "max_kb": None,
        "head_top_pct": 0.10,   # 头顶距顶 ~4.5mm/45mm
        "notes": "35×45 mm · 浅灰/白底 · 头部 32-36 mm",
    },
    "de_passport": {
        "name": "🇩🇪 德国护照",
        "category": "欧洲",
        "size_mm": (35, 45), "size_px": (413, 531), "dpi": 300,
        "bg": "light_gray", "head_mm": (32, 36), "max_kb": None,
        "head_top_pct": 0.09,
        "notes": "35×45 mm · 浅灰底 · 生物特征照",
    },
    # ----- 亚洲 -----
    "jp_passport": {
        "name": "🇯🇵 日本护照",
        "category": "亚洲",
        "size_mm": (35, 45), "size_px": (413, 531), "dpi": 300,
        "bg": "white", "head_mm": (32, 36), "max_kb": None,
        "head_top_pct": 0.10,
        "notes": "35×45 mm · 白/淡蓝底 · 头部 32-36 mm",
    },
    "kr_passport": {
        "name": "🇰🇷 韩国护照",
        "category": "亚洲",
        "size_mm": (35, 45), "size_px": (413, 531), "dpi": 300,
        "bg": "white", "head_mm": (32, 36), "max_kb": None,
        "head_top_pct": 0.10,
        "notes": "35×45 mm · 白底",
    },
    "in_passport": {
        "name": "🇮🇳 印度护照",
        "category": "亚洲",
        "size_mm": (51, 51), "size_px": (600, 600), "dpi": 300,
        "bg": "white", "head_mm": (25, 35), "max_kb": None,
        "head_top_pct": 0.16,
        "notes": "51×51 mm · 白底",
    },
    "hk_passport": {
        "name": "🇭🇰 香港特区护照",
        "category": "亚洲",
        "size_mm": (40, 50), "size_px": (472, 591), "dpi": 300,
        "bg": "white", "head_mm": (32, 40), "max_kb": None,
        "head_top_pct": 0.10,
        "notes": "40×50 mm · 白底",
    },
    "sg_passport": {
        "name": "🇸🇬 新加坡护照",
        "category": "亚洲",
        "size_mm": (35, 45), "size_px": (413, 531), "dpi": 300,
        "bg": "white", "head_mm": (25, 35), "max_kb": 60,
        "head_top_pct": 0.10,
        "notes": "35×45 mm · 白底 · JPG ≤ 60 KB",
    },
    # ----- 大洋洲 -----
    "au_passport": {
        "name": "🇦🇺 澳大利亚护照",
        "category": "大洋洲",
        "size_mm": (35, 45), "size_px": (413, 531), "dpi": 300,
        "bg": "light_gray", "head_mm": (32, 36), "max_kb": None,
        "head_top_pct": 0.10,
        "notes": "35×45 mm · 浅灰/白底 · 头部 32-36 mm",
    },
    # ----- 国际组织 -----
    "apec_abtc": {
        "name": "🌏 APEC 商务旅行卡 (ABTC)",
        "category": "国际组织",
        "size_mm": (35, 45), "size_px": (413, 531), "dpi": 300,
        "bg": "white", "head_mm": (28, 33), "max_kb": None,
        "head_top_pct": 0.10,
        "notes": "35×45 mm · 白底 · 正面照 · 商务着装",
    },
    "icao": {
        "name": "🌐 ICAO 国际标准 (电子护照)",
        "category": "国际组织",
        "size_mm": (35, 45), "size_px": (413, 531), "dpi": 300,
        "bg": "white", "head_mm": (32, 36), "max_kb": None,
        "head_top_pct": 0.10,
        "notes": "ICAO 9303 · 35×45 mm · 白底 · 头部 32-36 mm",
    },
    # ----- 社交平台 -----
    "linkedin": {
        "name": "💼 LinkedIn 头像",
        "category": "社交平台",
        "size_mm": None, "size_px": (400, 400), "dpi": 72,
        "bg": None, "head_mm": (None, None), "max_kb": None,
        "notes": "400×400 px · 方形 · 建议头部占 60%",
    },
    "wechat": {
        "name": "💬 微信头像",
        "category": "社交平台",
        "size_mm": None, "size_px": (640, 640), "dpi": 72,
        "bg": None, "head_mm": (None, None), "max_kb": None,
        "notes": "640×640 px · 方形",
    },
}


def grouped_choices() -> list[tuple[str, str]]:
    """返回适合下拉框的 (key, 显示名) 列表, 按分类排序."""
    order = ["通用", "中国", "美洲", "欧洲", "亚洲", "大洋洲", "国际组织", "社交平台"]
    items = []
    for cat in order:
        for key, std in STANDARDS.items():
            if std["category"] == cat:
                items.append((key, std["name"]))
    return items


# --------------------------- 人脸 / 眼睛检测 ---------------------------

_face_cascade = None
_eye_cascade = None
_face_cascade_lock = threading.Lock()


@dataclass(frozen=True)
class FaceDetection:
    """人脸检测结果. 含眼睛位置 (用于更精确的垂直锚定)."""
    faces: tuple = field(default_factory=tuple)        # 所有检测到的人脸框
    primary: Optional[tuple] = None                    # 最大那张人脸 (x,y,w,h)
    eye_y: Optional[int] = None                        # 两眼连线的 Y 坐标 (像素)
    eye_cx: Optional[int] = None                       # 两眼中点的 X 坐标 (像素)

    @property
    def count(self) -> int:
        return len(self.faces)

    @property
    def detected(self) -> bool:
        return self.primary is not None


def _get_face_cascade():
    global _face_cascade
    if _face_cascade is None:
        with _face_cascade_lock:
            if _face_cascade is None:
                path = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
                _face_cascade = cv2.CascadeClassifier(path)
    return _face_cascade


def _get_eye_cascade():
    global _eye_cascade
    if _eye_cascade is None:
        with _face_cascade_lock:
            if _eye_cascade is None:
                # 眼镜友好的检测器
                path = cv2.data.haarcascades + "haarcascade_eye_tree_eyeglasses.xml"
                _eye_cascade = cv2.CascadeClassifier(path)
    return _eye_cascade


def _detect_eyes_in_face(bgr: np.ndarray, face: tuple):
    """在人脸区域内检测眼睛, 返回 (eye_y, eye_cx) 或 None."""
    fx, fy, fw, fh = face
    # 只在人脸上半部分搜索 (避免误检鼻孔/嘴)
    roi_y1 = fy
    roi_y2 = fy + int(fh * 0.6)
    roi = cv2.cvtColor(bgr[roi_y1:roi_y2, fx:fx + fw], cv2.COLOR_BGR2GRAY)
    cascade = _get_eye_cascade()
    eyes = cascade.detectMultiScale(
        roi, scaleFactor=1.1, minNeighbors=5,
        minSize=(int(fw * 0.10), int(fw * 0.10)),
        maxSize=(int(fw * 0.45), int(fw * 0.45)),
    )
    if len(eyes) < 1:
        return None
    # 转回原图坐标
    eye_centers = [(fx + ex + ew // 2, roi_y1 + ey + eh // 2) for ex, ey, ew, eh in eyes]
    # 取最显著的 1~2 只眼睛 (按 y 排序后取最上的)
    eye_centers.sort(key=lambda p: p[1])
    eye_centers = eye_centers[:2]
    avg_x = sum(p[0] for p in eye_centers) // len(eye_centers)
    avg_y = sum(p[1] for p in eye_centers) // len(eye_centers)
    return (avg_y, avg_x)


def detect_faces(bgr: np.ndarray) -> FaceDetection:
    """检测所有人脸, 含眼睛位置. 返回 FaceDetection."""
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    cascade = _get_face_cascade()
    min_side = max(40, int(min(gray.shape) * 0.08))
    faces = cascade.detectMultiScale(
        gray, scaleFactor=1.1, minNeighbors=5,
        minSize=(min_side, min_side),
    )
    if len(faces) == 0:
        return FaceDetection(faces=(), primary=None)
    faces_tuple = tuple(tuple(int(v) for v in f) for f in faces)
    primary = max(faces_tuple, key=lambda f: f[2] * f[3])

    # 尝试在 primary 人脸内检测眼睛 (找到锚点更精准)
    eye_y, eye_cx = None, None
    try:
        eyes = _detect_eyes_in_face(bgr, primary)
        if eyes:
            eye_y, eye_cx = eyes
    except cv2.error:
        pass

    return FaceDetection(faces=faces_tuple, primary=primary,
                          eye_y=eye_y, eye_cx=eye_cx)


def detect_face(bgr: np.ndarray):
    """向后兼容: 返回最大那张人脸 (x,y,w,h) 或 None."""
    return detect_faces(bgr).primary


# --------------------------- 裁剪算法 ---------------------------

@dataclass(frozen=True)
class CropResult:
    """裁剪计算结果 (含 metadata, 让 UI 能告诉用户发生了什么)."""
    box: tuple              # (x, y, w, h) 在原图上的裁剪框
    used_fallback: bool     # True = 没检测到人脸/智能裁剪失败, 退回到中心裁剪
    face_count: int         # 检测到的人脸数 (>1 时 UI 应警告 "多人脸")
    upscale_ratio: float    # 裁剪框 vs 目标尺寸的放大倍数 (>1.3 表示画质会明显损失)

    @property
    def warnings(self) -> list[str]:
        """汇总用户应注意的警告."""
        w = []
        if self.face_count == 0:
            w.append("⚠️ 未检测到人脸 - 已退回中心裁剪, 可能不符合规格")
        elif self.face_count > 1:
            w.append(f"⚠️ 检测到 {self.face_count} 张人脸 - 已选最大那张, 请确认正确")
        elif self.used_fallback:
            w.append("⚠️ 人脸智能裁剪失败 - 已退回中心裁剪")
        if self.upscale_ratio > 1.3:
            w.append(f"⚠️ 原图分辨率不足 - 放大 {self.upscale_ratio:.1f}× 后可能模糊")
        return w


def _compute_crop_box(bgr: np.ndarray, standard: dict) -> Optional[CropResult]:
    """计算符合标准的裁剪框 + metadata.

    定位策略 (按精度优先):
      1. 眼睛检测成功: 用眼睛 Y 作为垂直锚 (最准, 各国规范本质都是定位眼睛)
      2. 仅人脸: 用人脸框估算头顶 (fy - 0.55*fh) 作为垂直锚
      3. 全部失败: 中心裁剪

    水平锚:
      - 优先用两眼中点 (最准, 即使脸略偏也居中)
      - fallback: 人脸框中心

    垂直定位锚 (head_top_pct):
      - 各国规范不同, 见 STANDARDS 字段 head_top_pct
      - 默认: (1 - head_ratio) * 0.4 (头部偏上 60% 的位置)
    """
    if standard.get("size_px") is None:
        return None
    target_w, target_h = standard["size_px"]
    target_ratio = target_w / target_h
    h, w = bgr.shape[:2]

    faces = detect_faces(bgr)
    box = None

    if faces.primary is not None:
        fx, fy, fw, fh = faces.primary
        face_cx = fx + fw // 2

        # ===== 1. 计算 head_ratio (头部占照片高度) =====
        if standard.get("head_mm") and standard["head_mm"][0] is not None:
            photo_h_mm = standard["size_mm"][1] if standard.get("size_mm") else 0
            if photo_h_mm > 0:
                avg_head_mm = (standard["head_mm"][0] + standard["head_mm"][1]) / 2
                head_ratio = avg_head_mm / photo_h_mm
            else:
                head_ratio = 0.65
        else:
            head_ratio = 0.65

        # ===== 2. 头顶距顶比例 (各国规范不同) =====
        head_top_pct = standard.get("head_top_pct", (1 - head_ratio) * 0.4)

        # ===== 3. 估算头部范围 (含头发余量) =====
        # Haar 人脸框约从眉毛到下巴; 头顶比 fy 高约 0.55*fh (头发)
        head_top_est = fy - int(fh * 0.55)
        chin_y_est = fy + fh + int(fh * 0.05)
        head_h_est = max(1, chin_y_est - head_top_est)

        # crop 高度: 让头部高度占 crop_h 的 head_ratio
        crop_h = int(head_h_est / max(0.01, head_ratio))
        crop_w = int(round(crop_h * target_ratio))

        # ===== 4. 垂直锚定 (优先眼睛, fallback 头顶) =====
        if faces.eye_y is not None:
            # 眼睛在头部约 45% (从头顶往下); 头顶在 head_top_pct * crop_h 处
            # → 眼睛在 (head_top_pct + 0.45 * head_ratio) * crop_h 处
            eye_target_pct = head_top_pct + 0.45 * head_ratio
            crop_y = faces.eye_y - int(crop_h * eye_target_pct)
        else:
            # 没检测到眼睛: 用头顶估算
            crop_y = head_top_est - int(crop_h * head_top_pct)

        # ===== 5. 水平锚定 (优先两眼中点) =====
        anchor_cx = faces.eye_cx if faces.eye_cx is not None else face_cx
        crop_x = anchor_cx - crop_w // 2

        # ===== 6. 边界保护 (保持纵横比) =====
        if crop_w > w or crop_h > h:
            scale = min(w / crop_w, h / crop_h)
            crop_w = int(crop_w * scale)
            crop_h = int(round(crop_w / target_ratio))
        crop_x = max(0, min(crop_x, w - crop_w))
        crop_y = max(0, min(crop_y, h - crop_h))

        if crop_w > 10 and crop_h > 10:
            box = (crop_x, crop_y, crop_w, crop_h)

    used_fallback = (box is None)

    # Fallback: 中心裁剪
    if box is None:
        current_ratio = w / h
        if current_ratio > target_ratio:
            new_w = int(round(h * target_ratio))
            box = ((w - new_w) // 2, 0, new_w, h)
        else:
            new_h = int(round(w / target_ratio))
            box = (0, (h - new_h) // 2, w, new_h)

    upscale = target_w / box[2] if box[2] > 0 else 1.0
    return CropResult(
        box=box,
        used_fallback=used_fallback,
        face_count=faces.count,
        upscale_ratio=upscale,
    )


def crop_to_standard(bgr: np.ndarray, standard: dict) -> np.ndarray:
    """按标准裁剪并 resize 到目标像素."""
    if standard.get("size_px") is None:
        return bgr
    result = _compute_crop_box(bgr, standard)
    if result is None:
        return bgr
    x, y, w, h = result.box
    cropped = bgr[y:y + h, x:x + w]
    target_w, target_h = standard["size_px"]
    return cv2.resize(cropped, (target_w, target_h), interpolation=cv2.INTER_LANCZOS4)


def compute_crop_result(bgr: np.ndarray, standard: dict) -> Optional[CropResult]:
    """公开接口: UI 可调用获取 metadata 用于警告/合规检查."""
    return _compute_crop_box(bgr, standard)


def crop_arrays_to_standard(standard: dict, bgr: np.ndarray, *extra: np.ndarray):
    """按同一裁剪框裁剪多个数组 (图像 + 蒙版等), 并 resize 到目标像素.

    返回裁剪后的数组列表 (与传入顺序一致). extra 里的数组用最近邻插值 (适合蒙版).
    若标准无 size_px 或无法定位, 原样返回.
    """
    outs = [bgr, *extra]
    if standard.get("size_px") is None:
        return outs
    result = _compute_crop_box(bgr, standard)
    if result is None:
        return outs
    x, y, w, h = result.box
    tw, th = standard["size_px"]
    cropped = [bgr[y:y + h, x:x + w]]
    cropped[0] = cv2.resize(cropped[0], (tw, th), interpolation=cv2.INTER_LANCZOS4)
    for arr in extra:
        c = arr[y:y + h, x:x + w]
        cropped.append(cv2.resize(c, (tw, th), interpolation=cv2.INTER_LINEAR))
    return cropped


def draw_crop_overlay(bgr: np.ndarray, standard: dict) -> np.ndarray:
    """在图像上叠加绿色虚线裁剪框 (用于预览)."""
    if standard.get("size_px") is None:
        return bgr
    result = _compute_crop_box(bgr, standard)
    if result is None:
        return bgr
    out = bgr.copy()
    x, y, w, h = result.box
    # 半透明深色蒙版 (框外区域)
    overlay = out.copy()
    cv2.rectangle(overlay, (0, 0), (out.shape[1], y), (0, 0, 0), -1)
    cv2.rectangle(overlay, (0, y + h), (out.shape[1], out.shape[0]), (0, 0, 0), -1)
    cv2.rectangle(overlay, (0, y), (x, y + h), (0, 0, 0), -1)
    cv2.rectangle(overlay, (x + w, y), (out.shape[1], y + h), (0, 0, 0), -1)
    out = cv2.addWeighted(overlay, 0.45, out, 0.55, 0)
    # 框颜色: fallback (红色警告) vs 正常 (绿色)
    color = (0, 80, 255) if result.used_fallback else (0, 220, 0)
    corner_color = (0, 130, 255) if result.used_fallback else (0, 255, 0)
    cv2.rectangle(out, (x, y), (x + w, y + h), color, 2)
    L = max(8, min(w, h) // 15)
    for cx, cy in [(x, y), (x + w, y), (x, y + h), (x + w, y + h)]:
        sx = -1 if cx == x + w else 1
        sy = -1 if cy == y + h else 1
        cv2.line(out, (cx, cy), (cx + sx * L, cy), corner_color, 4)
        cv2.line(out, (cx, cy), (cx, cy + sy * L), corner_color, 4)
    # 如果有多人脸, 把其他人脸也用细红框标出
    if result.face_count > 1:
        faces = detect_faces(bgr)
        primary = faces.primary
        for fx, fy, fw, fh in faces.faces:
            if (fx, fy, fw, fh) == primary:
                continue
            cv2.rectangle(out, (fx, fy), (fx + fw, fy + fh), (0, 0, 255), 2)
    return out


# --------------------------- 文件大小控制 ---------------------------

def encode_jpg_with_size_limit(
    pil_img: Image.Image,
    max_kb: Optional[int],
    base_quality: int = 95,
    exif: bytes = b"",
    icc=None,
    dpi: Optional[tuple[int, int]] = None,
) -> tuple[bytes, int]:
    """编码 JPG, 如果设置了 max_kb 则自动降质直到满足. 返回 (bytes, 实际质量).

    - dpi: 写入 JPEG 文件头的 DPI (PIL 不会自动从 pil_img.info 读取, 必须显式传入).
    - 搜索阶段不开 optimize/progressive (减少耗时), 确认最佳 quality 后再做一次 final encode.
    - 如果在 min_quality 下仍超出 max_kb, 自动 fallback 到 subsampling=2 (4:2:0) 再二分一次.
    """
    quality = base_quality
    min_quality = 50

    def encode(q, *, final: bool = False, subsampling: int = 0):
        buf = io.BytesIO()
        kw = {"format": "JPEG", "quality": q, "subsampling": subsampling}
        if final:
            kw["optimize"] = True
            kw["progressive"] = True
        if exif:
            kw["exif"] = exif
        if icc:
            kw["icc_profile"] = icc
        if dpi:
            kw["dpi"] = dpi
        pil_img.save(buf, **kw)
        return buf.getvalue()

    if max_kb is None:
        data = encode(quality, final=True)
        return data, quality

    # 先用 final 编码直接探测 base_quality 是否已满足 (避免成功路径上的二次编码)
    data = encode(quality, final=True, subsampling=0)
    if len(data) / 1024 <= max_kb:
        return data, quality

    def binary_search(subsampling: int) -> tuple[Optional[bytes], int]:
        lo, hi = min_quality, base_quality
        best_data, best_q = None, -1
        while lo <= hi:
            mid = (lo + hi) // 2
            d = encode(mid, subsampling=subsampling)
            if len(d) / 1024 <= max_kb:
                best_data, best_q = d, mid
                lo = mid + 1
            else:
                hi = mid - 1
        return best_data, best_q

    best, best_q = binary_search(subsampling=0)
    if best is None:
        # 极限情况: subsampling=0 下最低质量仍超标, 降级到 4:2:0
        best, best_q = binary_search(subsampling=2)
        if best is None:
            # 还是放不下 -> 返回最小质量的版本 (优于报错)
            best = encode(min_quality, final=True, subsampling=2)
            return best, min_quality
        return encode(best_q, final=True, subsampling=2), best_q

    return encode(best_q, final=True, subsampling=0), best_q


def encode_png(pil_img: Image.Image, dpi: Optional[tuple[int, int]] = None,
               icc=None) -> bytes:
    """无损编码 PNG. 支持 RGBA (透明背景). 保留 DPI / ICC.

    PNG 不保存 JPEG 式 EXIF; DPI 通过 pHYs 块写入.
    """
    buf = io.BytesIO()
    kw = {"format": "PNG", "optimize": True}
    if dpi:
        kw["dpi"] = dpi
    if icc:
        kw["icc_profile"] = icc
    pil_img.save(buf, **kw)
    return buf.getvalue()

