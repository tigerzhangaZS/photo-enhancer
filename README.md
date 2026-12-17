# Photo Enhancer · 人像照片增强与证件照制作

**简体中文** | [English](README.en.md)

一款用 Python 和 Tkinter 编写的桌面照片工具，支持中文和英文界面。可以在同一窗口里调整人像、裁剪证件照、更换背景，也可以用命令行批量增强照片并导出 JPG。

## 应用界面

点击顶部工具栏的 **English** 切换到英文，点击 **中文** 切回。切换时保留当前照片和编辑参数，下次启动沿用上次选择的语言。使用 v1.0.0 安装包时，请通过菜单栏的 **语言 / Language** 切换。

左侧显示原图，中间实时预览裁剪和换底效果，右侧可选择证件照规格、背景颜色，并调整磨皮和锐化强度。

![Photo Enhancer 中文界面：对照室内人像原图和蓝底二寸照，右侧为编辑参数](docs/images/interface.png)

## 编辑前后对比

以下示例使用同一张 AI 生成的虚构人像。两张二寸照均由 Photo Enhancer 实际裁剪、换底并导出，尺寸为 413 × 579 像素。

| 室内原图 | 纯白底二寸照 | 蓝底二寸照 |
| :---: | :---: | :---: |
| ![编辑前，保留书架和绿植背景的方形人像](docs/images/portrait.jpg) | ![编辑后，人像居中裁剪并替换为纯白背景](docs/images/white.jpg) | ![编辑后，相同构图替换为证件蓝背景](docs/images/blue.jpg) |

## 快速开始（Windows）

安装 Git 和带有 Tcl/Tk 的 Python（建议 3.11 或 3.12）。在 PowerShell 中运行：

```powershell
git clone https://github.com/tigerzhangaZS/photo-enhancer.git
cd photo-enhancer
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -X utf8 app.py
```

以后从项目目录运行最后一条命令即可，无需重新安装依赖。

首次使用 AI 抠图时，`rembg` 会下载约 170 MB 的 `u2net_human_seg` 模型。若不需要 AI 抠图，可将安装依赖的命令替换为以下命令。基础版使用 OpenCV GrabCut 抠图，不含拖放功能。

```powershell
.\.venv\Scripts\python.exe -m pip install Pillow opencv-python numpy
```

## 制作一张证件照

1. 按 `Ctrl+O` 打开人像照片，选择规格，例如中国身份证、中国护照、美国签证或申根签证。
2. 选择背景颜色，放大检查发丝和衣领边缘。需要在其他软件中继续合成时，可选择透明背景 PNG。
3. 调整去噪、磨皮和锐化强度。按住预览图查看原图，松开后对比处理效果。
4. 按 `Ctrl+S` 导出。程序从原始分辨率的照片重新处理，不会直接保存预览缩略图。

证件照预设仅辅助构图和导出。提交前请核对受理机构对尺寸、背景及修图的最新要求。

## 命令行批量增强

`enhance.py` 只做锐化、对比度调整和 JPG 导出，不套用桌面端的证件照裁剪或换底设置。将示例路径替换为自己的照片或文件夹：

```powershell
# 单张照片，默认输出到 .\_enhanced\photo_enhanced.jpg
.\.venv\Scripts\python.exe -X utf8 enhance.py .\photo.jpg

# 处理 Pictures 目录下的图片，不递归子目录
.\.venv\Scripts\python.exe -X utf8 enhance.py .\Pictures -o .\out --sharpen 1.2 --contrast 1.1 --quality 95
```

| 参数 | 默认值 | 说明 |
| --- | --- | --- |
| `-o` / `--output` | `_enhanced` | 输出目录。默认位于输入文件夹内，单张图片则位于图片所在目录下 |
| `--sharpen` | `1.0` | 锐化强度，设为 `0` 关闭 |
| `--contrast` | `1.15` | 对比度倍率，`1.0` 表示不变 |
| `--quality` | `95` | JPG 质量，范围 `1–100` |

输出文件统一命名为 `原文件名_enhanced.jpg`。例如 `photo.png` 和 `photo.jpg` 会写入同一个文件，请在批量处理前检查重名情况。

## 打包 Windows 应用

先按快速开始安装完整依赖。以下命令在虚拟环境中直接运行 PyInstaller，无需激活环境：

```powershell
.\.venv\Scripts\python.exe -m pip install pyinstaller
.\.venv\Scripts\python.exe -m PyInstaller PhotoEnhancer.spec --clean
```

打包后运行 `dist\PhotoEnhancer\PhotoEnhancer.exe`。分发时请复制整个 `dist\PhotoEnhancer` 文件夹，而不是只复制 EXE。
