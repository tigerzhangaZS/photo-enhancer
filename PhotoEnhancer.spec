# PyInstaller spec for PhotoEnhancer
# 用 `python -m PyInstaller PhotoEnhancer.spec` 构建
# 输出: dist/PhotoEnhancer/PhotoEnhancer.exe

from PyInstaller.utils.hooks import collect_data_files, collect_submodules, collect_dynamic_libs

block_cipher = None

# 收集 rembg / onnxruntime / cv2 / tkinterdnd2 的数据文件和动态库
datas = []
binaries = []
hiddenimports = []

for pkg in ("rembg", "onnxruntime", "cv2", "tkinterdnd2", "pymatting", "pymatting_aot"):
    try:
        datas += collect_data_files(pkg)
    except Exception:
        pass
    try:
        binaries += collect_dynamic_libs(pkg)
    except Exception:
        pass
    try:
        hiddenimports += collect_submodules(pkg)
    except Exception:
        pass

# 显式补充常见 hidden imports (PyInstaller 静态分析不到的)
hiddenimports += [
    "PIL._tkinter_finder",
    "scipy.special._cdflib",     # rembg → pymatting → scipy
    "scipy._lib.array_api_compat.numpy.fft",
    "onnxruntime.capi._pybind_state",
]

a = Analysis(
    ['app.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "matplotlib", "pandas", "PyQt5", "PyQt6", "PySide2", "PySide6",
        "torch", "tensorflow", "jupyter", "notebook", "IPython", "sphinx",
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='PhotoEnhancer',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,         # DEBUG: 临时开控制台看错误
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    # icon='icon.ico',     # 暂无图标
)
coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='PhotoEnhancer',
)
