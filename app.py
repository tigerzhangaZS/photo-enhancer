"""
人像照片增强 - 桌面 GUI 应用

特点:
  - 实时预览 (滑块停止 200ms 后自动重算)
  - 按住预览图可与原图对比
  - 所有参数可调
  - 保存时使用原图全分辨率重新处理 (预览只缩略图)
  - 保留 EXIF / ICC

依赖: tkinter (Python 自带), Pillow, opencv-python, numpy
"""

from __future__ import annotations

import os
import sys
import json
import time
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import tkinter as tk
from tkinter import ttk, filedialog, messagebox

# 可选: 拖拽支持 (没有也不影响启动)
try:
    from tkinterdnd2 import TkinterDnD, DND_FILES
    _DND_AVAILABLE = True
except Exception:
    _DND_AVAILABLE = False
    TkinterDnD = None
    DND_FILES = None

import cv2
import numpy as np
from PIL import Image, ImageTk

# 复用之前写好的算法
import portrait as P
import standards as S
import background as BG
import i18n
from i18n import tr


# Pillow 10+ 用 Resampling.LANCZOS, 旧版用 Image.LANCZOS
try:
    LANCZOS = Image.Resampling.LANCZOS
except AttributeError:
    LANCZOS = Image.LANCZOS

PREVIEW_MAX_DIM = 700  # 预览版最长边像素 (越小越流畅, 越大越接近最终效果)

# ---- 应用配置持久化 (记住上次的设置/目录/窗口) ----
APP_DIR = Path(os.environ.get("LOCALAPPDATA", os.path.expanduser("~"))) / "PhotoEnhancer"
CONFIG_PATH = APP_DIR / "config.json"


def load_config() -> dict:
    try:
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_config(cfg: dict) -> None:
    try:
        APP_DIR.mkdir(parents=True, exist_ok=True)
        CONFIG_PATH.write_text(
            json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except Exception:
        pass


@dataclass(frozen=True)
class ExportJob:
    """保存任务的不可变快照. 后台线程只读这个对象, 不访问 self.*

    彻底解决"保存中用户开新图导致输出错图"的竞态: 一旦创建, 任何 self 上
    的变化都不会影响这个 job 的执行结果.
    """
    original_bgr: np.ndarray
    exif: bytes
    icc: Any
    src_path: Path
    output_path: Path
    standard_key: str
    standard: dict
    bg_key: str
    params: dict
    preview_mask: Any   # 预览版蒙版 (可选, 全分辨率失败时上采样使用)
    full_mask: Any      # 全分辨率蒙版 (可选, 已缓存就直接用)
    fmt: str = "jpg"        # 输出格式: "jpg" | "png"
    transparent: bool = False   # 透明背景 (仅 png 有效)


class PortraitApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root

        # 读取上次会话配置 (窗口/目录/参数/预设/视图/语言)
        self.config = load_config()
        i18n.set_lang(self.config.get("lang", "zh"))
        self.root.title(tr("人像照片增强工具"))
        geom = self.config.get("window_geometry")
        self.root.geometry(geom if geom else "1280x820")
        self.root.minsize(960, 640)

        # 图片状态
        self.src_path: Path | None = None
        self.original_bgr: np.ndarray | None = None
        self.original_exif: bytes = b""
        self.original_icc = None
        self.preview_bgr: np.ndarray | None = None  # 缩小后的原图
        self._tk_left = None    # 保持引用 (避免被 GC)
        self._tk_right = None
        self.after_id = None    # debounce 用
        self.busy = False
        # 最近使用目录 (文件对话框初始定位)
        self.last_dir: str | None = self.config.get("last_dir")

        # 当前选中的标准
        self.standard_key = "none"
        self.standard_var: tk.StringVar | None = None
        # 右侧预览模式: "cropped" 显示裁剪后效果, "overlay" 显示全图+裁剪框
        self.preview_mode_var: tk.StringVar | None = None

        # 背景换色相关
        self.bg_key = "original"
        self.bg_var: tk.StringVar | None = None
        self.preview_mask: np.ndarray | None = None  # 预览版蒙版 (与 preview_bgr 同尺寸)
        self.full_mask: np.ndarray | None = None     # 原图版蒙版 (按需计算)
        self.mask_computing = False

        # 预览结果缓存 (参数+bg+mask 标识相同时复用, 避免裁剪模式切换重算)
        self._cached_processed: np.ndarray | None = None
        self._cached_key: tuple | None = None
        # 按住对比模式 (按住"对比"按钮临时显示原图)
        self._compare_mode = False

        # 撤销/重做历史 (参数 + 标准 + 底色 的状态栈)
        self._history: list[dict] = []
        self._history_idx = -1
        self._suppress_history = False

        # 视图: split=并排双图, single=单图 A/B 切换
        self.view_mode = self.config.get("view_mode", "split")
        self._single_show = "enhanced"   # 单图模式下当前显示: enhanced / original

        # 预览缩放 / 平移 (两画布同步)
        self._zoom = 1.0
        self._pan_x = 0.0
        self._pan_y = 0.0
        self._drag_last = None

        self._build_ui()
        # 启动 trace (打包时定位)
        try:
            from pathlib import Path as _PP
            self._log_path = _PP(os.environ.get("LOCALAPPDATA", os.path.expanduser("~"))) / "PhotoEnhancer" / "startup.log"
        except Exception:
            self._log_path = None
        self._trace("after _build_ui")
        self._setup_dnd()
        self._trace("after _setup_dnd")
        # 应用上次会话的参数/预设/标准/底色, 并登记退出保存
        self._apply_saved_settings()
        self._record_history()  # 初始状态入栈
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)


    def _trace(self, msg: str):
        if not getattr(self, "_log_path", None):
            return
        try:
            with open(self._log_path, "a", encoding="utf-8") as f:
                import datetime
                f.write(f"[{datetime.datetime.now().isoformat()}] APP: {msg}\n")
        except Exception:
            pass

    def _setup_dnd(self):
        """注册整窗口为拖拽目标. 不可用时静默."""
        if not _DND_AVAILABLE:
            self._trace("_setup_dnd: skipped (not available)")
            return
        try:
            self._trace("_setup_dnd: calling drop_target_register")
            self.root.drop_target_register(DND_FILES)
            self._trace("_setup_dnd: calling dnd_bind")
            self.root.dnd_bind("<<Drop>>", self._on_drop)
            self._trace("_setup_dnd: success")
        except Exception as e:
            self._trace(f"_setup_dnd: FAILED {e!r}")

    def _on_drop(self, event):
        """处理拖入: 单文件 -> 打开; 文件夹 -> 批量对话框; 多文件 -> 批量(临时目录概念暂不支持, 取第一个父目录)."""
        raw = event.data.strip()
        # tkinterdnd2 用 {...} 包裹含空格的路径, 多文件用空格分隔
        paths = []
        import re
        for m in re.finditer(r"\{([^}]*)\}|(\S+)", raw):
            p = (m.group(1) or m.group(2)).strip()
            if p:
                paths.append(Path(p))
        if not paths:
            return
        if len(paths) == 1 and paths[0].is_dir():
            self.batch_process(src_dir=str(paths[0]))
            return
        if len(paths) == 1 and paths[0].is_file():
            self.src_path = paths[0]
            self._load_current_src()
            return
        # 多文件 -> 当作"批量处理它们的共同父目录"或临时收集为列表 -> 走批量
        common_parent = paths[0].parent if paths[0].is_file() else paths[0]
        self.batch_process(src_dir=str(common_parent))

    def _load_current_src(self):
        """从 self.src_path 加载图片到 UI."""
        try:
            bgr, exif, icc = P.load_image_bgr(self.src_path)
        except Exception as e:
            messagebox.showerror(tr("错误"), f"{tr('无法加载图片:')}\n{e}")
            return
        self.original_bgr = bgr
        self.original_exif = exif
        self.original_icc = icc
        h, w = bgr.shape[:2]
        scale = min(1.0, PREVIEW_MAX_DIM / max(h, w))
        if scale < 1.0:
            self.preview_bgr = cv2.resize(
                bgr, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA
            )
        else:
            self.preview_bgr = bgr.copy()
        self.preview_mask = None
        self.full_mask = None
        if self.bg_key != "original":
            self.bg_key = "original"
            if self.bg_var is not None:
                self.bg_var.set("original")
            self._highlight_bg_button("original")
        self._cached_processed = None
        self._cached_key = None
        # 记住目录 + 复位缩放平移
        self.last_dir = str(self.src_path.parent)
        self._reset_zoom(render=False)
        # 启用 bg 按钮 (打开图片前是 disabled)
        if hasattr(self, "bg_buttons"):
            for btn in self.bg_buttons.values():
                btn.config(state="normal")
        self.status.config(text=f"{tr('已加载:')} {self.src_path.name}  ({w}×{h})")
        self._render()

    # ------------------ UI ------------------

    # 视觉配色 (统一)
    COLORS = {
        "bg_main":     "#f5f6f8",   # 整体浅灰背景
        "bg_panel":    "#ffffff",   # 右侧面板
        "bg_canvas":   "#1c1c1c",   # 画布暗背景
        "accent":      "#0078d4",   # 主操作蓝
        "accent_dark": "#005a9e",
        "success":     "#107c10",
        "text_muted":  "#666666",
        "border":      "#dcdce0",
    }

    def _build_ui(self) -> None:
        # ----- 菜单栏 (符合桌面软件习惯) -----
        self._build_menu()

        # ----- 主题 + 全局样式 -----
        style = ttk.Style()
        for t in ("vista", "winnative", "clam"):
            if t in style.theme_names():
                style.theme_use(t)
                break
        style.configure("TButton", padding=6)
        style.configure("Accent.TButton", padding=(14, 8), foreground="white",
                        background=self.COLORS["accent"], font=("", 10, "bold"))
        style.map("Accent.TButton",
                  background=[("active", self.COLORS["accent_dark"])])
        style.configure("Section.TLabelframe", borderwidth=1, relief="solid")
        style.configure("Section.TLabelframe.Label",
                        font=("", 9, "bold"), foreground=self.COLORS["accent"])
        style.configure("Hint.TLabel", foreground=self.COLORS["text_muted"], font=("", 8))

        self.root.configure(bg=self.COLORS["bg_main"])

        # ===== 顶部工具栏 (精简, 只放主要动作) =====
        toolbar = tk.Frame(self.root, bg=self.COLORS["bg_main"], padx=12, pady=8)
        toolbar.pack(side="top", fill="x")

        # 左侧: 文件操作
        ttk.Button(toolbar, text=tr("📁  打开图片  (Ctrl+O)"),
                   command=self.open_file).pack(side="left", padx=(0, 6))
        ttk.Button(toolbar, text=tr("↺  重置参数  (R)"),
                   command=self.reset_params).pack(side="left", padx=2)
        ttk.Separator(toolbar, orient="vertical").pack(side="left", padx=10, fill="y")
        # 预设按钮
        tk.Label(toolbar, text=tr("效果预设:"), bg=self.COLORS["bg_main"],
                 fg=self.COLORS["text_muted"]).pack(side="left", padx=(0, 6))
        ttk.Button(toolbar, text=tr("🌿 自然"), width=10,
                   command=lambda: self.apply_preset("natural")).pack(side="left", padx=1)
        ttk.Button(toolbar, text=tr("⭐ 标准"), width=10,
                   command=lambda: self.apply_preset("standard")).pack(side="left", padx=1)
        ttk.Button(toolbar, text=tr("💎 精修"), width=10,
                   command=lambda: self.apply_preset("heavy")).pack(side="left", padx=1)

        # 右侧: 主操作 (保存/批量) - 突出显示
        self.save_btn = ttk.Button(
            toolbar, text=tr("💾  导出照片  (Ctrl+S)"),
            style="Accent.TButton",
            command=self.save_file,
        )
        self.save_btn.pack(side="right", padx=(10, 0))
        self.multibg_btn = ttk.Button(
            toolbar, text=tr("🎨  一键多底色"),
            command=self.save_multi_bg,
        )
        self.multibg_btn.pack(side="right", padx=4)
        self.batch_btn = ttk.Button(
            toolbar, text=tr("📚  批量处理"),
            command=self.batch_process,
        )
        self.batch_btn.pack(side="right", padx=4)
        target = "en" if i18n.get_lang() == "zh" else "zh"
        self.language_btn = ttk.Button(
            toolbar, text="English" if target == "en" else "中文", width=8,
            command=lambda: self.set_language(target),
        )
        self.language_btn.pack(side="right", padx=4)

        # ===== 主区域: 左预览 / 右控制面板 =====
        main = tk.Frame(self.root, bg=self.COLORS["bg_main"])
        main.pack(side="top", fill="both", expand=True, padx=12, pady=(0, 6))

        # ----- 左侧: 预览区 -----
        preview_outer = tk.Frame(main, bg=self.COLORS["border"], bd=1)
        preview_outer.pack(side="left", fill="both", expand=True)

        # canvas 顶部小工具栏 (预览模式 / 视图 / 缩放)
        canvas_topbar = tk.Frame(preview_outer, bg="#2a2a2a", height=32)
        canvas_topbar.pack(side="top", fill="x")
        canvas_topbar.pack_propagate(False)
        tk.Label(canvas_topbar, text=tr("  📷 预览  "), bg="#2a2a2a", fg="white",
                 font=("", 9, "bold")).pack(side="left")

        self.preview_mode_var = tk.StringVar(value="overlay")
        tk.Label(canvas_topbar, text=tr("裁剪:"), bg="#2a2a2a",
                 fg="#bbb", font=("", 9)).pack(side="left", padx=(14, 4))
        for txt, val in [(tr("全图+框"), "overlay"), (tr("仅裁剪"), "cropped")]:
            rb = tk.Radiobutton(
                canvas_topbar, text=txt, variable=self.preview_mode_var, value=val,
                bg="#2a2a2a", fg="white", activebackground="#3a3a3a",
                selectcolor="#0078d4", borderwidth=0, padx=4,
                command=self._render,
            )
            rb.pack(side="left")

        # 视图切换: 并排 / 单图
        tk.Frame(canvas_topbar, bg="#444", width=1).pack(side="left", fill="y", padx=8, pady=6)
        self.view_toggle_btn = tk.Button(
            canvas_topbar, text=tr("⧉ 单图"), bg="#3a3a3a", fg="white",
            activebackground="#4a4a4a", relief="flat", borderwidth=0, padx=8,
            cursor="hand2", font=("", 9), command=self.toggle_view_mode,
        )
        self.view_toggle_btn.pack(side="left", padx=2)
        # A/B 翻转 (仅单图模式有意义)
        self.ab_btn = tk.Button(
            canvas_topbar, text=tr("A/B 翻转"), bg="#3a3a3a", fg="white",
            activebackground="#4a4a4a", relief="flat", borderwidth=0, padx=8,
            cursor="hand2", font=("", 9), command=self.flip_ab,
        )
        # 按住对比 (按住时右图临时显示原图) —— 从画布挪到按钮, 让画布可自由缩放/平移
        self.compare_btn = tk.Button(
            canvas_topbar, text=tr("👁 按住对比"), bg="#3a3a3a", fg="white",
            activebackground="#4a4a4a", relief="flat", borderwidth=0, padx=8,
            cursor="hand2", font=("", 9),
        )
        self.compare_btn.pack(side="left", padx=2)
        self.compare_btn.bind("<ButtonPress-1>", self._start_compare)
        self.compare_btn.bind("<ButtonRelease-1>", self._end_compare)

        # 缩放控件 (右侧)
        tk.Label(canvas_topbar, text=tr("💡 滚轮缩放·拖动平移·双击复位"),
                 bg="#2a2a2a", fg="#888", font=("", 8)).pack(side="right", padx=10)
        for txt, cmd in [(tr("适应"), self._reset_zoom), ("＋", lambda: self._zoom_by(1.25)),
                         ("－", lambda: self._zoom_by(0.8))]:
            tk.Button(canvas_topbar, text=txt, bg="#3a3a3a", fg="white",
                      activebackground="#4a4a4a", relief="flat", borderwidth=0,
                      padx=8, cursor="hand2", font=("", 9),
                      command=cmd).pack(side="right", padx=1)

        # 左右并列画布
        self.preview_paned = ttk.PanedWindow(preview_outer, orient="horizontal")
        self.preview_paned.pack(fill="both", expand=True)

        self.left_frame = tk.Frame(self.preview_paned, bg=self.COLORS["bg_canvas"])
        tk.Label(self.left_frame, text=tr("原图"), anchor="center",
                 bg="#3c3c3c", fg="white", pady=4,
                 font=("", 10, "bold")).pack(fill="x")
        self.canvas_left = tk.Canvas(self.left_frame, bg=self.COLORS["bg_canvas"],
                                     highlightthickness=0)
        self.canvas_left.pack(fill="both", expand=True)
        self.preview_paned.add(self.left_frame, weight=1)

        self.right_frame = tk.Frame(self.preview_paned, bg=self.COLORS["bg_canvas"])
        self.right_title = tk.Label(self.right_frame, text=tr("增强后"), anchor="center",
                 bg=self.COLORS["accent"], fg="white", pady=4,
                 font=("", 10, "bold"))
        self.right_title.pack(fill="x")
        self.canvas_right = tk.Canvas(self.right_frame, bg=self.COLORS["bg_canvas"],
                                      highlightthickness=0)
        self.canvas_right.pack(fill="both", expand=True)
        self.preview_paned.add(self.right_frame, weight=1)

        self.canvas_left.bind("<Configure>", lambda e: self._schedule_render(immediate=True))
        self.canvas_right.bind("<Configure>", lambda e: self._schedule_render(immediate=True))

        # 缩放 / 平移 (两画布同步) —— 画布左键改为平移, 对比改用按钮
        for cv in (self.canvas_left, self.canvas_right):
            cv.bind("<MouseWheel>", self._on_canvas_wheel)
            cv.bind("<ButtonPress-1>", self._on_pan_start)
            cv.bind("<B1-Motion>", self._on_pan_move)
            cv.bind("<ButtonRelease-1>", self._on_pan_end)
            cv.bind("<Double-Button-1>", lambda e: self._reset_zoom())

        # 单图模式下点画布也可 A/B 翻转 (右键)
        self.canvas_right.bind("<Button-3>", lambda e: self.flip_ab())
        self.canvas_left.bind("<Button-3>", lambda e: self.flip_ab())

        # 显示空状态
        self.root.after(100, self._draw_empty_state)

        # ----- 右侧: 控制面板 (含证件标准/底色/参数, 可滚动) -----
        side_panel_outer = tk.Frame(main, bg=self.COLORS["bg_main"], width=360)
        side_panel_outer.pack(side="right", fill="y", padx=(12, 0))
        side_panel_outer.pack_propagate(False)

        # 可滚动 canvas + frame
        side_canvas = tk.Canvas(side_panel_outer, bg=self.COLORS["bg_main"],
                                highlightthickness=0)
        sb = ttk.Scrollbar(side_panel_outer, orient="vertical", command=side_canvas.yview)
        self.side_inner = tk.Frame(side_canvas, bg=self.COLORS["bg_main"])
        self.side_inner.bind(
            "<Configure>",
            lambda e: side_canvas.configure(scrollregion=side_canvas.bbox("all"))
        )
        side_canvas.create_window((0, 0), window=self.side_inner, anchor="nw",
                                  width=340)
        side_canvas.configure(yscrollcommand=sb.set)
        side_canvas.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

        # 鼠标滚轮: 仅在右侧面板内有效, 不影响画布/全局
        # (用 bind 而非 bind_all, 避免劫持滑块、下拉框等子控件的滚轮)
        def _on_side_wheel(event):
            side_canvas.yview_scroll(int(-event.delta / 120), "units")
            return "break"
        # 绑到面板自身及内部容器 (子控件没绑定时事件会冒泡到这里)
        side_canvas.bind("<MouseWheel>", _on_side_wheel)
        self.side_inner.bind("<MouseWheel>", _on_side_wheel)
        self._on_side_wheel = _on_side_wheel  # 暴露给 _add_slider 等使用

        # ===== 步骤 1: 证件标准 =====
        self._build_section_standard(self.side_inner)

        # ===== 步骤 2: 背景颜色 =====
        self._build_section_background(self.side_inner)

        # ===== 步骤 3: 参数调节 (分组) =====
        self._build_section_params(self.side_inner)

        # ===== 状态栏 =====
        self.status = tk.Label(
            self.root, text=tr("✨ 准备就绪  ·  按 Ctrl+O 或点 📁 打开图片开始"),
            anchor="w", bg="#f0f0f0", fg=self.COLORS["text_muted"],
            padx=12, pady=5, font=("", 9), bd=1, relief="sunken",
        )
        self.status.pack(side="bottom", fill="x")

        # ===== 快捷键 =====
        self.root.bind("<Control-o>", lambda e: self.open_file())
        self.root.bind("<Control-O>", lambda e: self.open_file())
        self.root.bind("<Control-s>", lambda e: self.save_file())
        self.root.bind("<Control-S>", lambda e: self.save_file())
        self.root.bind("<Control-z>", lambda e: self.undo())
        self.root.bind("<Control-Z>", lambda e: self.undo())
        self.root.bind("<Control-y>", lambda e: self.redo())
        self.root.bind("<Control-Y>", lambda e: self.redo())
        self.root.bind("<Control-Shift-Z>", lambda e: self.redo())
        # 缩放快捷键
        self.root.bind("<Control-equal>", lambda e: self._zoom_by(1.25))
        self.root.bind("<Control-plus>", lambda e: self._zoom_by(1.25))
        self.root.bind("<Control-minus>", lambda e: self._zoom_by(0.8))
        self.root.bind("<Control-0>", lambda e: self._reset_zoom())
        # 单键快捷键 (在输入框中时忽略, 避免打断打字)
        self.root.bind("<Key-r>", lambda e: self._key_guard(e, self.reset_params))
        self.root.bind("<Key-R>", lambda e: self._key_guard(e, self.reset_params))
        self.root.bind("<Key-b>", lambda e: self._key_guard(e, self.flip_ab))
        self.root.bind("<Key-B>", lambda e: self._key_guard(e, self.flip_ab))
        self.root.bind("<space>", lambda e: self._key_guard(e, self._toggle_live))
        self.root.bind("<F5>", lambda e: self._render())

    def _key_guard(self, event, fn):
        """单键快捷键: 焦点在输入控件 (Entry/Spinbox/Combobox) 时不触发."""
        w = self.root.focus_get()
        if isinstance(w, (tk.Entry, ttk.Entry, tk.Spinbox, ttk.Spinbox, ttk.Combobox)):
            return
        cls = w.winfo_class() if w is not None else ""
        if cls in ("TEntry", "Entry", "Spinbox", "TSpinbox", "TCombobox"):
            return
        fn()
        return "break"

    def _build_menu(self):
        menubar = tk.Menu(self.root)

        m_file = tk.Menu(menubar, tearoff=0)
        m_file.add_command(label=tr("打开图片…"), accelerator="Ctrl+O", command=self.open_file)
        m_file.add_command(label=tr("导出照片…"), accelerator="Ctrl+S", command=self.save_file)
        m_file.add_command(label=tr("一键多底色…"), command=self.save_multi_bg)
        m_file.add_command(label=tr("批量处理…"), command=self.batch_process)
        m_file.add_separator()
        m_file.add_command(label=tr("退出"), command=self._on_close)
        menubar.add_cascade(label=tr("文件(F)"), menu=m_file)

        m_edit = tk.Menu(menubar, tearoff=0)
        m_edit.add_command(label=tr("撤销"), accelerator="Ctrl+Z", command=self.undo)
        m_edit.add_command(label=tr("重做"), accelerator="Ctrl+Y", command=self.redo)
        m_edit.add_separator()
        m_edit.add_command(label=tr("重置参数"), accelerator="R", command=self.reset_params)
        m_preset = tk.Menu(m_edit, tearoff=0)
        m_preset.add_command(label=tr("🌿 自然"), command=lambda: self.apply_preset("natural"))
        m_preset.add_command(label=tr("⭐ 标准"), command=lambda: self.apply_preset("standard"))
        m_preset.add_command(label=tr("💎 精修"), command=lambda: self.apply_preset("heavy"))
        m_edit.add_cascade(label=tr("效果预设"), menu=m_preset)
        menubar.add_cascade(label=tr("编辑(E)"), menu=m_edit)
        self._menu_edit = m_edit  # 用于动态启用/禁用撤销重做

        m_view = tk.Menu(menubar, tearoff=0)
        m_view.add_command(label=tr("并排 / 单图切换"), accelerator="—", command=self.toggle_view_mode)
        m_view.add_command(label=tr("A/B 翻转 (单图模式)"), accelerator="B", command=self.flip_ab)
        m_view.add_separator()
        m_view.add_command(label=tr("放大"), accelerator="Ctrl++", command=lambda: self._zoom_by(1.25))
        m_view.add_command(label=tr("缩小"), accelerator="Ctrl+-", command=lambda: self._zoom_by(0.8))
        m_view.add_command(label=tr("适应窗口"), accelerator="Ctrl+0", command=self._reset_zoom)
        m_view.add_separator()
        m_view.add_command(label=tr("刷新预览"), accelerator="F5", command=self._render)
        menubar.add_cascade(label=tr("视图(V)"), menu=m_view)

        # 语言 / Language
        m_lang = tk.Menu(menubar, tearoff=0)
        self._lang_var = tk.StringVar(value=i18n.get_lang())
        m_lang.add_radiobutton(label=tr("中文"), value="zh", variable=self._lang_var,
                               command=lambda: self.set_language("zh"))
        m_lang.add_radiobutton(label=tr("English"), value="en", variable=self._lang_var,
                               command=lambda: self.set_language("en"))
        menubar.add_cascade(label=tr("🌐 语言 / Language"), menu=m_lang)

        m_help = tk.Menu(menubar, tearoff=0)
        m_help.add_command(label=tr("快捷键说明"), command=self._show_shortcuts)
        m_help.add_command(label=tr("关于"), command=self._show_about)
        menubar.add_cascade(label=tr("帮助(H)"), menu=m_help)

        self.root.config(menu=menubar)

    def _show_shortcuts(self):
        messagebox.showinfo(tr("快捷键说明"), i18n.shortcuts_text())

    def _show_about(self):
        engine = tr("rembg AI 抠图") if BG.is_rembg_available() else tr("GrabCut 抠图")
        messagebox.showinfo(
            tr("关于 人像照片增强工具"),
            i18n.about_text(engine, str(CONFIG_PATH)),
        )

    def _build_section_standard(self, parent):
        sec = ttk.LabelFrame(parent, text=tr("  📋 步骤 1  证件标准  "),
                             padding=10, style="Section.TLabelframe")
        sec.pack(fill="x", pady=(0, 10), padx=2)

        self.standard_var = tk.StringVar(value=tr(S.STANDARDS["none"]["name"]))
        self._std_name_to_key = {tr(std["name"]): k for k, std in S.STANDARDS.items()}
        std_names = [tr(name) for _, name in S.grouped_choices()]
        self.std_combo = ttk.Combobox(
            sec, textvariable=self.standard_var,
            values=std_names, state="readonly",
        )
        self.std_combo.pack(fill="x", pady=(0, 6))
        self.std_combo.bind("<<ComboboxSelected>>", self._on_standard_change)

        self.spec_label = tk.Label(
            sec, text=tr(S.STANDARDS["none"]["notes"]),
            bg="#fff8e1", fg="#7a5b00", padx=8, pady=6,
            anchor="w", justify="left", wraplength=300,
            font=("", 8), bd=1, relief="flat",
        )
        self.spec_label.pack(fill="x")

    def _build_section_background(self, parent):
        sec = ttk.LabelFrame(parent, text=tr("  🎨 步骤 2  背景颜色 (一键替换)  "),
                             padding=10, style="Section.TLabelframe")
        sec.pack(fill="x", pady=(0, 10), padx=2)

        columns = 2 if i18n.get_lang() == "en" else 4
        grid = tk.Frame(sec, bg=self.COLORS["bg_panel"])
        grid.pack(fill="x")

        self.bg_var = tk.StringVar(value="original")
        self.bg_buttons: dict[str, tk.Button] = {}
        for i, (key, info) in enumerate(BG.BG_PRESETS.items()):
            btn = tk.Button(
                grid, text=tr(info["label"]), width=11, height=2,
                bg=info["hex"],
                fg="#000" if key in ("white", "light_gray", "light_blue") else "#fff",
                relief="flat", borderwidth=2, font=("", 9),
                cursor="hand2", activebackground=info["hex"],
                state="disabled",  # 没打开图片前禁用 (open_file 后启用)
                command=lambda k=key: self._on_bg_change(k),
            )
            btn.grid(row=i // columns, column=i % columns, padx=2, pady=2, sticky="ew")
            self.bg_buttons[key] = btn
        for c in range(columns):
            grid.columnconfigure(c, weight=1)
        self._highlight_bg_button("original")

        # 第二行: 重算 + 引擎
        row2 = tk.Frame(sec, bg=self.COLORS["bg_panel"])
        row2.pack(fill="x", pady=(8, 0))
        ttk.Button(row2, text=tr("🔄 重新抠图"),
                   command=self._recompute_mask).pack(side="left")
        engine = "rembg AI" if BG.is_rembg_available() else "GrabCut"
        tk.Label(row2, text=f"{tr('引擎:')} {engine}", bg=self.COLORS["bg_panel"],
                 fg=self.COLORS["text_muted"], font=("", 8)).pack(side="right")

    def _build_section_params(self, parent):
        # ----- 美颜组 -----
        beauty_sec = ttk.LabelFrame(
            parent, text=tr("  💎 步骤 3  美颜参数  "),
            padding=10, style="Section.TLabelframe",
        )
        beauty_sec.pack(fill="x", pady=(0, 10), padx=2)
        self.params: dict[str, dict] = {}
        for key, label, frm, to, default, step, kind in [
            ("smooth",    "肌肤平滑度", 0,   1.0, 0.3,  0.05, float),
            ("brighten",  "肤色提亮",   0,   25,  4,    1,    int),
            ("warmth",    "暖色调",     0,   15,  2,    1,    int),
            ("desat_red", "去红血丝",   0,   20,  2,    1,    int),
        ]:
            self._add_slider(beauty_sec, key, tr(label), frm, to, default, step, kind)

        # ----- 画质组 -----
        quality_sec = ttk.LabelFrame(
            parent, text=tr("  🎯 画质参数  "),
            padding=10, style="Section.TLabelframe",
        )
        quality_sec.pack(fill="x", pady=(0, 10), padx=2)
        for key, label, frm, to, default, step, kind in [
            ("denoise",  "去噪强度", 0,   30,  5,    1,    int),
            ("sharpen",  "锐化强度", 0,   2.0, 0.6,  0.05, float),
            ("contrast", "对比度",   1.0, 1.5, 1.05, 0.01, float),
        ]:
            self._add_slider(quality_sec, key, tr(label), frm, to, default, step, kind)

        # ----- 输出组 -----
        out_sec = ttk.LabelFrame(
            parent, text=tr("  📦 输出选项  "),
            padding=10, style="Section.TLabelframe",
        )
        out_sec.pack(fill="x", pady=(0, 10), padx=2)
        self._add_slider(out_sec, "quality", tr("JPG 质量"), 80, 100, 95, 1, int)
        # 透明背景 PNG (需已换底色/抠图)
        self.transparent_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            out_sec, text=tr("导出为透明背景 PNG (抠出人像, 背景透明)"),
            variable=self.transparent_var,
        ).pack(fill="x", pady=(6, 0))
        # 实时预览开关
        opt = tk.Frame(out_sec, bg=self.COLORS["bg_panel"])
        opt.pack(fill="x", pady=(8, 0))
        self.live_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(opt, text=tr("实时预览 (Space 切换)"),
                        variable=self.live_var).pack(side="left")
        ttk.Button(opt, text=tr("刷新 (F5)"), command=self._render,
                   width=10).pack(side="right")

    def _toggle_live(self):
        self.live_var.set(not self.live_var.get())
        if self.live_var.get():
            self._render()

    def _start_compare(self, _event=None):
        """按住右侧预览 -> 显示原图便于对比."""
        if self.original_bgr is None:
            return
        self._compare_mode = True
        self._render()

    def _end_compare(self, _event=None):
        if not self._compare_mode:
            return
        self._compare_mode = False
        self._render()

    def _draw_empty_state(self):
        """没打开图片时, canvas 上显示提示."""
        if self.original_bgr is not None:
            return
        any_too_small = False
        for cv in (self.canvas_left, self.canvas_right):
            cw = cv.winfo_width()
            ch = cv.winfo_height()
            if cw <= 50 or ch <= 50:
                # canvas 还没真正布局, 稍后再试
                any_too_small = True
                continue
            cv.delete("all")
            cv.create_text(
                cw // 2, ch // 2 - 20,
                text="📷", fill="#555",
                font=("Segoe UI Emoji", 56),
            )
            cv.create_text(
                cw // 2, ch // 2 + 40,
                text=tr("点击  📁 打开图片  /  按 Ctrl+O  /  直接拖入图片或文件夹"),
                fill="#aaa", font=("Segoe UI", 11),
            )
            cv.create_text(
                cw // 2, ch // 2 + 65,
                text=tr("支持 JPG / PNG / WEBP / TIFF / BMP"),
                fill="#666", font=("Segoe UI", 9),
            )
        # 如果有 canvas 还没布局好, 100ms 后再画一次
        if any_too_small:
            self.root.after(150, self._draw_empty_state)

    def _add_slider(self, parent, key, label, frm, to, default, step, kind):
        row = ttk.Frame(parent)
        row.pack(fill="x", pady=5)

        top = ttk.Frame(row)
        top.pack(fill="x")
        name_lbl = ttk.Label(top, text=label, font=("", 9, "bold"), cursor="hand2")
        name_lbl.pack(side="left")

        var = tk.DoubleVar(value=default)
        svar = tk.StringVar(value=self._fmt(default, kind))
        sync = {"busy": False}   # 防止 var <-> svar 互相触发死循环

        # 数值可直接输入 (Spinbox), 符合修图软件习惯
        spin = ttk.Spinbox(
            top, from_=frm, to=to, increment=step, textvariable=svar,
            width=6, justify="right", font=("Consolas", 9),
        )
        spin.pack(side="right")

        def set_display(v):
            sync["busy"] = True
            svar.set(self._fmt(v, kind))
            sync["busy"] = False

        def commit(v, record=True):
            v = max(frm, min(to, round(v / step) * step))
            sync["busy"] = True
            var.set(v)
            svar.set(self._fmt(v, kind))
            sync["busy"] = False
            self._schedule_render()
            if record:
                self._schedule_history()
            return v

        def on_slide(_val):
            if sync["busy"]:
                return
            v = max(frm, min(to, round(var.get() / step) * step))
            set_display(v)
            self._schedule_render()

        scale = ttk.Scale(row, from_=frm, to=to, variable=var, orient="horizontal",
                          command=on_slide)
        scale.pack(fill="x", pady=(2, 0))
        # 松开滑块 -> 记录一次历史 (拖动过程中不记录, 避免刷屏)
        scale.bind("<ButtonRelease-1>", lambda e: self._record_history())

        def on_spin_commit(_e=None):
            try:
                v = float(svar.get())
            except ValueError:
                set_display(var.get())
                return
            commit(v)
        spin.configure(command=on_spin_commit)
        spin.bind("<Return>", on_spin_commit)
        spin.bind("<FocusOut>", on_spin_commit)

        # 滑块上的滚轮: 调值 (而非滚动右栏)
        def _on_scale_wheel(event):
            delta = step if event.delta > 0 else -step
            commit(var.get() + delta)
            return "break"
        scale.bind("<MouseWheel>", _on_scale_wheel)

        # 双击参数名 -> 复位该项到默认值 (常见修图习惯)
        name_lbl.bind("<Double-Button-1>", lambda e: commit(default))

        self.params[key] = {
            "var": var, "svar": svar, "set_display": set_display,
            "default": default, "step": step, "kind": kind,
            "frm": frm, "to": to,
        }

    def _set_param_display(self, key, v):
        """更新某参数的滑块值 + 数值框显示 (不记录历史)."""
        info = self.params[key]
        info["var"].set(v)
        info["set_display"](v)

    @staticmethod
    def _fmt(v, kind):
        if kind is int:
            return f"{int(round(v))}"
        return f"{v:.2f}"

    # ------------------ 文件操作 ------------------

    def open_file(self):
        path = filedialog.askopenfilename(
            title=tr("选择图片"),
            filetypes=[
                (tr("图片"), "*.jpg *.jpeg *.png *.bmp *.tif *.tiff *.webp"),
                (tr("所有文件"), "*.*"),
            ],
        )
        if not path:
            return
        self.src_path = Path(path)
        self._load_current_src()

    def save_file(self):
        if self.original_bgr is None:
            messagebox.showwarning(tr("提示"), tr("请先打开一张图片"))
            return
        std = S.STANDARDS[self.standard_key]
        transparent = bool(self.transparent_var.get())
        # 默认文件名带标准 key
        suffix = "_enhanced" if self.standard_key == "none" else f"_{self.standard_key}"
        if transparent:
            default_name = self.src_path.stem + suffix + "_透明.png"
            default_ext = ".png"
            filetypes = [(tr("PNG 图片 (透明)"), "*.png"), (tr("所有文件"), "*.*")]
        else:
            default_name = self.src_path.stem + suffix + ".jpg"
            default_ext = ".jpg"
            filetypes = [(tr("JPG 图片"), "*.jpg"), (tr("PNG 图片 (无损)"), "*.png"),
                         (tr("所有文件"), "*.*")]
        out = filedialog.asksaveasfilename(
            title=tr("保存为"),
            initialfile=default_name,
            initialdir=self.last_dir or str(self.src_path.parent),
            defaultextension=default_ext,
            filetypes=filetypes,
        )
        if not out:
            return
        self.last_dir = str(Path(out).parent)

        self.status.config(text=tr("处理全分辨率图片中... 请稍候"))
        self.root.update_idletasks()

        # === 在 UI 线程一次性 snapshot 所有 job 状态 ===
        # 之后后台线程只读这个 ExportJob, 不再访问 self.*, 彻底消除竞态.
        job = self._snapshot_export_job(Path(out))
        threading.Thread(target=self._run_export_job, args=(job,), daemon=True).start()

    def _snapshot_export_job(self, output_path: Path) -> ExportJob:
        """在 UI 线程构造完整不可变快照. 仅在 UI 线程调用 (读 Tk 变量)."""
        std = S.STANDARDS[self.standard_key]
        transparent = bool(self.transparent_var.get())
        fmt = "png" if (output_path.suffix.lower() == ".png" or transparent) else "jpg"
        transparent = transparent and fmt == "png"
        return ExportJob(
            original_bgr=self.original_bgr,
            exif=self.original_exif,
            icc=self.original_icc,
            src_path=self.src_path,
            output_path=output_path,
            standard_key=self.standard_key,
            standard=std,
            bg_key=self.bg_key,
            params=self._get_params(),
            preview_mask=self.preview_mask,
            full_mask=self.full_mask,
            fmt=fmt,
            transparent=transparent,
        )

    def _set_status_safe(self, text: str):
        """从任何线程都可调用, 安全更新状态栏."""
        self.root.after(0, lambda t=text: self.status.config(text=t))

    def _run_export_job(self, job: ExportJob):
        """后台线程入口. 严格只读 job, 不读 self 的可变状态."""
        try:
            # 1. 准备全分辨率蒙版 (优先用 snapshot 中已缓存的)
            full_mask = job.full_mask
            if (job.bg_key != "original" or job.transparent) and full_mask is None:
                self._set_status_safe(tr("对原图全分辨率重新抠图 (rembg AI matting)..."))
                if BG.is_rembg_available():
                    full_mask = BG.compute_mask_rembg(job.original_bgr, alpha_matting=True)
                elif job.preview_mask is not None:
                    full_mask = BG.upscale_mask(job.preview_mask, job.original_bgr.shape)
                else:
                    full_mask = BG.compute_mask(job.original_bgr)
                # 回写到 self.full_mask 只在 UI 当前图仍是 job 的原图时
                def _maybe_cache(m=full_mask):
                    if self.original_bgr is job.original_bgr:
                        self.full_mask = m
                self.root.after(0, _maybe_cache)

            # 2. 增强 (线程安全: 参数从 job 取, 不读 self.params)
            self._set_status_safe(tr("应用增强效果 (去噪/磨皮/锐化)..."))
            # 透明背景导出: 保留前景 RGB (不换底色), mask 作为 alpha 通道
            proc_bg_key = "original" if job.transparent else job.bg_key
            bgr = self._process(job.original_bgr, mask=full_mask,
                                params=job.params, bg_key=proc_bg_key)

            # 3. 按标准裁剪 (透明模式下图像与蒙版用同一裁剪框)
            alpha = None
            if job.transparent:
                if job.standard.get("size_px"):
                    self._set_status_safe(tr("按证件标准裁剪..."))
                    bgr, alpha = S.crop_arrays_to_standard(job.standard, bgr, full_mask)
                else:
                    alpha = full_mask
            elif job.standard.get("size_px"):
                self._set_status_safe(tr("按证件标准裁剪..."))
                bgr = S.crop_to_standard(bgr, job.standard)

            # 4. 编码
            dpi_tuple = ((job.standard["dpi"], job.standard["dpi"])
                         if job.standard.get("dpi") else None)
            rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
            pil = Image.fromarray(rgb)
            if job.fmt == "png":
                self._set_status_safe(tr("编码为无损 PNG..."))
                if job.transparent and alpha is not None:
                    a = alpha
                    if a.dtype != np.uint8:
                        a = np.clip(a * 255.0, 0, 255).astype(np.uint8)
                    if a.shape[:2] != (pil.height, pil.width):
                        a = cv2.resize(a, (pil.width, pil.height),
                                       interpolation=cv2.INTER_LINEAR)
                    pil = pil.convert("RGBA")
                    pil.putalpha(Image.fromarray(a))
                data = S.encode_png(pil, dpi=dpi_tuple, icc=job.icc)
                used_q = 100
            else:
                self._set_status_safe(tr("编码为高质量 JPG..."))
                data, used_q = S.encode_jpg_with_size_limit(
                    pil, max_kb=job.standard.get("max_kb"),
                    base_quality=job.params["quality"],
                    exif=job.exif, icc=job.icc, dpi=dpi_tuple,
                )
            job.output_path.parent.mkdir(parents=True, exist_ok=True)
            job.output_path.write_bytes(data)
            kb = len(data) / 1024

            # 5. 计算 crop 元数据用于显示警告
            crop_result = None
            if job.standard.get("size_px"):
                crop_result = S.compute_crop_result(job.original_bgr, job.standard)

            # 用默认参数捕获快照 (避免闭包后续被覆盖)
            self.root.after(0, lambda p=str(job.output_path), q=used_q, k=kb,
                            s=job.standard, cr=crop_result:
                            self._save_done(p, q, k, s, cr))
        except Exception as e:
            # 立即捕获错误字符串 (Python 在 except 块外会清空 e)
            err_text = f"{type(e).__name__}: {e}"
            self.root.after(0, lambda et=err_text: messagebox.showerror(tr("错误"), et))
            self.root.after(0, lambda: self.status.config(text=tr("保存失败")))

    # ------------------ 共用: 抠图 + 全分辨率处理与编码 ------------------

    def _ensure_full_mask(self, bg_key: str, original_bgr: np.ndarray | None = None,
                          status_cb=None, use_cache: bool = True) -> np.ndarray | None:
        """如需换底色, 准备并(可选)缓存全分辨率蒙版.

        - original_bgr: 默认用 self.original_bgr (UI 上下文);
                        批量处理时显式传入, 避免污染 UI 状态.
        - use_cache: 仅当对当前 UI 图操作时才用/写缓存.
        """
        if bg_key == "original":
            return None
        src = original_bgr if original_bgr is not None else self.original_bgr
        if use_cache and self.full_mask is not None and original_bgr is None:
            return self.full_mask
        if BG.is_rembg_available():
            if status_cb:
                status_cb(tr("对原图全分辨率重新抠图 (rembg AI matting)..."))
            mask = BG.compute_mask_rembg(src, alpha_matting=True)
        elif use_cache and self.preview_mask is not None and original_bgr is None:
            mask = BG.upscale_mask(self.preview_mask, src.shape)
        else:
            mask = BG.compute_mask(src)
        if use_cache and original_bgr is None:
            self.full_mask = mask
        return mask

    def _encode_to_file(self, out_path: Path, original_bgr: np.ndarray,
                        std: dict, bg_key: str, full_mask: np.ndarray | None,
                        params: dict,
                        exif: bytes | None = None, icc=None) -> tuple[int, float]:
        """处理 + 裁剪 + 编码 + 写盘. 返回 (实际质量, 文件 KB).

        exif/icc 默认从 UI 上下文取; 批量处理时显式传入每张图自己的 EXIF.
        """
        if exif is None:
            exif = self.original_exif
        if icc is None:
            icc = self.original_icc
        bgr = self._process(original_bgr, mask=full_mask, params=params, bg_key=bg_key)
        if std.get("size_px"):
            bgr = S.crop_to_standard(bgr, std)
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        pil = Image.fromarray(rgb)
        dpi_tuple = (std["dpi"], std["dpi"]) if std.get("dpi") else None
        data, used_q = S.encode_jpg_with_size_limit(
            pil, max_kb=std.get("max_kb"), base_quality=params["quality"],
            exif=exif, icc=icc, dpi=dpi_tuple,
        )
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(data)
        return used_q, len(data) / 1024

    # ------------------ 一键多底色导出 ------------------

    # 导出哪些底色 (跳过 original / 渐变, 用户多底色场景几乎都要纯色)
    MULTI_BG_KEYS = ("white", "blue", "red", "light_gray")

    def save_multi_bg(self):
        if self.original_bgr is None:
            messagebox.showwarning(tr("提示"), tr("请先打开一张图片"))
            return
        out_dir = filedialog.askdirectory(
            title=tr("选择多底色输出文件夹"),
            initialdir=str(self.src_path.parent),
        )
        if not out_dir:
            return

        std = S.STANDARDS[self.standard_key]
        snapshot_params = self._get_params()

        def task():
            try:
                # 全分辨率蒙版 (强制非 original 计算路径)
                full_mask = self._ensure_full_mask(
                    "white",  # 触发抠图;颜色 key 用什么不影响 mask 本身
                    status_cb=lambda s: self.root.after(0,
                        lambda: self.status.config(text=s)),
                )

                results = []
                total = len(self.MULTI_BG_KEYS)
                for i, bg_key in enumerate(self.MULTI_BG_KEYS, 1):
                    label = tr(BG.BG_PRESETS[bg_key]["label"])
                    self.root.after(0, lambda i=i, label=label: self.status.config(
                        text=f"[{i}/{total}] {tr('正在生成')} {label} ..."))
                    suffix = "_enhanced" if self.standard_key == "none" else f"_{self.standard_key}"
                    fname = f"{self.src_path.stem}{suffix}_{bg_key}.jpg"
                    out_path = Path(out_dir) / fname
                    used_q, kb = self._encode_to_file(
                        out_path, self.original_bgr, std, bg_key, full_mask, snapshot_params,
                    )
                    results.append((bg_key, out_path, used_q, kb))

                def done():
                    lines = [f"✅ {tr(BG.BG_PRESETS[k]['label'])}  →  {p.name}  ({kb:.0f}KB, q={q})"
                             for k, p, q, kb in results]
                    self.status.config(
                    text=f"✅ {tr('多底色导出完成')}: {len(results)} → {out_dir}")
                    messagebox.showinfo(tr("完成"),
                    f"{tr('已生成图片到:')} {len(results)}\n{out_dir}\n\n" + "\n".join(lines))
                self.root.after(0, done)
            except Exception as e:
                err = str(e)
                self.root.after(0, lambda: messagebox.showerror(tr("错误"), err))
                self.root.after(0, lambda: self.status.config(text=tr("多底色导出失败")))

        threading.Thread(target=task, daemon=True).start()

    # ------------------ 批量处理文件夹 ------------------

    SUPPORTED_EXT = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp"}

    def batch_process(self, src_dir: str | None = None):
        """批量处理一个文件夹里的所有图片. 用当前 UI 上的参数/标准/底色."""
        if src_dir is None:
            src_dir = filedialog.askdirectory(
                title=tr("选择要批量处理的文件夹"),
                initialdir=str(self.src_path.parent) if self.src_path else None,
            )
        if not src_dir:
            return
        src_path = Path(src_dir)
        files = sorted(
            p for p in src_path.iterdir()
            if p.is_file() and p.suffix.lower() in self.SUPPORTED_EXT
        )
        if not files:
            messagebox.showinfo(tr("提示"), f"{tr('文件夹中没有图片:')}\n{src_dir}")
            return

        std = S.STANDARDS[self.standard_key]
        snapshot_params = self._get_params()
        snapshot_bg_key = self.bg_key
        out_dir = src_path / "_batch_output"

        dlg = BatchDialog(self.root, total=len(files), out_dir=out_dir,
                          std_name=tr(std["name"]), bg_label=tr(BG.BG_PRESETS[snapshot_bg_key]["label"]))

        def task():
            ok, fail = 0, 0
            for i, src in enumerate(files, 1):
                if dlg.cancelled:
                    break
                try:
                    dlg.set_status(i, src.name, tr("读取中"))
                    bgr, exif, icc = P.load_image_bgr(src)

                    full_mask = None
                    if snapshot_bg_key != "original":
                        dlg.set_status(i, src.name, tr("AI 抠图中"))
                        full_mask = self._ensure_full_mask(
                            snapshot_bg_key, original_bgr=bgr, use_cache=False,
                        )

                    dlg.set_status(i, src.name, tr("增强 + 编码"))
                    suffix = "_enhanced" if self.standard_key == "none" else f"_{self.standard_key}"
                    out_file = out_dir / f"{src.stem}{suffix}.jpg"
                    used_q, kb = self._encode_to_file(
                        out_file, bgr, std, snapshot_bg_key, full_mask,
                        snapshot_params, exif=exif, icc=icc,
                    )
                    dlg.log(f"[{i}/{len(files)}] ✅ {src.name}  ({kb:.0f}KB, q={used_q})")
                    ok += 1
                except Exception as e:
                    dlg.log(f"[{i}/{len(files)}] ❌ {src.name}: {e}")
                    fail += 1
                finally:
                    dlg.advance()

            dlg.finish(ok=ok, fail=fail, cancelled=dlg.cancelled)

        threading.Thread(target=task, daemon=True).start()

    def _save_done(self, out, used_q, kb, std, crop_result=None):
        size_info = f"{kb:.0f} KB"
        if std.get("size_px"):
            size_info += f" · {std['size_px'][0]}×{std['size_px'][1]} px"
        size_info += f" · {tr('JPG质量')} {used_q}"

        warnings = crop_result.warnings if crop_result else []
        status_text = f"{tr('✅ 已保存:')} {out}  ({size_info})"
        if warnings:
            status_text += f"  ⚠ {len(warnings)}"
        self.status.config(text=status_text)

        msg = f"{tr('已保存:')}\n{out}\n\n{size_info}"
        if warnings:
            msg += "\n\n" + "\n".join(warnings)
            messagebox.showwarning(tr("已保存 (有警告)"), msg)
        else:
            messagebox.showinfo(tr("完成"), msg)

    # ------------------ 参数 / 预设 ------------------

    def reset_params(self):
        for k, info in self.params.items():
            self._set_param_display(k, info["default"])
        self._render()
        self._record_history()

    def apply_preset(self, name: str):
        presets = {
            "natural":  dict(denoise=3,  smooth=0.15, brighten=2, warmth=1, desat_red=1, sharpen=0.4, contrast=1.03, quality=95),
            "standard": dict(denoise=5,  smooth=0.30, brighten=4, warmth=2, desat_red=2, sharpen=0.6, contrast=1.05, quality=95),
            "heavy":    dict(denoise=10, smooth=0.65, brighten=8, warmth=4, desat_red=5, sharpen=0.8, contrast=1.10, quality=98),
        }
        for k, v in presets[name].items():
            self._set_param_display(k, v)
        self._last_preset = name
        self._render()
        self._record_history()

    def _get_params(self) -> dict:
        out = {}
        for k, info in self.params.items():
            v = info["var"].get()
            out[k] = int(round(v)) if info["kind"] is int else float(v)
        return out

    # ------------------ 撤销 / 重做 ------------------

    def _capture_state(self) -> dict:
        return {
            "params": self._get_params(),
            "standard_key": self.standard_key,
            "bg_key": self.bg_key,
        }

    def _schedule_history(self):
        """debounce 记录历史 (滑块拖动/数值输入连续变化时合并成一次)."""
        if getattr(self, "_hist_after", None):
            self.root.after_cancel(self._hist_after)
        self._hist_after = self.root.after(400, self._record_history)

    def _record_history(self):
        if self._suppress_history:
            return
        if getattr(self, "_hist_after", None):
            self.root.after_cancel(self._hist_after)
            self._hist_after = None
        state = self._capture_state()
        if 0 <= self._history_idx < len(self._history):
            if self._history[self._history_idx] == state:
                return  # 与当前状态相同, 不重复记录
        # 截断 redo 分支
        del self._history[self._history_idx + 1:]
        self._history.append(state)
        # 限制历史长度
        if len(self._history) > 100:
            self._history.pop(0)
        self._history_idx = len(self._history) - 1
        self._update_undo_menu()

    def _restore_state(self, state: dict):
        self._suppress_history = True
        try:
            for k, v in state["params"].items():
                if k in self.params:
                    self._set_param_display(k, v)
            # 标准
            self.standard_key = state["standard_key"]
            std = S.STANDARDS[self.standard_key]
            if self.standard_var is not None:
                self.standard_var.set(tr(std["name"]))
                self.spec_label.config(text=tr(std["notes"]))
            # 底色
            self.bg_key = state["bg_key"]
            if self.bg_var is not None:
                self.bg_var.set(self.bg_key)
            self._highlight_bg_button(self.bg_key)
        finally:
            self._suppress_history = False
        # 底色若需要蒙版, 触发计算
        if self.bg_key != "original" and self.preview_bgr is not None and self.preview_mask is None:
            self._compute_mask_async(then_render=True)
        else:
            self._render()

    def undo(self):
        if self._history_idx <= 0:
            self.status.config(text=tr("已经是最早状态, 无法再撤销"))
            return
        self._history_idx -= 1
        self._restore_state(self._history[self._history_idx])
        self._update_undo_menu()
        self.status.config(text=f"{tr('↶ 已撤销')}  ({self._history_idx + 1}/{len(self._history)})")

    def redo(self):
        if self._history_idx >= len(self._history) - 1:
            self.status.config(text=tr("已经是最新状态, 无法重做"))
            return
        self._history_idx += 1
        self._restore_state(self._history[self._history_idx])
        self._update_undo_menu()
        self.status.config(text=f"{tr('↷ 已重做')}  ({self._history_idx + 1}/{len(self._history)})")

    def _update_undo_menu(self):
        m = getattr(self, "_menu_edit", None)
        if m is None:
            return
        try:
            m.entryconfig(0, state="normal" if self._history_idx > 0 else "disabled")
            m.entryconfig(1, state="normal" if self._history_idx < len(self._history) - 1 else "disabled")
        except Exception:
            pass

    # ------------------ 预览缩放 / 平移 ------------------

    def _clamp_zoom(self, z):
        return max(1.0, min(8.0, z))

    def _on_canvas_wheel(self, event):
        if self.preview_bgr is None:
            return "break"
        old = self._zoom
        factor = 1.15 if event.delta > 0 else 1 / 1.15
        self._zoom = self._clamp_zoom(self._zoom * factor)
        if self._zoom == old:
            return "break"
        # 以光标为中心缩放: 调整 pan 使光标下的点保持不动
        cw = event.widget.winfo_width()
        ch = event.widget.winfo_height()
        ratio = self._zoom / old
        cx = event.x - cw / 2
        cy = event.y - ch / 2
        self._pan_x = (self._pan_x - cx) * ratio + cx
        self._pan_y = (self._pan_y - cy) * ratio + cy
        self._render()
        return "break"

    def _on_pan_start(self, event):
        self._drag_last = (event.x, event.y)
        self._drag_moved = False

    def _on_pan_move(self, event):
        if self._drag_last is None or self.preview_bgr is None:
            return
        dx = event.x - self._drag_last[0]
        dy = event.y - self._drag_last[1]
        if abs(dx) + abs(dy) > 2:
            self._drag_moved = True
        self._pan_x += dx
        self._pan_y += dy
        self._drag_last = (event.x, event.y)
        self._render()

    def _on_pan_end(self, event):
        self._drag_last = None

    def _zoom_by(self, factor):
        if self.preview_bgr is None:
            return
        self._zoom = self._clamp_zoom(self._zoom * factor)
        if self._zoom == 1.0:
            self._pan_x = self._pan_y = 0.0
        self._render()

    def _reset_zoom(self, render=True):
        self._zoom = 1.0
        self._pan_x = 0.0
        self._pan_y = 0.0
        if render and self.preview_bgr is not None:
            self._render()

    # ------------------ 视图: 并排 / 单图 A/B ------------------

    def toggle_view_mode(self):
        self.view_mode = "single" if self.view_mode == "split" else "split"
        self._update_view_mode()

    def _update_view_mode(self):
        if not hasattr(self, "preview_paned"):
            return
        if self.view_mode == "single":
            # 只保留一个画布 (右), 隐藏左画布
            try:
                self.preview_paned.forget(self.left_frame)
            except Exception:
                pass
            self.view_toggle_btn.config(text=tr("⧉ 并排"))
            self.ab_btn.pack(side="left", padx=2, after=self.view_toggle_btn)
        else:
            # 恢复左画布
            try:
                self.preview_paned.insert(0, self.left_frame, weight=1)
            except Exception:
                try:
                    self.preview_paned.add(self.left_frame, weight=1)
                except Exception:
                    pass
            self.view_toggle_btn.config(text=tr("⧉ 单图"))
            self.ab_btn.pack_forget()
            self._single_show = "enhanced"
        self._render()

    def flip_ab(self):
        if self.view_mode != "single":
            self.status.config(text=tr("A/B 翻转仅在单图模式可用 (点「⧉ 单图」切换)"))
            return
        self._single_show = "original" if self._single_show == "enhanced" else "enhanced"
        self._render()

    # ------------------ 语言切换 ------------------

    def set_language(self, lang: str):
        """切换界面语言 (zh/en): 保存状态 -> 重建全部 UI -> 恢复状态.

        图片/蒙版/历史等内部数据都用与语言无关的 key 存储, 因此重建后可完整恢复.
        """
        lang = "en" if str(lang).lower().startswith("en") else "zh"
        if lang == i18n.get_lang():
            return

        # 保存当前状态 (全部是语言无关的内部值)
        saved = {
            "params": self._get_params(),
            "standard_key": self.standard_key,
            "bg_key": self.bg_key,
            "view_mode": self.view_mode,
            "single_show": self._single_show,
            "live": self.live_var.get() if hasattr(self, "live_var") else True,
            "transparent": self.transparent_var.get() if hasattr(self, "transparent_var") else False,
            "preview_mode": self.preview_mode_var.get() if self.preview_mode_var else "overlay",
            "zoom": self._zoom,
            "pan": (self._pan_x, self._pan_y),
            "history": self._history,
            "history_idx": self._history_idx,
        }

        i18n.set_lang(lang)
        self.root.title(tr("人像照片增强工具"))

        # 销毁并重建整套 UI (菜单栏 + 主体); _build_ui 会重新调度空状态绘制
        for w in list(self.root.winfo_children()):
            w.destroy()
        self._build_ui()
        self._setup_dnd()

        # 恢复控件状态 (不记录历史)
        self._suppress_history = True
        try:
            for k, v in saved["params"].items():
                if k in self.params:
                    self._set_param_display(k, v)
            self.standard_key = saved["standard_key"]
            std = S.STANDARDS[self.standard_key]
            if self.standard_var is not None:
                self.standard_var.set(tr(std["name"]))
                self.spec_label.config(text=tr(std["notes"]))
            self.bg_key = saved["bg_key"]
            if self.bg_var is not None:
                self.bg_var.set(self.bg_key)
            self._highlight_bg_button(self.bg_key)
            if hasattr(self, "live_var"):
                self.live_var.set(saved["live"])
            if hasattr(self, "transparent_var"):
                self.transparent_var.set(saved["transparent"])
            if self.preview_mode_var is not None:
                self.preview_mode_var.set(saved["preview_mode"])
            self.view_mode = saved["view_mode"]
            self._single_show = saved["single_show"]
            self._zoom = saved["zoom"]
            self._pan_x, self._pan_y = saved["pan"]
        finally:
            self._suppress_history = False

        # 历史栈语言无关, 直接还原
        self._history = saved["history"]
        self._history_idx = saved["history_idx"]
        if hasattr(self, "_lang_var"):
            self._lang_var.set(lang)

        # 已打开图片则启用底色按钮 (新建时默认 disabled)
        if self.original_bgr is not None and hasattr(self, "bg_buttons"):
            for btn in self.bg_buttons.values():
                btn.config(state="normal")

        self._update_undo_menu()
        self._update_view_mode()   # 若有图片会触发 _render; 无图则 _build_ui 已调度空状态

        # 持久化语言选择
        try:
            save_config(self._gather_config())
        except Exception:
            pass

    # ------------------ 配置持久化 ------------------

    def _apply_saved_settings(self):
        cfg = self.config
        # 参数
        saved = cfg.get("params")
        if isinstance(saved, dict):
            self._suppress_history = True
            for k, v in saved.items():
                if k in self.params:
                    self._set_param_display(k, v)
            self._suppress_history = False
        # 标准
        sk = cfg.get("standard_key")
        if sk in S.STANDARDS:
            self.standard_key = sk
            self.standard_var.set(tr(S.STANDARDS[sk]["name"]))
            self.spec_label.config(text=tr(S.STANDARDS[sk]["notes"]))
        # 实时预览 / 透明底
        if "live" in cfg:
            self.live_var.set(bool(cfg["live"]))
        if "transparent" in cfg:
            self.transparent_var.set(bool(cfg["transparent"]))
        # 视图模式
        self._update_view_mode()

    def _gather_config(self) -> dict:
        try:
            geom = self.root.winfo_geometry()
        except Exception:
            geom = None
        return {
            "window_geometry": geom,
            "last_dir": self.last_dir,
            "params": self._get_params(),
            "standard_key": self.standard_key,
            "view_mode": self.view_mode,
            "live": bool(self.live_var.get()) if hasattr(self, "live_var") else True,
            "transparent": bool(self.transparent_var.get()) if hasattr(self, "transparent_var") else False,
            "lang": i18n.get_lang(),
        }

    def _on_close(self):
        try:
            save_config(self._gather_config())
        except Exception:
            pass
        self.root.destroy()

    # ------------------ 处理 + 渲染 ------------------

    def _process(self, bgr: np.ndarray, mask: np.ndarray | None = None,
                 params: dict | None = None, bg_key: str | None = None) -> np.ndarray:
        """处理图片. params/bg_key 优先用传入值 (线程安全), 否则从 self 读 (主线程)."""
        if params is None:
            params = self._get_params()  # 仅在主线程安全
        if bg_key is None:
            bg_key = self.bg_key
        p = params
        # 预览阶段降级: NlMeans 太慢, preview 时把 denoise 限制为 ≤3 (保存仍用真实值)
        cache_eligible = (bgr is self.preview_bgr)
        if cache_eligible and p["denoise"] > 3:
            p = {**p, "denoise": 3}
        if cache_eligible:
            mask_id = id(mask) if mask is not None else 0
            key = (id(bgr), tuple(sorted(p.items())), bg_key, mask_id)
            if self._cached_key == key and self._cached_processed is not None:
                return self._cached_processed

        out = P.denoise(bgr, strength=p["denoise"])
        out = P.smooth_skin(out, strength=p["smooth"])
        out = P.enhance_skin_tone(
            out, brighten=p["brighten"], warmth=p["warmth"], desaturate_red=p["desat_red"]
        )
        out = P.sharpen(out, strength=p["sharpen"])
        out = P.adjust_contrast(out, factor=p["contrast"])
        # 换底色 (如果选了非 original 且有蒙版)
        if bg_key != "original" and mask is not None:
            out = BG.replace_background(out, mask, bg_key)

        if cache_eligible:
            self._cached_processed = out
            self._cached_key = key
        return out

    # ------------------ 背景换色 ------------------

    def _highlight_bg_button(self, key: str):
        for k, btn in self.bg_buttons.items():
            if k == key:
                btn.config(relief="solid", borderwidth=3, highlightthickness=0)
            else:
                btn.config(relief="flat", borderwidth=2)

    def _on_bg_change(self, key: str):
        self.bg_var.set(key)
        self.bg_key = key
        self._highlight_bg_button(key)
        self._record_history()
        if self.preview_bgr is None:
            return
        # 选了非 original 但还没有蒙版 → 异步计算
        if key != "original" and self.preview_mask is None:
            self._compute_mask_async(then_render=True)
        else:
            self._render()

    def _recompute_mask(self):
        """强制重算蒙版 (用户手动触发)."""
        if self.preview_bgr is None:
            messagebox.showinfo(tr("提示"), tr("请先打开图片"))
            return
        self.preview_mask = None
        self.full_mask = None
        self._compute_mask_async(then_render=True)

    def _compute_mask_async(self, then_render: bool = True):
        if self.mask_computing:
            return
        self.mask_computing = True
        engine = tr("AI 抠图") if BG.is_rembg_available() else tr("GrabCut")
        self.status.config(text=f"{tr('正在计算抠图蒙版')} ({engine})... {tr('请稍候')}")

        # === 关键: snapshot 当前 preview_bgr 的引用 ===
        # 如果计算过程中用户开了新图, 算出来的 mask 就是旧图的, 不能套到新图上
        target_preview = self.preview_bgr

        def task():
            try:
                mask = BG.compute_mask(target_preview)

                def done():
                    self.mask_computing = False
                    # 仅当 UI 上的预览图仍是我们当时算的那张, 才赋值
                    if self.preview_bgr is target_preview:
                        self.preview_mask = mask
                        self.status.config(text=tr("✅ 蒙版已生成, 现在可以一键换底色"))
                        if then_render:
                            self._render()
                    else:
                        # 用户中途开了新图, 老 mask 作废
                        self.status.config(text=tr("蒙版已过期 (用户已切换图片), 已丢弃"))
                self.root.after(0, done)
            except Exception as e:
                err = f"{type(e).__name__}: {e}"
                def fail():
                    self.mask_computing = False
                    messagebox.showerror(tr("抠图失败"), err)
                    self.status.config(text=tr("蒙版生成失败"))
                self.root.after(0, fail)

        threading.Thread(target=task, daemon=True).start()

    def _schedule_render(self, immediate: bool = False):
        if not immediate and not self.live_var.get():
            return
        if self.after_id:
            self.root.after_cancel(self.after_id)
        delay = 50 if immediate else 200
        self.after_id = self.root.after(delay, self._render)

    def _render(self):
        if self.preview_bgr is None or self.busy:
            return
        self.busy = True
        try:
            single = self.view_mode == "single"
            oh, ow = self.original_bgr.shape[:2]

            # --- 左: 原图 (仅并排模式) ---
            if not single:
                left_label = f"{tr('原图')}  {ow}×{oh} px  ({ow/oh:.2f} : 1)"
                self._draw(self.canvas_left, self.preview_bgr, "_tk_left", left_label)

            # --- 单图模式 · 显示原图 (A) ---
            if single and self._single_show == "original":
                self._draw(self.canvas_right, self.preview_bgr, "_tk_right",
                           f"🅰 {tr('原图')}  {ow}×{oh} px  ({ow/oh:.2f} : 1)")
                if self.src_path:
                    self.status.config(text=f"{self.src_path.name}  |  {tr('单图模式 · 显示【原图 A】 · 点「⇄ A/B」切换')}")
                return

            # --- 右: 增强后 (带换底色 + 标准裁剪) ---
            # 按住对比时, 右侧直接用原图代替, 但裁剪框/标签仍按当前选择显示
            if self._compare_mode:
                base = self.preview_bgr
                t0 = time.time()
            else:
                t0 = time.time()
                base = self._process(self.preview_bgr, mask=self.preview_mask)
            processed = base
            std = S.STANDARDS[self.standard_key]
            mode = self.preview_mode_var.get() if self.preview_mode_var else "overlay"

            if std.get("size_px"):
                tw, th = std["size_px"]
                ratio_str = f"{tw/th:.2f} : 1"
                if mode == "cropped":
                    processed = S.crop_to_standard(processed, std)
                    right_label = f"{tr('裁剪后')}  {tw}×{th} px  ({ratio_str})  · {tr(std['name'])}"
                else:
                    processed = S.draw_crop_overlay(processed, std)
                    right_label = f"{tr('增强后')}  {tr('绿框=裁剪范围 →')} {tw}×{th} px ({ratio_str})"
            else:
                right_label = f"{tr('增强后')}  {ow}×{oh} px  ({ow/oh:.2f} : 1)"

            if self._compare_mode:
                right_label = tr("🔍 对比中 (松开恢复)") + "  " + right_label
            elif self.bg_key != "original":
                right_label += f"  · {tr(BG.BG_PRESETS[self.bg_key]['label'])}"

            if single and not self._compare_mode:
                right_label = "🅱 " + right_label

            elapsed_ms = int((time.time() - t0) * 1000)
            self._draw(self.canvas_right, processed, "_tk_right", right_label)

            if self.src_path and not self._compare_mode:
                std_info = tr(std["name"]) if self.standard_key != "none" else tr("无裁剪")
                base_text = f"{self.src_path.name}  |  {tr('预览')} {elapsed_ms} ms  |  {tr('标准:')} {std_info}  |  {tr('背景:')} {tr(BG.BG_PRESETS[self.bg_key]['label'])}"
                # 如果选了标准, 计算并显示警告 (无人脸/多人脸/分辨率不足)
                if std.get("size_px"):
                    cr = S.compute_crop_result(self.preview_bgr, std)
                    if cr and cr.warnings:
                        base_text = "⚠ " + " · ".join(cr.warnings)
                self.status.config(text=base_text)
        finally:
            self.busy = False

    def _on_standard_change(self, _event=None):
        name = self.standard_var.get()
        self.standard_key = self._std_name_to_key.get(name, "none")
        std = S.STANDARDS[self.standard_key]
        self.spec_label.config(text=tr(std["notes"]))
        self._render()
        self._record_history()

    def _draw(self, canvas: tk.Canvas, bgr: np.ndarray, attr: str, label: str = ""):
        h_img, w_img = bgr.shape[:2]
        cw = max(1, canvas.winfo_width())
        ch = max(1, canvas.winfo_height())

        # === 等比缩放 (适应窗口) × 用户缩放倍数 ===
        avail_w = max(1, cw - 16)
        avail_h = max(1, ch - 32)
        base_scale = min(avail_w / w_img, avail_h / h_img)
        scale = base_scale * self._zoom
        # 防止放大后像素过大 (内存/性能保护)
        max_side = 4096
        if max(w_img, h_img) * scale > max_side:
            scale = max_side / max(w_img, h_img)
        new_w = max(1, int(w_img * scale))
        new_h = max(1, int(h_img * scale))

        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        pil = Image.fromarray(rgb)
        if (new_w, new_h) != pil.size:
            resample = LANCZOS if scale < 1 else Image.NEAREST if scale > 3 else LANCZOS
            pil = pil.resize((new_w, new_h), resample)

        tk_img = ImageTk.PhotoImage(pil)
        setattr(self, attr, tk_img)  # 防 GC

        canvas.delete("all")
        # 图片中心 = 画布中心 + 平移偏移
        img_cx = cw / 2 + self._pan_x
        img_cy = ch / 2 + self._pan_y
        canvas.create_image(img_cx, img_cy, image=tk_img)

        # === 顶部尺寸/比例标签 (黑底白字) ===
        if label:
            if self._zoom != 1.0:
                label = f"{label}   🔍{self._zoom:.1f}×"
            text_id = canvas.create_text(
                cw // 2, 12, text=label, fill="white",
                font=("Segoe UI", 9, "bold"), anchor="center",
            )
            bb = canvas.bbox(text_id)
            if bb:
                canvas.create_rectangle(
                    bb[0] - 8, bb[1] - 3, bb[2] + 8, bb[3] + 3,
                    fill="#1a1a1a", outline="#0078d4",
                )
                canvas.tag_raise(text_id)


class BatchDialog:
    """简单的批量处理进度对话框: 进度条 + 日志 + 取消 + 完成后展示统计."""

    def __init__(self, parent, total: int, out_dir: Path,
                 std_name: str, bg_label: str) -> None:
        self.cancelled = False
        self.total = total
        self.out_dir = out_dir

        self.win = tk.Toplevel(parent)
        self.win.title(tr("批量处理"))
        self.win.geometry("640x440")
        self.win.transient(parent)
        self.win.protocol("WM_DELETE_WINDOW", self._on_cancel)

        header = tk.Frame(self.win, bg="#f5f6f8", padx=12, pady=10)
        header.pack(fill="x")
        tk.Label(header, text=f"📚 {tr('批量处理')}  ·  {tr('共')} {total} {tr('张')}",
                 font=("", 11, "bold"), bg="#f5f6f8").pack(anchor="w")
        tk.Label(header, text=f"{tr('标准:')} {std_name}  ·  {tr('底色:')} {bg_label}",
                 fg="#666", bg="#f5f6f8").pack(anchor="w")
        tk.Label(header, text=f"{tr('输出:')} {out_dir}",
                 fg="#666", bg="#f5f6f8", wraplength=600,
                 justify="left").pack(anchor="w")

        # 进度条
        self.progress = ttk.Progressbar(self.win, maximum=total, mode="determinate")
        self.progress.pack(fill="x", padx=12, pady=(0, 4))
        self.status_lbl = tk.Label(self.win, text=tr("准备..."),
                                   anchor="w", fg="#0066cc", font=("", 9))
        self.status_lbl.pack(fill="x", padx=12, pady=(0, 8))

        # 日志区
        log_frame = tk.Frame(self.win)
        log_frame.pack(fill="both", expand=True, padx=12, pady=(0, 8))
        self.log_text = tk.Text(log_frame, height=15, wrap="none",
                                font=("Consolas", 9), bg="#1c1c1c", fg="#dcdcdc")
        sb = ttk.Scrollbar(log_frame, command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=sb.set)
        self.log_text.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

        # 按钮
        btnbar = tk.Frame(self.win)
        btnbar.pack(fill="x", padx=12, pady=(0, 12))
        self.cancel_btn = ttk.Button(btnbar, text=tr("❌ 取消"), command=self._on_cancel)
        self.cancel_btn.pack(side="right")
        self.open_btn = ttk.Button(btnbar, text=tr("📂 打开输出文件夹"),
                                   command=self._open_out, state="disabled")
        self.open_btn.pack(side="right", padx=(0, 8))

    def _on_cancel(self):
        if self.cancelled:
            self.win.destroy()
            return
        self.cancelled = True
        self.status_lbl.config(text=tr("正在取消... (当前图处理完后停止)"), fg="#d83b01")
        self.cancel_btn.config(text=tr("❌ 关闭"))

    def _open_out(self):
        try:
            import os
            os.startfile(str(self.out_dir))  # Windows only
        except Exception:
            pass

    def set_status(self, idx: int, name: str, stage: str):
        def _():
            self.status_lbl.config(text=f"[{idx}/{self.total}] {name}  —  {stage}")
        self.win.after(0, _)

    def advance(self):
        def _():
            self.progress["value"] = min(self.total, self.progress["value"] + 1)
        self.win.after(0, _)

    def log(self, msg: str):
        def _():
            self.log_text.insert("end", msg + "\n")
            self.log_text.see("end")
        self.win.after(0, _)

    def finish(self, ok: int, fail: int, cancelled: bool):
        def _():
            tail = tr("(已取消)") if cancelled else tr("(完成)")
            self.status_lbl.config(
                text=f"{tail}  {tr('成功')} {ok}  ·  {tr('失败')} {fail}",
                fg="#107c10" if fail == 0 and not cancelled else "#d83b01",
            )
            self.cancel_btn.config(text=tr("✕ 关闭"))
            self.open_btn.config(state="normal")
            self.cancelled = True
        self.win.after(0, _)


def main():
    # 启动诊断日志 (打包成 exe 时定位崩溃)
    import os, traceback, datetime
    log_dir = Path(os.environ.get("LOCALAPPDATA", os.path.expanduser("~"))) / "PhotoEnhancer"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "startup.log"

    def trace(msg: str):
        try:
            with open(log_path, "a", encoding="utf-8") as f:
                f.write(f"[{datetime.datetime.now().isoformat()}] {msg}\n")
        except Exception:
            pass

    trace("=" * 40)
    trace(f"main() start, dnd={_DND_AVAILABLE}, frozen={getattr(sys, 'frozen', False)}")
    try:
        if _DND_AVAILABLE:
            trace("creating TkinterDnD.Tk()")
            root = TkinterDnD.Tk()
        else:
            trace("creating tk.Tk()")
            root = tk.Tk()
        trace("Tk root created OK")
        try:
            root.iconbitmap(default="")
        except Exception:
            pass
        trace("creating PortraitApp")
        PortraitApp(root)
        trace("PortraitApp created, entering mainloop")
        root.mainloop()
        trace("mainloop returned normally")
    except Exception:
        trace("UNCAUGHT EXCEPTION:\n" + traceback.format_exc())
        # 在 exe 模式没有控制台, 至少把错误以 messagebox 弹出
        try:
            from tkinter import messagebox as _mb
            _mb.showerror("PhotoEnhancer 启动失败 / Startup failed",
                          f"错误日志 / Log: {log_path}\n\n" + traceback.format_exc()[:1500])
        except Exception:
            pass
        raise


if __name__ == "__main__":
    main()
