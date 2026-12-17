# Photo Enhancer · Portrait editing and ID photos

[简体中文](README.md) | **English**

Photo Enhancer is a Python and Tkinter desktop app for retouching portraits, cropping ID photos and replacing backgrounds. A separate command-line tool sharpens images and adjusts contrast in batches.

## Editor

Click **English** in the toolbar to switch to English or **中文** to switch back. Your photo and editing settings stay in place, and the app remembers your language when you restart. In the v1.0.0 installer, use the **语言 / Language** menu instead.

The original photo is on the left, the live preview is in the middle, and the controls for photo size, background and retouching are on the right.

![English editor showing an indoor portrait next to the cropped photo with a blue background](docs/images/interface-en.png)

## Before and after

The original portrait is AI-generated. Both 413 × 579 px photos were cropped and exported in Photo Enhancer using the China 2-inch preset.

| Original | White background | Blue background |
| :---: | :---: | :---: |
| ![Portrait in front of a bookshelf and a plant](docs/images/portrait.jpg) | ![Cropped portrait on white](docs/images/white.jpg) | ![Same crop on blue](docs/images/blue.jpg) |

## Quick start on Windows

Install Git and Python with Tcl/Tk (Python 3.11 or 3.12 recommended). Run these commands in PowerShell:

```powershell
git clone https://github.com/tigerzhangaZS/photo-enhancer.git
cd photo-enhancer
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -X utf8 app.py
```

To reopen the app, run just the last command from the project directory.

The first AI cutout downloads the `u2net_human_seg` model (about 170 MB). For a lighter setup without AI cutouts or drag and drop, replace the dependency installation command with the following. This uses OpenCV GrabCut for background removal.

```powershell
.\.venv\Scripts\python.exe -m pip install Pillow opencv-python numpy
```

## Make an ID photo

1. Press `Ctrl+O` to open a portrait. Select a preset, such as a Chinese ID card, Chinese passport, US visa or Schengen visa.
2. Choose a background and zoom in to check the hair and collar edges. Choose transparent PNG if you want to composite the portrait in another editor.
3. Adjust noise reduction, skin smoothing and sharpening. Hold down the mouse button on the preview to compare it with the original.
4. Press `Ctrl+S` to export. The app processes the full-resolution source, not the preview thumbnail.

Check the issuing authority’s current rules for dimensions, background and retouching before submitting a photo.

## Batch enhancement from the command line

`enhance.py` sharpens images, adjusts contrast and exports JPEGs. It does not apply ID photo cropping or background replacement. Replace the example paths with your own:

```powershell
# One photo, saved as .\_enhanced\photo_enhanced.jpg
.\.venv\Scripts\python.exe -X utf8 enhance.py .\photo.jpg

# All supported images directly inside Pictures, excluding subfolders
.\.venv\Scripts\python.exe -X utf8 enhance.py .\Pictures -o .\out --sharpen 1.2 --contrast 1.1 --quality 95
```

| Option | Default | Description |
| --- | --- | --- |
| `-o` / `--output` | `_enhanced` | Output folder inside the input directory or beside a single input file |
| `--sharpen` | `1.0` | Sharpening strength; `0` disables sharpening |
| `--contrast` | `1.15` | Contrast multiplier; `1.0` leaves contrast unchanged |
| `--quality` | `95` | JPEG quality from `1` to `100` |

Files use the name `<stem>_enhanced.jpg`. Check for duplicate stems first: `photo.png` and `photo.jpg` both write to `photo_enhanced.jpg`.

## Build for Windows

Install the full dependencies above, then run:

```powershell
.\.venv\Scripts\python.exe -m pip install pyinstaller
.\.venv\Scripts\python.exe -m PyInstaller PhotoEnhancer.spec --clean
```

Launch `dist\PhotoEnhancer\PhotoEnhancer.exe`. Distribute the entire `dist\PhotoEnhancer` folder, not just the executable.
