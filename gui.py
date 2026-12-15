# ============================================================
# gui.py - CODE V 优化控制台界面（全中文，Win11 风格）
#
# 界面上的参数全部使用完整中文名称，不再用 EFL/MXC 这类缩写
# 当标题；CODE V 命令由程序在后台生成。
# ============================================================
import os
import sys
import json
import queue
import glob
import tkinter as tk
from tkinter import ttk, scrolledtext, messagebox, filedialog

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from themes import THEME
import config
from logger import Logger
from cv_session import CVSession
from optimizer import Optimizer
import seq_builder

CONFIG_FILE = os.path.join(config.PROJECT_DIR, "gui_config.json")

_TITLE = "CODE V 优化控制台 v2.0  |  自动优化"


class CodeVGUI:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title(_TITLE)

        # 窗口尺寸固定，每次强制主屏居中（不记忆位置——本机双屏，
        # 记忆过的位置曾落到屏幕外导致“看起来打不开”）
        self.root.geometry("1280x800")
        self.root.update_idletasks()
        try:
            sw = self.root.winfo_screenwidth()
            sh = self.root.winfo_screenheight()
            x = max(0, (sw - 1280) // 2)
            y = max(0, (sh - 800) // 2 - 20)
            self.root.geometry(f"1280x800+{x}+{y}")
        except Exception:
            pass

        self._saved = self._load_config()
        self.vars = {}
        self.bool_vars = {}
        self.last_report = ""
        self.last_len = ""
        self.last_raw_len = ""

        self.msg_queue = queue.Queue()
        self.logger = Logger(
            config.LOG_FILE,
            gui_callback=lambda line: self.msg_queue.put(line))
        self.session = CVSession(
            progid=config.PROGID,
            # 工作目录必须是纯英文；C:\CVUSER 同时是镜头交换目录
            starting_dir=getattr(config, "LENS_DIR", "C:\\CVUSER"),
            ascii_fallback_dir=getattr(config, "LENS_DIR", "C:\\CVUSER"),
            batch_exe=config.CODEV_EXE,
            batch_timeout_s=config.COMMAND_TIMEOUT_MS // 1000,
            prefer_batch=getattr(config, "PREFER_BATCH", False),
            command_timeout_ms=config.COMMAND_TIMEOUT_MS,
            max_text_buffer=config.MAX_TEXT_BUFFER,
            logger=self.logger,
        )
        self.optimizer = Optimizer(self.session, self.logger)

        # 镜头目录 / 结果目录启动时建好
        for path in (config.LENS_DIR,
                     getattr(config, "OUTPUT_DIR", config.PROJECT_DIR),
                     getattr(config, "OUTPUT_LENS_DIR",
                             os.path.join(config.OUTPUT_DIR, "lens"))):
            try:
                os.makedirs(path, exist_ok=True)
            except Exception:
                pass

        self._build_style()
        self._build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(100, self._poll_log)

    # ---------- 配置存取 ----------

    def _load_config(self):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _save_config(self):
        # 只保存参数，不保存窗口位置（防止双屏位置错乱）
        data = {k: v.get() for k, v in self.vars.items()}
        data.update({k: ("1" if v.get() else "0")
                     for k, v in self.bool_vars.items()})
        try:
            data["extra_constraints"] = self.txt_constraints.get(
                "1.0", tk.END).strip()
        except Exception:
            pass
        try:
            with open(CONFIG_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    # ---------- 控件工厂 ----------

    def _new_var(self, key, default=None):
        value = self._saved.get(key, config.DEFAULTS.get(key, ""))
        if default is not None and value == "":
            value = default
        var = tk.StringVar(value=str(value))
        self.vars[key] = var
        return var

    def _new_bool(self, key):
        value = str(self._saved.get(
            key, config.DEFAULTS.get(key, "0"))).strip().lower()
        var = tk.IntVar(value=1 if value in (
            "1", "true", "yes", "y", "on", "是", "开") else 0)
        self.bool_vars[key] = var
        return var

    def _row(self, parent, row, label, widget, hint=None):
        ttk.Label(parent, text=label).grid(
            row=row, column=0, sticky="w", pady=4, padx=(0, 10))
        widget.grid(row=row, column=1, sticky="we", pady=4)
        if hint:
            ttk.Label(parent, text=hint,
                      foreground=THEME["text_secondary"],
                      wraplength=460).grid(
                row=row + 1, column=0, columnspan=2, sticky="w",
                pady=(0, 4))
            return row + 2
        return row + 1

    # ---------- 样式 ----------

    def _build_style(self):
        style = ttk.Style()
        try:
            style.theme_use("vista")
        except Exception:
            pass
        style.configure("TNotebook.Tab", padding=(14, 7),
                        font=("Microsoft YaHei", 9))
        # 注意：vista 主题的选项卡背景由系统绘制，style 里的 background
        # 映射不会生效；但 foreground 映射会生效。之前把选中项设成白字，
        # 结果就是“白字 + 系统浅色选项卡”，切换页面后当前页标题看不见。
        # 这里只保留深色前景，并用加粗区分当前页。
        style.map("TNotebook.Tab",
                  foreground=[("selected", THEME["text"]),
                              ("active", THEME["text"])],
                  font=[("selected", ("Microsoft YaHei", 9, "bold"))])
        style.configure("TButton", padding=(10, 5),
                        font=("Microsoft YaHei", 9))
        style.configure("Primary.TButton",
                        foreground=THEME["primary"],
                        font=("Microsoft YaHei", 10, "bold"))
        style.configure("Card.TLabelframe", background=THEME["bg_panel"])
        style.configure("Card.TLabelframe.Label",
                        foreground=THEME["section_fg"],
                        font=("Microsoft YaHei", 10, "bold"))

    # ---------- 界面 ----------

    def _build_ui(self):
        main = ttk.Frame(self.root, padding=10)
        main.pack(fill=tk.BOTH, expand=True)

        # ===== 顶部连接栏 =====
        top = ttk.Frame(main)
        top.pack(fill=tk.X, pady=(0, 8))
        self.lbl_status = tk.Label(
            top, text="● 未连接", fg=THEME["danger"],
            font=("Microsoft YaHei", 10, "bold"),
            bg=THEME["bg_main"])
        self.lbl_status.pack(side=tk.LEFT)
        ttk.Button(top, text="连接 CODE V", command=self._connect,
                   style="Primary.TButton").pack(side=tk.LEFT, padx=8)
        ttk.Button(top, text="断开", command=self._disconnect).pack(
            side=tk.LEFT)
        ttk.Label(
            top, text=f"输出目录：{config.OUTPUT_DIR}",
            foreground=THEME["text_secondary"],
            font=("Microsoft YaHei", 9)).pack(side=tk.RIGHT)

        # ===== 主体：左参数 右日志 =====
        body = ttk.Frame(main)
        body.pack(fill=tk.BOTH, expand=True)
        body.columnconfigure(0, weight=0)
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)

        left = ttk.Labelframe(body, text=" 优化参数 ",
                              style="Card.TLabelframe", padding=10)
        left.grid(row=0, column=0, sticky="ns", padx=(0, 10))

        self.nb = ttk.Notebook(left)
        self.nb.pack(fill=tk.BOTH, expand=True)

        self._build_basic_tab()
        self._build_imaging_tab()
        self._build_field_tab()
        self._build_ray_tab()
        self._build_manufacture_tab()
        self._build_advanced_tab()

        # ===== 操作按钮 =====
        actions = ttk.Frame(left)
        actions.pack(fill=tk.X, pady=(10, 0))
        for col in (0, 1):
            actions.columnconfigure(col, weight=1)

        self.btn_run = ttk.Button(
            actions, text="▶ 开始优化", command=self._run_opt,
            style="Primary.TButton")
        self.btn_run.grid(row=0, column=0, columnspan=2,
                          sticky="we", pady=(0, 6))
        ttk.Button(actions, text="读取当前结果",
                   command=self._read_status).grid(
            row=1, column=0, sticky="we", padx=(0, 4), pady=2)
        ttk.Button(actions, text="选择镜头文件...",
                   command=self._pick_lens).grid(
            row=1, column=1, sticky="we", padx=(4, 0), pady=2)
        ttk.Button(actions, text="预览优化宏",
                   command=self._preview_seq).grid(
            row=2, column=0, sticky="we", padx=(0, 4), pady=2)
        ttk.Button(actions, text="公差分析",
                   command=self._run_tol).grid(
            row=2, column=1, sticky="we", padx=(4, 0), pady=2)
        ttk.Button(actions, text="打开输出文件夹",
                   command=self._open_output_dir).grid(
            row=3, column=0, sticky="we", padx=(0, 4), pady=2)
        ttk.Button(actions, text="打开结果报告",
                   command=self._open_report).grid(
            row=3, column=1, sticky="we", padx=(4, 0), pady=2)

        # ===== 右侧日志 =====
        right = ttk.Labelframe(body, text=" 运行日志 ",
                               style="Card.TLabelframe", padding=6)
        right.grid(row=0, column=1, sticky="nsew")
        right.rowconfigure(0, weight=1)
        right.columnconfigure(0, weight=1)
        self.txt_log = scrolledtext.ScrolledText(
            right, bg=THEME["bg_card"], fg=THEME["text"],
            font=("Consolas", 9), state=tk.DISABLED,
            relief="solid", bd=1)
        self.txt_log.grid(row=0, column=0, sticky="nsew")

    def _build_basic_tab(self):
        tab = ttk.Frame(self.nb, padding=14)
        tab.columnconfigure(1, weight=1)
        self.nb.add(tab, text="基本参数")
        r = 0

        ttk.Label(tab, text="载入镜头文件").grid(
            row=r, column=0, sticky="w", pady=4, padx=(0, 10))
        lens_frame = ttk.Frame(tab)
        lens_frame.grid(row=r, column=1, sticky="we", pady=4)
        lens_frame.columnconfigure(0, weight=1)
        ttk.Entry(lens_frame, textvariable=self._new_var("lens"),
                  width=28).grid(row=0, column=0, sticky="we")
        ttk.Button(lens_frame, text="选择...", width=8,
                   command=self._pick_lens).grid(
            row=0, column=1, padx=(6, 0))
        r += 1

        r = self._row(tab, r, "优化结果保存名称",
                      ttk.Entry(tab, textvariable=self._new_var(
                          "save_name"), width=28))
        r = self._row(tab, r, "优化变量范围",
                      ttk.Entry(tab, textvariable=self._new_var(
                          "var_range"), width=28),
                      hint="例如 S1..I 表示第 1 面到像面；可直接填 CODE V 表面范围。")
        r = self._row(tab, r, "最大优化循环次数",
                      ttk.Entry(tab, textvariable=self._new_var(
                          "mxc"), width=28))
        r = self._row(tab, r, "最小优化循环次数",
                      ttk.Entry(tab, textvariable=self._new_var(
                          "mnc"), width=28),
                      hint="建议 2～5；设成和最大循环次数一样会强制跑满。")
        r = self._row(tab, r, "单段循环次数",
                      ttk.Entry(tab, textvariable=self._new_var(
                          "chunk_cycles", "10"), width=28),
                      hint=("每段执行完立即保存镜头。本机建议 10；"
                            "分段保存可避免 CODE V 中途中断导致结果丢失。"))
        ttk.Label(
            tab,
            text=("优化完成后：结果镜头会复制到输出目录的 lens 文件夹，"
                  "同时生成一份可直接双击打开的网页版优化报告。\n"
                  "像高、主光线角、F 数、后截距、系统总长、畸变等参数"
                  "在“成像指标”页；视场类型和视场值在“视场与主光线”页。"),
            foreground=THEME["text_secondary"],
            wraplength=460, justify=tk.LEFT).grid(
            row=r, column=0, columnspan=2, sticky="w", pady=(10, 0))

    def _build_imaging_tab(self):
        tab = ttk.Frame(self.nb, padding=14)
        tab.columnconfigure(1, weight=1)
        self.nb.add(tab, text="成像指标")
        r = 0
        r = self._row(tab, r, "目标有效焦距（毫米）",
                      ttk.Entry(tab, textvariable=self._new_var(
                          "efl_target"), width=28))
        r = self._row(tab, r, "目标 F 数",
                      ttk.Entry(tab, textvariable=self._new_var(
                          "fno"), width=28),
                      hint="留空表示不限制；填写后会先按该 F 数设置镜头光阑，再优化。")
        r = self._row(tab, r, "全视场像高（毫米）",
                      ttk.Entry(tab, textvariable=self._new_var(
                          "img_height"), width=28),
                      hint=("填写后程序会自动改用“真实像高”视场，"
                            "并按 0 到该值等间隔重设各视场；"
                            "视场不等间隔时请到“视场与主光线”页手动填。"))
        r = self._row(tab, r, "主光线角上限（度）",
                      ttk.Entry(tab, textvariable=self._new_var(
                          "cra_max"), width=28),
                      hint="按主光线在像面的入射角约束；平面像面上就是主光线角。")
        cra_scope = ttk.Combobox(
            tab, textvariable=self._new_var("cra_scope"),
            values=["最大视场", "全部视场"], state="readonly", width=26)
        r = self._row(tab, r, "主光线角适用视场", cra_scope)
        r = self._row(tab, r, "后截距下限（毫米）",
                      ttk.Entry(tab, textvariable=self._new_var(
                          "bfl_min"), width=28))
        r = self._row(tab, r, "系统总长上限（毫米）",
                      ttk.Entry(tab, textvariable=self._new_var(
                          "oal_max"), width=28))
        r = self._row(tab, r, "全视场畸变上限（百分比）",
                      ttk.Entry(tab, textvariable=self._new_var(
                          "dist_max_pct"), width=28),
                      hint="例如填 5 表示全视场畸变不超过 5%。")
        ttk.Label(
            tab,
            text=("以上项目留空表示不约束。全视场像高会自动生成"
                  "“真实像高”视场；主光线角按最后一场（最大视场）"
                  "计算，选择“全部视场”时逐场约束。"),
            foreground=THEME["text_secondary"],
            wraplength=460).grid(
            row=r, column=0, columnspan=2, sticky="w", pady=(10, 0))

    def _build_field_tab(self):
        tab = ttk.Frame(self.nb, padding=14)
        tab.columnconfigure(1, weight=1)
        self.nb.add(tab, text="视场与主光线")
        r = 0
        ttk.Checkbutton(
            tab, text="优化前先按下列设置改写镜头视场",
            variable=self._new_bool("field_enable")).grid(
            row=r, column=0, columnspan=2, sticky="w", pady=(0, 6))
        r += 1
        field_type = ttk.Combobox(
            tab, textvariable=self._new_var("field_type"),
            values=["像高（近轴像高）", "视场角（度）",
                    "物方高度", "真实像高"],
            state="readonly", width=26)
        r = self._row(tab, r, "视场定义方式", field_type)
        r = self._row(tab, r, "视场值列表（空格分隔）",
                      ttk.Entry(tab, textvariable=self._new_var(
                          "field_values"), width=28),
                      hint="例如：0 1.5 3.0；第一个值一般是 0（轴上视场）。")
        r = self._row(tab, r, "视场数量",
                      ttk.Entry(tab, textvariable=self._new_var(
                          "field_count", "3"), width=28),
                      hint=("程序会自动从镜头读取视场数量；"
                            "只有读取失败时才使用这里的数字。"))
        ttk.Label(
            tab,
            text=("说明：\n"
                  "1. “像高”表示按近轴像高定义视场；\n"
                  "2. “真实像高”会在优化过程中不断调整物高，"
                  "使主光线始终落在指定像高；\n"
                  "3. “成像指标”页的全视场像高会自动生成"
                  "等间隔“真实像高”视场；如果这里启用了视场设置，"
                  "则以这里填写的值为准；\n"
                  "4. “主光线角”在“成像指标”页设置，"
                  "按主光线在像面的入射角约束。"),
            foreground=THEME["text_secondary"],
            wraplength=460, justify=tk.LEFT).grid(
            row=r, column=0, columnspan=2, sticky="w", pady=(10, 0))

    def _build_ray_tab(self):
        tab = ttk.Frame(self.nb, padding=14)
        tab.columnconfigure(1, weight=1)
        self.nb.add(tab, text="光线控制")
        r = 0
        ttk.Checkbutton(
            tab, text="每段优化前后按当前镜头重置渐晕（SET VIG）",
            variable=self._new_bool("ray_vig")).grid(
            row=r, column=0, columnspan=2, sticky="w", pady=(0, 6))
        r += 1
        ttk.Label(
            tab,
            text=("CODE V 的自动优化默认按“近轴光瞳 + 渐晕因子”瞄准光线。"
                  "改了 F 数或视场后，渐晕因子往往还停在旧镜头上，"
                  "参考光线就会偏到镜片/光阑外面，出现 RAY ERROR: MISS，"
                  "误差函数也会靠“丢失的光线”变小，优化结果不可信。\n"
                  "勾选后每段开始前执行 SET VIG，让渐晕和参考光线按当前"
                  "镜头的实际光阑重新对齐；每段优化结束后还会对结果镜头"
                  "再执行一次 SET VIG 并重新保存，保证打开结果镜头时"
                  "光线位置也与实际口径一致。"),
            foreground=THEME["text_secondary"],
            wraplength=460, justify=tk.LEFT).grid(
            row=r, column=0, columnspan=2, sticky="w", pady=(0, 12))
        r += 1

        ttk.Checkbutton(
            tab, text="出现光线缺失时停止后续分段",
            variable=self._new_bool("ray_stop")).grid(
            row=r, column=0, columnspan=2, sticky="w", pady=(0, 6))
        r += 1
        ttk.Label(
            tab,
            text=("CODE V 输出里的 RAY ERROR: MISS(面号) 表示有光线没打到"
                  "该面。本段结果仍会保存，但继续分段的误差函数可能已经"
                  "被“缺失光线”美化。勾选后一旦本段出现光线缺失，就停止"
                  "后续分段并把问题写进运行日志和优化报告。"),
            foreground=THEME["text_secondary"],
            wraplength=460, justify=tk.LEFT).grid(
            row=r, column=0, columnspan=2, sticky="w", pady=(0, 12))
        r += 1

        ttk.Label(
            tab,
            text=("说明：光线缺失次数、缺失面号会记录在每段日志和网页报告里。"
                  "如果频繁缺失，请先放宽“制造约束”里的口径/间隔，"
                  "或把视场改成由小到大逐步优化，再重新运行。"),
            foreground=THEME["text_secondary"],
            wraplength=460, justify=tk.LEFT).grid(
            row=r, column=0, columnspan=2, sticky="w", pady=(10, 0))

    def _build_manufacture_tab(self):
        tab = ttk.Frame(self.nb, padding=14)
        tab.columnconfigure(1, weight=1)
        self.nb.add(tab, text="制造约束")
        r = 0
        ttk.Checkbutton(
            tab, text="启用制造与装配物理约束",
            variable=self._new_bool("phys")).grid(
            row=r, column=0, columnspan=2, sticky="w", pady=(0, 6))
        r += 1
        r = self._row(tab, r, "最小中心厚度（毫米）",
                      ttk.Entry(tab, textvariable=self._new_var(
                          "mnt"), width=28))
        r = self._row(tab, r, "最小边缘厚度（毫米）",
                      ttk.Entry(tab, textvariable=self._new_var(
                          "mne"), width=28))
        r = self._row(tab, r, "最小轴向空气间隔（毫米）",
                      ttk.Entry(tab, textvariable=self._new_var(
                          "mna"), width=28))
        r = self._row(tab, r, "最小边缘空气间隔（毫米）",
                      ttk.Entry(tab, textvariable=self._new_var(
                          "mae"), width=28))
        r = self._row(tab, r, "最大入射角（度）",
                      ttk.Entry(tab, textvariable=self._new_var(
                          "mxa"), width=28))
        r = self._row(tab, r, "最大中心厚度（毫米）",
                      ttk.Entry(tab, textvariable=self._new_var(
                          "mxt"), width=28),
                      hint="留空表示使用软件默认值。")
        tor = ttk.Combobox(
            tab, textvariable=self._new_var("tor_nrd"),
            values=["10", "16", "24", "32", "48"],
            state="readonly", width=26)
        r = self._row(tab, r, "公差分析光线数", tor,
                      hint="16 为粗算，32 更准确但耗时约 4 倍。")

    def _build_advanced_tab(self):
        tab = ttk.Frame(self.nb, padding=14)
        tab.columnconfigure(1, weight=1)
        self.nb.add(tab, text="高级选项")
        r = 0
        preset = ttk.Combobox(
            tab, textvariable=self._new_var("preset"),
            values=["标准", "粗优化", "精细"],
            state="readonly", width=26)
        preset.bind("<<ComboboxSelected>>", self._apply_preset)
        r = self._row(tab, r, "优化预设", preset)

        err_type = ttk.Combobox(
            tab, textvariable=self._new_var("err_type"),
            values=["默认(EFP)", "波前方差(WFR)"],
            state="readonly", width=26)
        r = self._row(tab, r, "误差函数类型", err_type)

        r = self._row(tab, r, "光线网格密度",
                      ttk.Entry(tab, textvariable=self._new_var(
                          "del"), width=28),
                      hint="留空使用软件默认值；数值越小光线越密、越慢。")

        weights = ttk.Frame(tab)
        for key, label in (("wta", "孔径"), ("wtf", "视场"),
                           ("wtw", "波长")):
            ttk.Label(weights, text=label).pack(side=tk.LEFT, padx=(0, 2))
            ttk.Entry(weights, textvariable=self._new_var(key),
                      width=7).pack(side=tk.LEFT, padx=(0, 12))
        r = self._row(tab, r, "光线权重", weights)

        r = self._row(tab, r, "收敛改善阈值",
                      ttk.Entry(tab, textvariable=self._new_var(
                          "imp"), width=28),
                      hint="相邻循环误差函数改善小于该值时提前结束。")

        ttk.Checkbutton(
            tab, text="启用步进优化",
            variable=self._new_bool("stp")).grid(
            row=r, column=0, columnspan=2, sticky="w", pady=(2, 6))
        r += 1

        ttk.Label(tab, text="额外约束（每行一条）").grid(
            row=r, column=0, columnspan=2, sticky="w", pady=(4, 2))
        r += 1
        self.txt_constraints = tk.Text(
            tab, width=40, height=5, bg=THEME["bg_input"],
            relief="solid", bd=1, font=("Consolas", 9))
        self.txt_constraints.grid(
            row=r, column=0, columnspan=2, sticky="we", pady=2)
        r += 1
        # 恢复额外约束文本
        extra = self._saved.get(
            "extra_constraints",
            config.DEFAULTS.get("extra_constraints", ""))
        if extra:
            self.txt_constraints.insert("1.0", extra)

        ttk.Label(
            tab,
            text=("额外约束会原样写入优化宏。例如：\n"
                  "Y R1 SI F3 = 2.5（第 3 视场像高 2.5）\n"
                  "AOI R1 SI F3 < 15（第 3 视场主光线角小于 15 度）\n"
                  "OAL S1..I-1 < 60（系统总长小于 60 毫米）"),
            foreground=THEME["text_secondary"],
            wraplength=460, justify=tk.LEFT).grid(
            row=r, column=0, columnspan=2, sticky="w", pady=(8, 0))

    # ---------- 日志泵 ----------

    def _poll_log(self):
        try:
            while True:
                line = self.msg_queue.get_nowait()
                try:
                    self.txt_log.configure(state=tk.NORMAL)
                    self.txt_log.insert(tk.END, line + "\n")
                    self.txt_log.see(tk.END)
                    self.txt_log.configure(state=tk.DISABLED)
                except (AttributeError, tk.TclError):
                    pass
        except queue.Empty:
            pass
        try:
            self.root.after(150, self._poll_log)
        except tk.TclError:
            pass    # 窗口已关闭

    # ---------- 状态与连接 ----------

    def _set_status(self, ok, text):
        if ok:
            self.lbl_status.config(text=f"● {text}", fg="#107c10")
        else:
            self.lbl_status.config(text=f"● {text}", fg=THEME["danger"])

    def _connect(self):
        self._set_status(False, "连接中...")
        self.session.start(lambda ok, msg: self.root.after(
            0, lambda: self._on_connect(ok, msg)))

    def _on_connect(self, ok, msg):
        if ok:
            self._set_status(True, str(msg))
            return
        text = str(msg or "未知错误")
        first = (text.splitlines() or ["未知错误"])[0]
        self._set_status(False, "连接失败：" + first[:90])
        self.logger.error("连接失败：" + text)

    def _disconnect(self):
        self.session.stop(lambda ok, msg: self.root.after(
            0, lambda: self._set_status(False, "已断开")))

    # ---------- 参数收集 ----------

    def _collect_params(self):
        p = {k: v.get().strip() for k, v in self.vars.items()}
        for k, v in self.bool_vars.items():
            p[k] = "1" if v.get() else "0"
        p["extra_constraints"] = self.txt_constraints.get(
            "1.0", tk.END).strip()

        for key, label in (("lens", "载入镜头文件"),
                           ("save_name", "优化结果保存名称")):
            if not p.get(key):
                messagebox.showwarning("缺少参数", f"请填写：{label}")
                return None

        mxc = self.optimizer._to_int(p.get("mxc"), 0)
        mnc = self.optimizer._to_int(p.get("mnc"), 0)
        if mxc <= 0 or mnc <= 0:
            messagebox.showwarning(
                "参数不正确", "最大循环次数和最小循环次数必须是正整数。")
            return None
        if mnc > mxc:
            messagebox.showwarning(
                "参数不正确", "最小循环次数不能大于最大循环次数。")
            return None
        p["mxc"], p["mnc"] = str(mxc), str(mnc)

        cap = int(getattr(config, "MAX_CYCLES_PER_BLOCK", 10))
        chunk = self.optimizer._to_int(p.get("chunk_cycles"), cap)
        if chunk <= 0:
            chunk = cap
        if chunk > cap:
            chunk = cap
            self.logger.warn(
                f"单段循环次数超过本机建议上限，已改为 {cap} 次。")
        p["chunk_cycles"] = str(chunk)

        count = self.optimizer._to_int(p.get("field_count"), 3)
        p["field_count"] = str(max(1, count))

        if p.get("field_enable") == "1" and not p.get("field_values"):
            messagebox.showwarning(
                "缺少视场值", "已启用视场设置，请填写视场值列表。")
            return None
        return p

    # ---------- 优化 ----------

    def _run_opt(self):
        if not self.session.is_connected:
            messagebox.showwarning("未连接", "请先连接 CODE V。")
            return
        params = self._collect_params()
        if params is None:
            return
        self.btn_run.config(state=tk.DISABLED)
        self.logger.info("提交优化任务...")
        self.session.submit(self.optimizer.job_full_run(params),
                            self._on_run_done)

    def _on_run_done(self, ok, result):
        def _ui():
            self.btn_run.config(state=tk.NORMAL)
            if not ok:
                self.logger.error(f"优化失败：{result}")
                messagebox.showerror("优化失败", str(result))
                return
            if isinstance(result, dict) and result.get("len_file"):
                self._show_result(result)
            else:
                warning = ""
                if isinstance(result, dict):
                    warning = result.get("warning", "")
                self.logger.error(f"优化没有完成：{warning}")
                messagebox.showerror(
                    "优化没有完成",
                    warning or "没有生成结果文件，详情见运行日志。")
        self.root.after(0, _ui)

    def _show_result(self, result):
        self.last_report = result.get("report") or ""
        self.last_len = result.get("len_file") or ""
        self.last_raw_len = result.get("raw_len_file") or ""
        win = tk.Toplevel(self.root)
        win.title("优化完成")
        win.geometry("820x560")
        win.transient(self.root)

        head = ttk.Frame(win, padding=12)
        head.pack(fill=tk.X)
        ttk.Label(
            head, text="✓ 优化完成",
            font=("Microsoft YaHei", 14, "bold"),
            foreground="#107c10").pack(anchor="w")

        body = ttk.Frame(win, padding=(12, 0, 12, 0))
        body.pack(fill=tk.BOTH, expand=True)
        text = scrolledtext.ScrolledText(
            body, font=("Microsoft YaHei", 10), wrap=tk.WORD,
            relief="solid", bd=1)
        text.pack(fill=tk.BOTH, expand=True)

        lines = [
            f"误差函数：{self.optimizer._fmt(result.get('erf'))}",
            f"有效焦距：{self.optimizer._fmt(result.get('efl'))} 毫米",
            f"F 数：{self.optimizer._fmt(result.get('fno'))}",
            f"全视场像高：{self.optimizer._fmt(result.get('img_height'))} 毫米",
            f"主光线角：{self.optimizer._fmt(result.get('cra'))} 度",
            "光线缺失：" + (
                "无" if not result.get("ray_errors") else
                f"{result.get('ray_errors')} 条"
                + ("（面 " + "、".join(
                    str(s) for s in (result.get("ray_surfaces") or []))
                   + "）" if result.get("ray_surfaces") else "")),
            f"实际执行循环：{result.get('cycles_done', 0)} 次",
            f"分段数量：{result.get('chunk_count', 0)} 段",
            f"耗时：{result.get('elapsed', 0)} 秒",
            "",
            f"CODE V 载入路径：{result.get('raw_len_file', '')}",
            f"结果镜头备份：{result.get('len_file', '')}",
            f"优化报告：{result.get('report', '')}",
        ]
        if result.get("warning"):
            lines += ["", f"提示：{result['warning']}"]
        text.insert("1.0", "\n".join(lines))
        text.configure(state=tk.DISABLED)

        buttons = ttk.Frame(win, padding=12)
        buttons.pack(fill=tk.X)
        ttk.Button(buttons, text="打开优化报告",
                   command=self._open_report,
                   style="Primary.TButton").pack(side=tk.LEFT)
        ttk.Button(buttons, text="打开输出文件夹",
                   command=self._open_output_dir).pack(
            side=tk.LEFT, padx=8)
        ttk.Button(buttons, text="关闭", command=win.destroy).pack(
            side=tk.RIGHT)

    def _read_status(self):
        if not self.session.is_connected:
            messagebox.showwarning("未连接", "请先连接 CODE V。")
            return
        params = self._collect_params()
        if params is None:
            return
        # 有刚优化完的结果时，优先读取优化后的镜头
        if self.last_raw_len and os.path.exists(self.last_raw_len):
            params["lens"] = self.last_raw_len
        self.logger.info(f"正在读取镜头：{params['lens']}")
        self.session.submit(
            self.optimizer.job_read_status(params),
            lambda ok, r: self.root.after(
                0, lambda: self._show_read_result(ok, r, params["lens"])))

    def _show_read_result(self, ok, r, lens):
        if not ok:
            self.logger.error(f"读取失败：{r}")
            messagebox.showerror("读取失败", str(r))
            return
        if isinstance(r, dict) and r.get("error"):
            self.logger.error(r["error"])
            messagebox.showerror("读取失败", r["error"])
            return
        self.logger.info(f"{lens}：有效焦距 {r.get('efl')}")
        win = tk.Toplevel(self.root)
        win.title(f"镜头数据  |  {lens}  |  "
                  f"有效焦距 {r.get('efl')}")
        win.geometry("860x620")
        txt = scrolledtext.ScrolledText(
            win, font=("Consolas", 10), relief="solid", bd=1)
        txt.pack(fill=tk.BOTH, expand=True)
        txt.insert("1.0", r.get("table", "(没有数据)"))
        txt.configure(state=tk.DISABLED)

    def _preview_seq(self):
        params = self._collect_params()
        if params is None:
            return
        text = seq_builder.build_aut_seq(params)
        win = tk.Toplevel(self.root)
        win.title("优化宏预览（完整命令）")
        win.geometry("920x700")
        txt = scrolledtext.ScrolledText(
            win, font=("Consolas", 10), wrap=tk.NONE)
        txt.pack(fill=tk.BOTH, expand=True)
        txt.insert("1.0", text)

    def _pick_lens(self):
        """选择 .len 文件，填进“载入镜头文件”输入框。"""
        init_dir = getattr(config, "LENS_DIR", "C:\\CVUSER")
        if not os.path.isdir(init_dir):
            init_dir = "C:\\"
        path = filedialog.askopenfilename(
            title="选择 CODE V 镜头文件",
            initialdir=init_dir,
            filetypes=[("CODE V 镜头", "*.len"), ("全部文件", "*.*")])
        if not path:
            return
        # CODE V 只认纯英文路径；中文文件名改成固定英文名
        cvuser = getattr(config, "LENS_DIR", "C:\\CVUSER")
        try:
            os.makedirs(cvuser, exist_ok=True)
        except Exception:
            pass
        base = os.path.basename(path)
        if any(ord(c) > 127 for c in base):
            base = "picked_lens.len"
        dst = os.path.join(cvuser, base)
        try:
            if os.path.abspath(path) != os.path.abspath(dst):
                import shutil
                shutil.copy2(path, dst)
        except Exception as e:
            messagebox.showwarning(
                "复制失败", f"无法复制到 {cvuser}：\n{e}")
        self.vars["lens"].set(base)

    def _apply_preset(self, _event=None):
        """预设：标准 / 粗优化 / 精细。"""
        name = self.vars["preset"].get()
        presets = {
            "标准": {"mxc": "50", "mnc": "3", "chunk_cycles": "10",
                     "err_type": "默认(EFP)", "del": "",
                     "wta": "", "wtf": "", "wtw": "",
                     "imp": "0.05", "stp": 0},
            "粗优化": {"mxc": "20", "mnc": "2", "chunk_cycles": "10",
                       "err_type": "默认(EFP)", "del": "0.5",
                       "wta": "0.5", "wtf": "", "wtw": "",
                       "imp": "0.05", "stp": 1},
            "精细": {"mxc": "80", "mnc": "5", "chunk_cycles": "10",
                     "err_type": "波前方差(WFR)", "del": "0.3",
                     "wta": "0", "wtf": "", "wtw": "",
                     "imp": "0.01", "stp": 0},
        }
        values = presets.get(name)
        if not values:
            return
        for key, value in values.items():
            if key == "stp":
                self.bool_vars["stp"].set(1 if value else 0)
            elif key in self.vars:
                self.vars[key].set(str(value))
        self.logger.info(f"已应用优化预设：{name}")

    # ---------- 公差分析 ----------

    def _run_tol(self):
        if not self.session.is_connected:
            messagebox.showwarning("未连接", "请先连接 CODE V。")
            return
        lens = self.vars["lens"].get().strip()
        if not lens:
            messagebox.showwarning("缺少参数", "请填写要分析的镜头文件。")
            return
        nrd = self.vars["tor_nrd"].get().strip() or "16"
        self.logger.info(f"提交公差分析：{lens}（光线数 {nrd}）")
        self.session.submit(
            self.optimizer.job_tolerance(
                {"lens": lens, "tor_nrd": nrd}),
            self._on_tol_done)

    def _on_tol_done(self, ok, result):
        def _ui():
            if not ok:
                messagebox.showerror("公差分析失败", str(result))
                return
            win = tk.Toplevel(self.root)
            win.title(
                f"公差分析  |  {result.get('lens')}  |  "
                f"标称均方根 {result.get('nominal_rms')}")
            win.geometry("980x680")
            txt = scrolledtext.ScrolledText(
                win, font=("Consolas", 9))
            txt.pack(fill=tk.BOTH, expand=True)
            txt.insert("1.0", result.get("text", ""))
            txt.configure(state=tk.DISABLED)
            self.logger.info(
                f"公差分析完成：容差项 {result.get('n_tol')} 个，"
                f"输出文件 {result.get('lis_file')}")
        self.root.after(0, _ui)

    # ---------- 打开文件 / 文件夹 ----------

    def _open_output_dir(self):
        path = getattr(config, "OUTPUT_DIR", config.PROJECT_DIR)
        try:
            os.startfile(path)
        except Exception as e:
            messagebox.showerror("打开失败", f"无法打开：{path}\n{e}")

    def _open_report(self):
        path = self.last_report
        if not path or not os.path.exists(path):
            candidates = glob.glob(os.path.join(
                getattr(config, "OUTPUT_DIR", "."),
                "*优化报告*.html"))
            if candidates:
                path = max(candidates, key=os.path.getmtime)
        if path and os.path.exists(path):
            try:
                os.startfile(path)
                return
            except Exception as e:
                messagebox.showerror("打开失败", f"无法打开：{path}\n{e}")
                return
        messagebox.showinfo(
            "还没有报告",
            "请先执行一次优化；报告会生成在输出目录里。")

    # ---------- 关闭 ----------

    def _on_close(self):
        self._save_config()
        try:
            if self.session.is_connected:
                self.session.stop()
        except Exception:
            pass
        self.root.destroy()

    def run(self):
        self.root.mainloop()
