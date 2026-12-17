"""
证件照 / 人像增强工具 (Portrait Enhancer)

效果套餐:
  1. 去噪 (Denoise)        - 非局部均值去噪, 去除颗粒/噪点
  2. 磨皮 (Skin Smoothing)  - 双边滤波 + 皮肤蒙版, 保留眼/眉/嘴细节
  3. 肤色优化 (Skin Tone)   - LAB 空间提亮 + 微暖, 让肤色更通透
  4. 锐化 (Sharpen)         - 提升整体清晰度
  5. 对比度 (Contrast)      - 增强通透感
  6. 高质量 JPG 导出

技术要点:
  - 用 YCrCb 颜色空间自动检测皮肤区域, 只对皮肤磨皮/调色
  - 五官 (眼睫毛/眉毛/嘴唇细节) 不会被涂抹
  - 保留 EXIF 元数据

用法:
  python portrait.py <图片路径> [选项]
"""

import argparse
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps

import standards as S


# --------------------------- 算法部分 ---------------------------

def detect_skin_mask(img_bgr: np.ndarray, use_face_region: bool = True) -> np.ndarray:
    """检测皮肤区域, 返回 0~1 的浮点蒙版 (单通道).

    use_face_region=True 时, 会先检测人脸, 把皮肤蒙版限制在 [脸的扩展区域],
    避免木桌/土黄背景/嘴唇等被误判为皮肤而被磨皮.
    """
    ycrcb = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2YCrCb)
    # 经验范围: 适配大多数人种 (Y 不限, Cr 133-173, Cb 77-127)
    mask = cv2.inRange(ycrcb, (0, 133, 77), (255, 173, 127))
    # 形态学闭运算: 填补小洞 (鼻孔/嘴角)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)

    # 限制到人脸扩展区域 (脸 + 颈部到肩膀)
    if use_face_region:
        face = S.detect_face(img_bgr)
        if face is not None:
            fx, fy, fw, fh = face
            h, w = mask.shape
            region = np.zeros_like(mask)
            y0 = max(0, fy - fh // 2)
            y1 = min(h, fy + 3 * fh)     # 向下延伸到颈/肩
            x0 = max(0, fx - fw // 2)
            x1 = min(w, fx + fw + fw // 2)
            region[y0:y1, x0:x1] = 255
            mask = cv2.bitwise_and(mask, region)

    # 高斯模糊蒙版边缘, 避免硬过渡
    mask = cv2.GaussianBlur(mask, (21, 21), 0)
    return mask.astype(np.float32) / 255.0


def denoise(img_bgr: np.ndarray, strength: int = 8) -> np.ndarray:
    """全图非局部均值去噪 (彩色)."""
    if strength <= 0:
        return img_bgr
    return cv2.fastNlMeansDenoisingColored(
        img_bgr, None,
        h=strength, hColor=strength,
        templateWindowSize=7, searchWindowSize=21,
    )


def smooth_skin(img_bgr: np.ndarray, strength: float = 0.6) -> np.ndarray:
    """磨皮: 双边滤波 + 皮肤蒙版."""
    if strength <= 0:
        return img_bgr
    # 强双边滤波: 保留边缘(眼/眉/嘴)的同时柔化皮肤
    smoothed = cv2.bilateralFilter(img_bgr, d=15, sigmaColor=75, sigmaSpace=75)
    # 只在皮肤区域应用, 强度由 strength 控制
    skin = detect_skin_mask(img_bgr)
    skin_3 = cv2.merge([skin, skin, skin]) * strength
    result = img_bgr.astype(np.float32) * (1 - skin_3) + smoothed.astype(np.float32) * skin_3
    return np.clip(result, 0, 255).astype(np.uint8)


def enhance_skin_tone(
    img_bgr: np.ndarray,
    brighten: int = 8,
    warmth: int = 4,
    desaturate_red: int = 5,
) -> np.ndarray:
    """肤色优化: 提亮 + 微暖 + 去红血丝, 只作用在皮肤区域."""
    skin = detect_skin_mask(img_bgr)
    skin_3 = cv2.merge([skin, skin, skin])

    # --- LAB: 提亮 + 微暖 ---
    lab = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2LAB).astype(np.int16)
    lab[..., 0] = np.clip(lab[..., 0] + brighten, 0, 255)   # L 亮度
    lab[..., 2] = np.clip(lab[..., 2] + warmth, 0, 255)     # b 偏黄(暖)
    adjusted = cv2.cvtColor(lab.astype(np.uint8), cv2.COLOR_LAB2BGR)

    # --- HSV: 轻微降低红色饱和度, 去除"满脸通红"感 ---
    if desaturate_red > 0:
        hsv = cv2.cvtColor(adjusted, cv2.COLOR_BGR2HSV).astype(np.int16)
        red_mask = ((hsv[..., 0] < 15) | (hsv[..., 0] > 165)).astype(np.int16)
        hsv[..., 1] = np.clip(hsv[..., 1] - red_mask * desaturate_red, 0, 255)
        adjusted = cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2BGR)

    # 用皮肤蒙版混合 (非皮肤区域保持原样, 如背景/头发/眼镜)
    result = img_bgr.astype(np.float32) * (1 - skin_3) + adjusted.astype(np.float32) * skin_3
    return np.clip(result, 0, 255).astype(np.uint8)


def sharpen(img_bgr: np.ndarray, strength: float = 1.0) -> np.ndarray:
    """USM 锐化."""
    if strength <= 0:
        return img_bgr
    blurred = cv2.GaussianBlur(img_bgr, (0, 0), sigmaX=2)
    return cv2.addWeighted(img_bgr, 1 + 0.5 * strength, blurred, -0.5 * strength, 0)


def adjust_contrast(img_bgr: np.ndarray, factor: float = 1.1) -> np.ndarray:
    """对比度调整, 围绕中灰 128 缩放."""
    if factor == 1.0:
        return img_bgr
    f = np.float32(factor)
    result = (img_bgr.astype(np.float32) - 128) * f + 128
    return np.clip(result, 0, 255).astype(np.uint8)


# --------------------------- IO 部分 (保留 EXIF) ---------------------------

def load_image_bgr(path: Path):
    """用 Pillow 读图 (自动 EXIF 旋转 + 取出 EXIF/ICC), 返回 (bgr_array, exif, icc)."""
    with Image.open(path) as img:
        img = ImageOps.exif_transpose(img)
        exif_bytes = img.info.get("exif", b"")
        icc_profile = img.info.get("icc_profile")
        if img.mode != "RGB":
            if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
                bg = Image.new("RGB", img.size, (255, 255, 255))
                rgba = img.convert("RGBA")
                bg.paste(rgba, mask=rgba.split()[-1])
                img = bg
            else:
                img = img.convert("RGB")
        rgb = np.array(img)
        bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    return bgr, exif_bytes, icc_profile


def save_image_jpg(bgr: np.ndarray, dst: Path, quality: int, exif_bytes: bytes, icc):
    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    pil = Image.fromarray(rgb)
    dst.parent.mkdir(parents=True, exist_ok=True)
    save_kwargs = {
        "format": "JPEG",
        "quality": quality,
        "subsampling": 0,
        "optimize": True,
        "progressive": True,
    }
    if exif_bytes:
        save_kwargs["exif"] = exif_bytes
    if icc:
        save_kwargs["icc_profile"] = icc
    pil.save(dst, **save_kwargs)


# --------------------------- 主流程 ---------------------------

def process(src: Path, dst: Path, args) -> None:
    bgr, exif_bytes, icc = load_image_bgr(src)

    bgr = denoise(bgr, strength=args.denoise)
    bgr = smooth_skin(bgr, strength=args.smooth)
    bgr = enhance_skin_tone(
        bgr,
        brighten=args.brighten,
        warmth=args.warmth,
        desaturate_red=args.desat_red,
    )
    bgr = sharpen(bgr, strength=args.sharpen)
    bgr = adjust_contrast(bgr, factor=args.contrast)

    save_image_jpg(bgr, dst, quality=args.quality, exif_bytes=exif_bytes, icc=icc)


def main() -> int:
    p = argparse.ArgumentParser(
        description="证件照/人像专用增强: 去噪 + 磨皮 + 肤色优化 + 锐化",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("input", help="输入图片或文件夹")
    p.add_argument("-o", "--output", help="输出文件夹 (默认: _portrait)")

    # 强度调节 (默认偏自然)
    p.add_argument("--denoise",   type=int,   default=8,    help="去噪强度 0~30 (默认 8)")
    p.add_argument("--smooth",    type=float, default=0.6,  help="磨皮强度 0~1 (默认 0.6)")
    p.add_argument("--brighten",  type=int,   default=8,    help="肤色提亮 0~25 (默认 8)")
    p.add_argument("--warmth",    type=int,   default=4,    help="暖色调 0~15 (默认 4)")
    p.add_argument("--desat-red", type=int,   default=5,    help="去红血丝 0~20 (默认 5)")
    p.add_argument("--sharpen",   type=float, default=0.8,  help="锐化强度 0~2 (默认 0.8)")
    p.add_argument("--contrast",  type=float, default=1.08, help="对比度倍率 (默认 1.08)")
    p.add_argument("--quality",   type=int,   default=95,   help="JPG 质量 (默认 95)")

    args = p.parse_args()

    input_path = Path(args.input).expanduser().resolve()
    SUPPORTED = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp"}

    if input_path.is_file():
        files = [input_path]
    elif input_path.is_dir():
        files = sorted(p for p in input_path.iterdir()
                       if p.is_file() and p.suffix.lower() in SUPPORTED)
    else:
        print(f"[ERR] 路径不存在: {input_path}", file=sys.stderr)
        return 1

    if not files:
        print(f"[WARN] 没有图片", file=sys.stderr)
        return 1

    if args.output:
        out_dir = Path(args.output).expanduser().resolve()
    else:
        base = input_path if input_path.is_dir() else input_path.parent
        out_dir = base / "_portrait"

    print(f"输入: {input_path}")
    print(f"输出: {out_dir}")
    print(f"参数: 去噪={args.denoise} 磨皮={args.smooth} 提亮={args.brighten} "
          f"暖色={args.warmth} 去红={args.desat_red} 锐化={args.sharpen} "
          f"对比度={args.contrast} 质量={args.quality}")
    print(f"共 {len(files)} 张\n")

    ok = 0
    for i, src in enumerate(files, 1):
        dst = out_dir / (src.stem + "_portrait.jpg")
        try:
            process(src, dst, args)
            print(f"[{i}/{len(files)}] OK  {src.name}  -> {dst.name}")
            ok += 1
        except Exception as e:
            print(f"[{i}/{len(files)}] ERR {src.name}: {e}", file=sys.stderr)

    print(f"\n完成: {ok}/{len(files)}")
    print(f"输出位置: {out_dir}")
    return 0 if ok == len(files) else 2


if __name__ == "__main__":
    sys.exit(main())
