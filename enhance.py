"""
照片增强工具 (Photo Enhancer)

功能:
  1. 锐化 (Sharpen) - 使用 UnsharpMask
  2. 提高对比度 (Contrast)
  3. 重新导出为高质量 JPG (低压缩)

用法:
  python enhance.py <输入路径> [选项]

示例:
  # 单张图片
  python enhance.py photo.jpg

  # 整个文件夹批量处理
  python enhance.py ".\\Pictures"

  # 自定义强度 & 输出目录
  python enhance.py photo.jpg --sharpen 2.0 --contrast 1.3 --quality 98 -o out
"""

import argparse
import sys
from pathlib import Path

from PIL import Image, ImageEnhance, ImageFilter, ImageOps

SUPPORTED_INPUT = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp"}


def enhance_image(
    src: Path,
    dst: Path,
    sharpen: float,
    contrast: float,
    quality: int,
) -> None:
    """读取一张图片 -> 锐化 -> 提对比度 -> 保存为高质量 JPG."""
    with Image.open(src) as img:
        # 自动按 EXIF 方向旋转 (手机照片常见问题)
        img = ImageOps.exif_transpose(img)

        # 保留 EXIF 元数据 (拍摄时间/相机/GPS 等)
        exif_bytes = img.info.get("exif", b"")
        icc_profile = img.info.get("icc_profile")

        # JPG 不支持透明通道, 统一转 RGB
        if img.mode != "RGB":
            if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
                background = Image.new("RGB", img.size, (255, 255, 255))
                rgba = img.convert("RGBA")
                background.paste(rgba, mask=rgba.split()[-1])
                img = background
            else:
                img = img.convert("RGB")

        # --- 1. 锐化: UnsharpMask 比 ImageEnhance.Sharpness 更可控、效果更自然 ---
        if sharpen > 0:
            img = img.filter(
                ImageFilter.UnsharpMask(
                    radius=2,
                    percent=int(150 * sharpen),
                    threshold=3,
                )
            )

        # --- 2. 提高对比度 ---
        if contrast != 1.0:
            img = ImageEnhance.Contrast(img).enhance(contrast)

        # --- 3. 高质量 JPG 导出 ---
        # quality=95+ 视觉上接近无损; subsampling=0 关闭色度子采样, 保留色彩细节
        save_kwargs = {
            "format": "JPEG",
            "quality": quality,
            "subsampling": 0,
            "optimize": True,
            "progressive": True,
        }
        if exif_bytes:
            save_kwargs["exif"] = exif_bytes
        if icc_profile:
            save_kwargs["icc_profile"] = icc_profile

        dst.parent.mkdir(parents=True, exist_ok=True)
        img.save(dst, **save_kwargs)


def gather_files(input_path: Path) -> list[Path]:
    if input_path.is_file():
        return [input_path]
    if input_path.is_dir():
        return sorted(
            p for p in input_path.iterdir()
            if p.is_file() and p.suffix.lower() in SUPPORTED_INPUT
        )
    raise FileNotFoundError(f"路径不存在: {input_path}")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="批量增强照片: 锐化 + 提高对比度 + 高质量 JPG 导出",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("input", help="输入图片或文件夹路径")
    parser.add_argument(
        "-o", "--output",
        help="输出文件夹 (默认: 输入旁边的 _enhanced 子文件夹)",
    )
    parser.add_argument(
        "--sharpen", type=float, default=1.0,
        help="锐化强度, 0 关闭, 1.0 默认, 2.0+ 更强 (默认: 1.0)",
    )
    parser.add_argument(
        "--contrast", type=float, default=1.15,
        help="对比度倍率, 1.0=不变, 1.15=+15%% (默认: 1.15)",
    )
    parser.add_argument(
        "--quality", type=int, default=95,
        help="JPG 质量 1-100, 越大越清晰文件越大 (默认: 95)",
    )
    args = parser.parse_args()

    input_path = Path(args.input).expanduser().resolve()

    try:
        files = gather_files(input_path)
    except FileNotFoundError as e:
        print(f"[ERR] {e}", file=sys.stderr)
        return 1

    if not files:
        print(f"[WARN] 在 {input_path} 中没有找到支持的图片", file=sys.stderr)
        return 1

    if args.output:
        out_dir = Path(args.output).expanduser().resolve()
    else:
        base = input_path if input_path.is_dir() else input_path.parent
        out_dir = base / "_enhanced"

    print(f"输入: {input_path}")
    print(f"输出: {out_dir}")
    print(f"参数: 锐化={args.sharpen}  对比度={args.contrast}  JPG质量={args.quality}")
    print(f"共 {len(files)} 张图片\n")

    success = 0
    for i, src in enumerate(files, 1):
        dst = out_dir / (src.stem + "_enhanced.jpg")
        try:
            enhance_image(src, dst, args.sharpen, args.contrast, args.quality)
            size_in = src.stat().st_size / 1024
            size_out = dst.stat().st_size / 1024
            print(f"[{i}/{len(files)}] OK  {src.name}  ({size_in:.0f}KB -> {size_out:.0f}KB)")
            success += 1
        except Exception as e:
            print(f"[{i}/{len(files)}] ERR {src.name}: {e}", file=sys.stderr)

    print(f"\n完成: {success}/{len(files)} 成功")
    print(f"输出位置: {out_dir}")
    return 0 if success == len(files) else 2


if __name__ == "__main__":
    sys.exit(main())
