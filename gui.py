# -*- coding: utf-8 -*-
"""Claude Desktop 模型启动器 —— tkinter 原生窗口界面。

与 web 版界面共用同一后端：通过 127.0.0.1 的 HTTP API 与 launcher 通信。
仅用标准库（tkinter 随系统 Python 安装），无 pip 依赖。

线程模型：
- tkinter 主循环跑在主线程；
- 阻塞 API 调用（切换启动）放工作线程，结果经事件队列回主线程处理；
- launcher 的 /api/focus（重复点击开始菜单图标）经同一队列抬升窗口。
"""
import json
import logging
import queue
import sys
import threading
import time
import tkinter as tk
import urllib.error
import urllib.request
from pathlib import Path
from tkinter import messagebox, simpledialog

log = logging.getLogger("gui")

ICON = Path(__file__).resolve().parent / "web" / "icon.ico"

# 深色 = Claude 3p 客户端深色主题（按用户截图像素采样实测：
# 主区 #101018 / 栏 #181820 / 卡片按钮 #202028 / 分隔 #383838 /
# 文字 #f0f0f8 / 次要文字 #808898 / 强调橙 #d97757）。
# 浅色 = Claude 设计规范 token（claude.ai 浅色主题，未经像素实测）。
C_DARK = {
    "bg": "#101018", "panel": "#181820", "panel2": "#202028",
    "border": "#383838", "text": "#f0f0f8", "dim": "#808898",
    "accent": "#d97757", "ok": "#3ecf8e", "err": "#e5484d", "warn": "#e0a83c",
    "selbg": "#384050", "selfg": "#ffffff", "runbg": "#173428",
}
C_LIGHT = {
    "bg": "#faf9f5", "panel": "#f0eee6", "panel2": "#ffffff",
    "border": "#e0ddd0", "text": "#1f1e1d", "dim": "#6e6b63",
    "accent": "#d97757", "ok": "#1a7f4b", "err": "#c23a3a", "warn": "#a8791a",
    "selbg": "#f0eadc", "selfg": "#1f1e1d", "runbg": "#e2f1e7",
}
THEMES = {"dark": C_DARK, "light": C_LIGHT}
C = dict(C_DARK)  # 当前生效主题（切换时 C.update(THEMES[...])）

UI_CONFIG = Path(__file__).resolve().parent / "config" / "ui.json"


def _load_theme():
    try:
        data = json.loads(UI_CONFIG.read_text(encoding="utf-8"))
        if data.get("theme") in THEMES:
            return data["theme"]
    except (OSError, json.JSONDecodeError):
        pass
    return "dark"


def _save_theme(theme):
    try:
        UI_CONFIG.parent.mkdir(parents=True, exist_ok=True)
        UI_CONFIG.write_text(json.dumps({"theme": theme}), encoding="utf-8")
    except OSError as exc:
        log.warning("保存主题设置失败: %s", exc)
FONT = ("Microsoft YaHei UI", 10)
FONT_SMALL = ("Microsoft YaHei UI", 9)


class Api:
    """HTTP API 客户端。get() 自带启动重试（服务刚拉起时可能尚未监听）。"""

    def __init__(self, port):
        self.base = f"http://127.0.0.1:{port}"

    def _req(self, method, path, payload=None, timeout=30):
        data = None
        headers = {}
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json; charset=utf-8"
        req = urllib.request.Request(self.base + path, data=data,
                                     headers=headers, method=method)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def get(self, path):
        last = None
        for _ in range(20):
            try:
                return self._req("GET", path)
            except urllib.error.URLError as exc:
                last = exc
                time.sleep(0.25)
        raise last

    def post(self, path, payload, timeout=180):
        return self._req("POST", path, payload, timeout)

    def delete(self, path):
        return self._req("DELETE", path)


def _parse_extraenv(text):
    """把「KEY=VALUE」多行文本解析成 dict；# 开头为注释。"""
    out = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


class App:
    def __init__(self, root, api, event_queue=None):
        self.root = root
        self.api = api
        self.events = event_queue if event_queue is not None else queue.Queue()
        self.profiles = []
        self.presets = {}
        self.preset_map = {}      # 预设显示名 -> key
        self.current_id = None
        self.running_id = None
        self.busy = False
        self.log_seq = 0
        self.last_error_seen = None
        self._prof = None
        self.theme = _load_theme()
        C.update(THEMES[self.theme])
        log.info("GUI 主题: %s", self.theme)
        self._after_ids = {}
        self._build()
        self._load_presets()
        self._reload_profiles(select=None)
        self._refresh_status_once()
        self._tick_logs()
        self._after_ids["events"] = self.root.after(150, self._drain_events)
        self._after_ids["status"] = self.root.after(4000, self._tick_status)

    # ------------------------------------------------------------------ 构建 UI

    def _btn(self, parent, text, cmd, accent=False):
        return tk.Button(parent, text=text, command=cmd,
                         bg=C["accent"] if accent else C["panel2"],
                         fg=C["bg"] if accent else C["text"],
                         activebackground="#e58a66" if accent else C["border"],
                         activeforeground=C["bg"] if accent else C["text"],
                         relief="flat", bd=0, padx=12, pady=4,
                         font=FONT_SMALL, cursor="hand2",
                         disabledforeground=C["dim"])

    def _build(self):
        root = self.root
        root.title("Claude Desktop 模型启动器")
        root.geometry("980x700")
        root.minsize(880, 620)
        root.configure(bg=C["bg"])
        try:
            root.iconbitmap(str(ICON))
        except tk.TclError:
            pass
        root.protocol("WM_DELETE_WINDOW", self._on_close)

        # ---- 顶栏：状态灯 + 当前状态 + 操作 ----
        bar = tk.Frame(root, bg=C["panel"])
        bar.pack(fill="x")
        self.dot = tk.Label(bar, text="●", bg=C["panel"], fg=C["dim"],
                            font=("Segoe UI", 12))
        self.dot.pack(side="left", padx=(14, 6), pady=10)
        self.status_lbl = tk.Label(bar, text="正在连接…", bg=C["panel"],
                                   fg=C["text"], font=FONT, anchor="w")
        self.status_lbl.pack(side="left", fill="x", expand=True)
        self._btn(bar, "浅色模式" if self.theme == "dark" else "深色模式",
                  self.on_toggle_theme).pack(side="right", padx=(0, 10), pady=10)
        self._btn(bar, "刷新", self.on_refresh).pack(side="right", padx=(0, 10), pady=10)
        self._btn(bar, "停止桌面端", self.on_kill).pack(side="right", padx=(0, 8), pady=10)

        # ---- 主体：左 profile 列表 + 右编辑区 ----
        paned = tk.PanedWindow(root, orient="horizontal", bg=C["border"], sashwidth=2)
        paned.pack(fill="both", expand=True)
        self._build_left(tk.Frame(paned, bg=C["panel"]), paned)
        self._build_right(tk.Frame(paned, bg=C["bg"]), paned)
        self._build_logs()

    def _build_left(self, left, paned):
        paned.add(left, width=250, minsize=190)
        tk.Label(left, text="Profiles", bg=C["panel"], fg=C["dim"],
                 font=FONT_SMALL, anchor="w").pack(fill="x", padx=12, pady=(10, 4))
        box = tk.Frame(left, bg=C["panel"])
        box.pack(fill="both", expand=True, padx=10)
        self.listbox = tk.Listbox(box, bg=C["panel2"], fg=C["text"],
                                  selectbackground=C["selbg"],
                                  selectforeground=C["selfg"],
                                  activestyle="none", bd=0, highlightthickness=0,
                                  font=FONT, exportselection=False)
        sb = tk.Scrollbar(box, orient="vertical", command=self.listbox.yview,
                          bg=C["panel2"], troughcolor=C["panel"], bd=0,
                          activebackground=C["border"])
        self.listbox.configure(yscrollcommand=sb.set)
        self.listbox.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.listbox.bind("<<ListboxSelect>>", self._on_select)
        self.listbox.bind("<Double-Button-1>", lambda e: self.on_launch())

        btns = tk.Frame(left, bg=C["panel"])
        btns.pack(fill="x", padx=10, pady=10)
        btns.grid_columnconfigure(0, weight=1)
        btns.grid_columnconfigure(1, weight=1)
        self._btn(btns, "启动", self.on_launch).grid(row=0, column=0, columnspan=2,
                                                     sticky="ew", pady=(0, 4))
        self._btn(btns, "启用/停用", self.on_toggle).grid(row=1, column=0, sticky="ew",
                                                         padx=(0, 3))
        self._btn(btns, "新建", self.on_new).grid(row=1, column=1, sticky="ew",
                                                  padx=(3, 0))
        self._btn(btns, "删除", self.on_delete).grid(row=2, column=0, columnspan=2,
                                                     sticky="ew", pady=(4, 0))

    def _build_right(self, right, paned):
        paned.add(right, minsize=420)
        frm = tk.Frame(right, bg=C["bg"])
        frm.pack(fill="both", expand=True, padx=14, pady=10)
        frm.grid_columnconfigure(1, weight=1)
        self.editable = []
        row = 0

        def add(label, widget=None, extra=None):
            """加一行「标签 + 控件(+附加)」，返回所用行号。"""
            nonlocal row
            tk.Label(frm, text=label, bg=C["bg"], fg=C["dim"], font=FONT_SMALL,
                     anchor="e").grid(row=row, column=0, sticky="e",
                                      padx=(0, 8), pady=3)
            if widget is not None:
                widget.grid(row=row, column=1, sticky="ew", pady=3)
            if extra is not None:
                extra.grid(row=row, column=2, padx=(6, 0), pady=3)
            cur = row
            row += 1
            return cur

        def entry(**kw):
            e = tk.Entry(frm, bg=C["panel2"], fg=C["text"], insertbackground=C["text"],
                         relief="flat", bd=0, highlightthickness=1,
                         highlightbackground=C["border"], highlightcolor=C["accent"],
                         disabledbackground=C["bg"], disabledforeground=C["dim"],
                         font=FONT, **kw)
            self.editable.append(e)
            return e

        # 名称
        self.name_var = tk.StringVar()
        add("名称", entry(textvariable=self.name_var))
        self.running_badge = tk.Label(frm, text="", bg=C["bg"], fg=C["ok"],
                                      font=FONT_SMALL, anchor="w")
        self.running_badge.grid(row=row, column=1, sticky="w", pady=(0, 3))
        row += 1
        # 预设
        self.preset_var = tk.StringVar(value="custom")
        om = tk.OptionMenu(frm, self.preset_var, "custom")
        om.configure(bg=C["panel2"], fg=C["text"], activebackground=C["border"],
                     activeforeground=C["text"], relief="flat", bd=0,
                     highlightthickness=1, highlightbackground=C["border"],
                     font=FONT_SMALL, cursor="hand2", disabledforeground=C["dim"])
        self.preset_menu = om["menu"]
        self.preset_menu.configure(bg=C["panel2"], fg=C["text"],
                                   activebackground=C["border"],
                                   activeforeground=C["text"], font=FONT_SMALL)
        self.editable.append(om)
        add("预设", om)
        # Base URL
        self.baseurl_var = tk.StringVar()
        add("Base URL", entry(textvariable=self.baseurl_var))
        # key 环境变量 + 检测
        self.envvar_var = tk.StringVar()
        add("Key 环境变量", entry(textvariable=self.envvar_var),
            self._btn(frm, "检测", self.on_detect_key))
        self.key_preview = tk.Label(frm, text="", bg=C["bg"], fg=C["dim"],
                                    font=FONT_SMALL, anchor="w")
        self.key_preview.grid(row=row, column=1, columnspan=2, sticky="ew",
                              pady=(0, 3))
        row += 1
        # 明文 key + 清除
        self.literal_var = tk.StringVar()
        self.literal_entry = entry(textvariable=self.literal_var, show="*")
        add("明文 key", self.literal_entry)
        self.clear_lit_var = tk.BooleanVar(value=False)
        cb = tk.Checkbutton(frm, text="清除已存的明文 key", variable=self.clear_lit_var,
                            bg=C["bg"], fg=C["dim"], selectcolor=C["panel2"],
                            activebackground=C["bg"], activeforeground=C["dim"],
                            font=FONT_SMALL, anchor="w")
        cb.grid(row=row, column=1, sticky="w", pady=(0, 3))
        self.editable.append(cb)
        row += 1
        # 模型槽位
        self.model_var = tk.StringVar()
        add("模型（主）", entry(textvariable=self.model_var))
        self.opus_var = tk.StringVar()
        add("Opus 档", entry(textvariable=self.opus_var))
        self.sonnet_var = tk.StringVar()
        add("Sonnet 档", entry(textvariable=self.sonnet_var))
        self.haiku_var = tk.StringVar()
        add("Haiku 档", entry(textvariable=self.haiku_var))
        self.subagent_var = tk.StringVar()
        add("Subagent", entry(textvariable=self.subagent_var))
        # 额外环境变量
        r = add("额外环境变量")
        self.extraenv_text = tk.Text(frm, height=3, bg=C["panel2"], fg=C["text"],
                                     insertbackground=C["text"], relief="flat", bd=0,
                                     highlightthickness=1,
                                     highlightbackground=C["border"],
                                     highlightcolor=C["accent"], font=FONT_SMALL,
                                     wrap="word")
        self.extraenv_text.grid(row=r, column=1, columnspan=2, sticky="ew", pady=3)
        self.editable.append(self.extraenv_text)
        # 操作按钮
        self.saved_lbl = tk.Label(frm, text="", bg=C["bg"], fg=C["dim"],
                                  font=FONT_SMALL)
        self.saved_lbl.grid(row=row, column=0, sticky="w", pady=(12, 0))
        ops = tk.Frame(frm, bg=C["bg"])
        ops.grid(row=row, column=1, columnspan=2, sticky="e", pady=(12, 0))
        self.save_btn = self._btn(ops, "保存", self.on_save)
        self.save_btn.pack(side="right", padx=(8, 0))
        self.launch_btn = self._btn(ops, "一键切换并启动", self.on_launch, accent=True)
        self.launch_btn.pack(side="right")

    def _build_logs(self):
        frm = tk.Frame(self.root, bg=C["panel"])
        frm.pack(fill="x")
        tk.Label(frm, text="运行日志", bg=C["panel"], fg=C["dim"],
                 font=FONT_SMALL, anchor="w").pack(fill="x", padx=12, pady=(6, 2))
        box = tk.Frame(frm, bg=C["panel"])
        box.pack(fill="both", expand=True, padx=10, pady=(0, 8))
        self.log_text = tk.Text(box, height=6, bg=C["bg"], fg=C["dim"],
                                bd=0, highlightthickness=0, font=FONT_SMALL,
                                state="disabled", wrap="word")
        sb = tk.Scrollbar(box, command=self.log_text.yview, bg=C["panel2"],
                          troughcolor=C["panel"], bd=0, activebackground=C["border"])
        self.log_text.configure(yscrollcommand=sb.set)
        self.log_text.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.log_text.tag_configure("info", foreground=C["dim"])
        self.log_text.tag_configure("warn", foreground=C["warn"])
        self.log_text.tag_configure("err", foreground=C["err"])

    # ------------------------------------------------------------------ 数据加载

    def _load_presets(self):
        try:
            data = self.api.get("/api/presets")
        except Exception as exc:
            log.warning("读取预设失败: %s", exc)
            data = {}
        self.presets = data
        self.preset_map = {}
        for key, p in data.items():
            if p.get("official"):
                continue  # 官方 profile 由服务端固定，不参与编辑模板
            self.preset_map[p.get("name", key)] = key
        self.preset_menu.delete(0, "end")
        for key in sorted(self.preset_map.values()):
            label = next(l for l, k in self.preset_map.items() if k == key)
            self.preset_menu.add_command(
                label=label,
                command=lambda v=label: (self.preset_var.set(v),
                                         self._on_preset_change(v)))
        if self.preset_map:
            self.preset_var.set(next(iter(self.preset_map)))
        else:
            self.preset_var.set("custom")

    def _label_for(self, key):
        for label, k in self.preset_map.items():
            if k == key:
                return label
        return key

    def _reload_profiles(self, select=None, keep_editor=False):
        try:
            data = self.api.get("/api/profiles")
        except Exception as exc:
            self._append_log("ERROR", f"加载 profiles 失败: {exc}")
            return
        self.profiles = data.get("profiles", [])
        ids = [p["id"] for p in self.profiles]
        target = None
        for cand in (select, self.current_id, data.get("lastProfile")):
            if cand in ids:
                target = cand
                break
        if target is None and self.profiles:
            target = self.profiles[0]["id"]
        self._fill_list(keep_selection=False)
        if target:
            idx = ids.index(target)
            self.listbox.selection_set(idx)
            self.listbox.see(idx)
            self.current_id = target
            if not keep_editor or self._prof is None or self._prof.get("id") != target:
                self._load_editor(self._selected_profile())
        else:
            self.current_id = None
            self._load_editor(None)

    def _fill_list(self, keep_selection=True):
        """列表状态标识：运行中 = 绿字绿底 + （运行中）；停用 = 灰字；其余 = 常态。"""
        cur = self.current_id
        self.listbox.delete(0, "end")
        for i, p in enumerate(self.profiles):
            if p["id"] == self.running_id:
                text = f"▶ {p.get('name', '?')}（运行中）"
                self.listbox.insert("end", text)
                self.listbox.itemconfig(i, fg=C["ok"], bg=C["runbg"],
                                        selectbackground=C["runbg"],
                                        selectforeground=C["ok"])
            elif p.get("enabled"):
                text = f"● {p.get('name', '?')}"
                self.listbox.insert("end", text)
                self.listbox.itemconfig(i, fg=C["text"])
            else:
                text = f"○ {p.get('name', '?')}（已停用）"
                self.listbox.insert("end", text)
                self.listbox.itemconfig(i, fg=C["dim"])
        if keep_selection and cur:
            try:
                idx = [p["id"] for p in self.profiles].index(cur)
                self.listbox.selection_set(idx)
                self.listbox.see(idx)
            except ValueError:
                pass

    def _selected_profile(self):
        if self.current_id is None:
            return None
        for p in self.profiles:
            if p["id"] == self.current_id:
                return p
        return None

    def _profile_name(self, pid):
        for p in self.profiles:
            if p["id"] == pid:
                return p.get("name", pid)
        return None

    def _load_editor(self, prof):
        self._prof = prof
        if prof is None:
            for var in (self.name_var, self.baseurl_var, self.envvar_var,
                        self.literal_var, self.model_var, self.opus_var,
                        self.sonnet_var, self.haiku_var, self.subagent_var):
                var.set("")
            self.preset_var.set("custom")
            self.clear_lit_var.set(False)
            self.extraenv_text.configure(state="normal")
            self.extraenv_text.delete("1.0", "end")
            self.extraenv_text.configure(state="disabled")
            self.key_preview.config(text="")
            self.running_badge.config(text="")
            for w in self.editable:
                w.configure(state="disabled")
            self.save_btn.configure(state="disabled")
            return
        official = bool(prof.get("official"))
        self.name_var.set(prof.get("name", ""))
        self.preset_var.set(self._label_for(prof.get("preset") or "custom"))
        self.baseurl_var.set(prof.get("baseUrl", ""))
        self.envvar_var.set(prof.get("authTokenEnvVar", ""))
        self.literal_var.set("")
        self.clear_lit_var.set(False)
        self.model_var.set(prof.get("model", ""))
        self.opus_var.set(prof.get("opusModel", ""))
        self.sonnet_var.set(prof.get("sonnetModel", ""))
        self.haiku_var.set(prof.get("haikuModel", ""))
        self.subagent_var.set(prof.get("subagentModel", ""))
        extra = prof.get("extraEnv") or {}
        self.extraenv_text.configure(state="normal")
        self.extraenv_text.delete("1.0", "end")
        if extra:
            self.extraenv_text.insert("1.0", "\n".join(
                f"{k}={v}" for k, v in extra.items()))
        self.extraenv_text.configure(state="disabled" if official else "normal")
        if official:
            self.key_preview.config(text="官方模式：claude.ai 账号登录，无 key",
                                    fg=C["dim"])
        elif prof.get("keyResolved"):
            self.key_preview.config(text=f"✓ 已解析 {prof.get('keyPreview', '')}",
                                    fg=C["ok"])
        else:
            self.key_preview.config(text=prof.get("keyError") or "未配置 key",
                                    fg=C["warn"])
        state = "disabled" if official else "normal"
        for w in self.editable:
            w.configure(state=state)
        self.save_btn.configure(state="disabled" if official else "normal")
        self._refresh_badge()

    def _refresh_badge(self):
        """编辑区顶部的运行状态徽标。"""
        prof = self._selected_profile()
        if prof is None:
            self.running_badge.config(text="")
        elif prof["id"] == self.running_id:
            self.running_badge.config(text="▶ 当前正在运行（模型选择器里选档位即可）",
                                      fg=C["ok"])
        else:
            self.running_badge.config(text="○ 未运行", fg=C["dim"])

    # ------------------------------------------------------------------ 事件处理

    def _on_select(self, _event=None):
        sel = self.listbox.curselection()
        if not sel:
            return
        pid = self.profiles[sel[0]]["id"]
        if pid != self.current_id:
            self.current_id = pid
            self._load_editor(self._selected_profile())

    def _on_preset_change(self, label):
        p = self.presets.get(self.preset_map.get(label)) or {}
        if not p:
            return
        self.baseurl_var.set(p.get("baseUrl", ""))
        self.envvar_var.set(p.get("authTokenEnvVar", ""))
        self.model_var.set(p.get("model", ""))
        self.opus_var.set(p.get("opusModel", ""))
        self.sonnet_var.set(p.get("sonnetModel", ""))
        self.haiku_var.set(p.get("haikuModel", ""))
        self.subagent_var.set(p.get("subagentModel", ""))
        self.saved_lbl.config(text="已按预设填充（记得点保存）", fg=C["warn"])

    def on_detect_key(self):
        prof = self._prof
        if prof is None or prof.get("official"):
            return
        try:
            data = self.api.get("/api/profiles")
        except Exception as exc:
            self.key_preview.config(text=f"检测失败: {exc}", fg=C["err"])
            return
        for p in data.get("profiles", []):
            if p["id"] == prof["id"]:
                if p.get("keyResolved"):
                    self.key_preview.config(
                        text=f"✓ 已解析 {p.get('keyPreview', '')}", fg=C["ok"])
                else:
                    self.key_preview.config(
                        text=p.get("keyError") or "未配置 key", fg=C["warn"])
                return

    def _editor_dirty(self):
        p = self._prof
        if p is None or p.get("official"):
            return False
        cur = {
            "name": self.name_var.get().strip(),
            "preset": self.preset_map.get(self.preset_var.get(), "custom"),
            "baseUrl": self.baseurl_var.get().strip(),
            "authTokenEnvVar": self.envvar_var.get().strip(),
            "model": self.model_var.get().strip(),
            "opusModel": self.opus_var.get().strip(),
            "sonnetModel": self.sonnet_var.get().strip(),
            "haikuModel": self.haiku_var.get().strip(),
            "subagentModel": self.subagent_var.get().strip(),
            "extraEnv": _parse_extraenv(self.extraenv_text.get("1.0", "end")),
        }
        for k, v in cur.items():
            if k == "extraEnv":
                if v != (p.get("extraEnv") or {}):
                    return True
            elif p.get(k, "") != v:
                return True
        if self.literal_var.get().strip() or self.clear_lit_var.get():
            return True
        return False

    def on_save(self, silent=False):
        prof = self._prof
        if prof is None:
            return False
        if prof.get("official"):
            if not silent:
                messagebox.showinfo("官方模式", "官方 profile 不允许编辑")
            return False
        payload = {
            "id": prof["id"],
            "name": self.name_var.get().strip(),
            "preset": self.preset_map.get(self.preset_var.get(), "custom"),
            "baseUrl": self.baseurl_var.get().strip(),
            "authTokenEnvVar": self.envvar_var.get().strip(),
            "model": self.model_var.get().strip(),
            "opusModel": self.opus_var.get().strip(),
            "sonnetModel": self.sonnet_var.get().strip(),
            "haikuModel": self.haiku_var.get().strip(),
            "subagentModel": self.subagent_var.get().strip(),
            "extraEnv": _parse_extraenv(self.extraenv_text.get("1.0", "end")),
            "enabled": bool(prof.get("enabled", True)),
        }
        if self.clear_lit_var.get():
            payload["clearLiteral"] = True
        else:
            lit = self.literal_var.get().strip()
            if lit:
                payload["authTokenLiteral"] = lit
        try:
            self.api.post("/api/profiles", payload, timeout=30)
        except Exception as exc:
            if not silent:
                messagebox.showerror("保存失败", str(exc))
            else:
                self._append_log("ERROR", f"保存失败: {exc}")
            return False
        self.saved_lbl.config(text=f"已保存 {time.strftime('%H:%M:%S')}",
                              fg=C["ok"])
        self._reload_profiles(select=prof["id"])
        return True

    def on_launch(self):
        prof = self._selected_profile()
        if prof is None:
            messagebox.showinfo("提示", "先在左侧选择一个 profile")
            return
        if self.busy:
            return
        if self._editor_dirty():
            if messagebox.askyesno("未保存的修改",
                                   f"「{prof['name']}」有未保存的修改，是否先保存再切换？"):
                if not self.on_save(silent=True):
                    return
        if not prof.get("enabled"):
            messagebox.showinfo("已停用",
                                f"「{prof['name']}」已停用（后端会拒绝启动），"
                                "请先点「启用/停用」启用后再启动。")
            return
        if not messagebox.askyesno(
                "确认切换",
                f"将关闭当前运行的 Claude Desktop，改用「{prof['name']}」启动。\n"
                "未保存的对话会丢失，继续？"):
            return
        self._set_busy(True)
        threading.Thread(target=self._do_launch, args=(prof["id"],),
                         daemon=True).start()

    def _do_launch(self, pid):
        try:
            res = self.api.post("/api/launch", {"profileId": pid}, timeout=180)
        except Exception as exc:
            res = {"ok": False, "error": str(exc)}
        self.events.put(("launch_done", res))

    def on_kill(self):
        if not messagebox.askyesno("确认", "停止当前运行的 Claude Desktop？"):
            return
        try:
            self.api.post("/api/kill", {}, timeout=60)
        except Exception as exc:
            messagebox.showerror("失败", str(exc))
        self._refresh_status_once()

    def on_toggle(self):
        prof = self._selected_profile()
        if prof is None:
            return
        try:
            self.api.post(f"/api/profiles/{prof['id']}/toggle", {}, timeout=30)
        except Exception as exc:
            messagebox.showerror("失败", str(exc))
            return
        self._reload_profiles(select=prof["id"], keep_editor=True)

    def on_new(self):
        name = simpledialog.askstring("新建 profile", "名称：", parent=self.root)
        if not name:
            return
        try:
            res = self.api.post("/api/profiles", {"name": name}, timeout=30)
        except Exception as exc:
            messagebox.showerror("新建失败", str(exc))
            return
        self._reload_profiles(select=res.get("id"))

    def on_delete(self):
        prof = self._selected_profile()
        if prof is None:
            return
        if prof.get("official"):
            messagebox.showinfo("提示", "官方 profile 不可删除")
            return
        if not messagebox.askyesno("确认", f"删除「{prof['name']}」？"):
            return
        try:
            self.api.delete(f"/api/profiles/{prof['id']}")
        except Exception as exc:
            messagebox.showerror("删除失败", str(exc))
            return
        self._reload_profiles(select=None)

    def on_refresh(self):
        self._reload_profiles(keep_editor=True)
        self._refresh_status_once()

    def on_toggle_theme(self):
        self.theme = "light" if self.theme == "dark" else "dark"
        C.update(THEMES[self.theme])
        _save_theme(self.theme)
        log.info("切换主题: %s", self.theme)
        self._rebuild()

    def _rebuild(self):
        """换肤：销毁全部控件后重建，保留选中项与完整日志历史。"""
        for jid in self._after_ids.values():
            try:
                self.root.after_cancel(jid)
            except tk.TclError:
                pass
        self._after_ids = {}
        keep_id = self.current_id
        self.log_seq = 0
        for w in self.root.winfo_children():
            w.destroy()
        self._build()
        self._load_presets()
        self._reload_profiles(select=keep_id)
        self._refresh_status_once()
        self._tick_logs()
        self._after_ids["events"] = self.root.after(150, self._drain_events)
        self._after_ids["status"] = self.root.after(4000, self._tick_status)
        if self.busy:
            self._set_busy(True)

    def _on_close(self):
        if self.busy and not messagebox.askyesno(
                "提示", "正在切换模型，强制退出可能导致 Claude Desktop 停在关闭状态。确定退出？"):
            return
        self.root.destroy()

    # ------------------------------------------------------------------ 状态/日志轮询

    def _set_busy(self, busy):
        self.busy = busy
        self.launch_btn.configure(state="disabled" if busy else "normal")
        if busy:
            self.dot.config(fg=C["warn"])
            self.status_lbl.config(text="切换中…（关闭旧实例→改写配置→启动）")

    def _refresh_status_once(self):
        try:
            self._apply_status(self.api.get("/api/status"))
        except Exception as exc:
            log.warning("状态刷新失败: %s", exc)

    def _tick_status(self):
        self._refresh_status_once()
        self._after_ids["status"] = self.root.after(4000, self._tick_status)

    def _apply_status(self, st):
        rid = st.get("runningProfile")
        if rid != self.running_id:
            self.running_id = rid
            self._fill_list()
            self._refresh_badge()
        if self.busy:
            return
        running = bool(st.get("running"))
        self.dot.config(fg=C["ok"] if running else C["dim"])
        if running:
            name = self._profile_name(rid) or "?"
            appdir = st.get("appDir") or ""
            ver = ""
            if "app-" in appdir:
                ver = appdir.split("app-")[-1].strip("\\/")
            self.status_lbl.config(text=f"运行中：{name}"
                                         + (f"（{ver}）" if ver else ""))
        else:
            self.status_lbl.config(text="未运行")
        if st.get("lastError") and st.get("lastError") != self.last_error_seen:
            self.last_error_seen = st["lastError"]
            self._append_log("ERROR", f"上次操作失败: {st['lastError']}")

    def _tick_logs(self):
        try:
            data = self.api.get(f"/api/logs?since={self.log_seq}")
        except Exception:
            data = None
        if data:
            for e in data.get("entries", []):
                self._append_log(e.get("level", "INFO"), e.get("msg", ""))
            if data.get("latest"):
                self.log_seq = data["latest"]
        self._after_ids["logs"] = self.root.after(2000, self._tick_logs)

    def _append_log(self, level, msg):
        tag = {"ERROR": "err", "CRITICAL": "err",
               "WARNING": "warn", "WARN": "warn"}.get(level, "info")
        self.log_text.configure(state="normal")
        self.log_text.insert("end", msg + "\n", tag)
        if int(self.log_text.index("end-1c").split(".")[0]) > 400:
            self.log_text.delete("1.0", "2.0")
        self.log_text.configure(state="disabled")
        self.log_text.see("end")

    # ------------------------------------------------------------------ 事件队列（跨线程）

    def _drain_events(self):
        try:
            while True:
                kind, payload = self.events.get_nowait()
                if kind == "focus":
                    self._lift_window()
                elif kind == "launch_done":
                    self._set_busy(False)
                    res = payload or {}
                    if res.get("ok"):
                        self._append_log("INFO", "✓ 切换完成")
                    else:
                        self._append_log("ERROR",
                                         f"切换失败: {res.get('error')}")
                        messagebox.showerror("切换失败",
                                             res.get("error") or "未知错误")
                    self._refresh_status_once()
        except queue.Empty:
            pass
        self._after_ids["events"] = self.root.after(150, self._drain_events)

    def _lift_window(self):
        """把窗口唤到前台（重复点击开始菜单图标时由 /api/focus 触发）。"""
        try:
            self.root.deiconify()
            self.root.lift()
            self.root.attributes("-topmost", True)
            self.root.after(250, lambda: self.root.attributes("-topmost", False))
            if sys.platform == "win32":
                import ctypes
                hwnd = ctypes.windll.user32.GetAncestor(self.root.winfo_id(), 2)
                ctypes.windll.user32.ShowWindow(hwnd, 9)      # SW_RESTORE
                ctypes.windll.user32.SetForegroundWindow(hwnd)
        except Exception:
            log.warning("抬升窗口失败", exc_info=True)


def run(port, event_queue=None):
    """打开原生窗口并进入主循环；窗口关闭即返回。"""
    root = tk.Tk()
    app = App(root, Api(port), event_queue)
    log.info("tkinter 原生窗口已打开（端口 %s）", port)
    root.mainloop()
    log.info("GUI 窗口已关闭")
    return 0
