# -*- coding: utf-8 -*-
"""Monitor 桌面面板：独立窗口程序，纯本地，不依赖浏览器。

六个板块（概览 / 统计 / 详细 / 分类 / 周报 / 设置），直接读本机数据库组装，
每 15 秒自动刷新。运行时没有 AI、没有网络、没有 HTML 页面。
"""

import os
import sys
import threading
import traceback
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

# pythonw 启动时 stdout / stderr 为 None，先兜住，避免任何 print 抛异常
try:
    if sys.stdout is None or sys.stderr is None:
        _null = open(os.devnull, "w", encoding="utf-8")
        if sys.stdout is None:
            sys.stdout = _null
        if sys.stderr is None:
            sys.stderr = _null
except Exception:
    pass

import tkinter as tk
from tkinter import ttk, messagebox

import autostart
import config
import report
import runtime

BG = "#f7f8fa"
CARD = "#ffffff"
INK = "#0f172a"
MUTED = "#64748b"
ACCENT = "#2563eb"
BORDER = "#e2e8f0"
GOOD = "#15803d"
BAD = "#b91c1c"
FONT = ("Microsoft YaHei UI", 10)
FONT_S = ("Microsoft YaHei UI", 9)
FONT_B = ("Microsoft YaHei UI", 11, "bold")
FONT_TITLE = ("Microsoft YaHei UI", 15, "bold")

INACTIVE = ("空闲", "离开", "挂起")


def fmt(sec):
    return report.fmt(sec)


def pct(v, total):
    return "%.0f%%" % (v / total * 100) if total else "0%"


def _single_instance():
    """Windows 文件锁：只允许开一个面板窗口，进程退出自动释放。"""
    try:
        import msvcrt
        f = open(str(config.DATA_DIR / "panel.lock"), "a+")
        try:
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            return f
        except OSError:
            f.close()
            return None
    except Exception:
        return True   # 拿不到锁也不阻止使用


class App:
    VIEWS = [("overview", "概览"), ("stats", "统计"), ("detail", "详细"),
             ("category", "分类"), ("weekly", "周报"), ("settings", "设置")]

    def __init__(self):
        self.lock = _single_instance()
        self.root = tk.Tk()
        if self.lock is None:
            try:
                messagebox.showinfo("Monitor", "面板已经在运行了。")
            except Exception:
                pass
            self.root.destroy()
            return
        self.root.title("Monitor · 电脑使用分析")
        self.root.geometry("1120x720")
        self.root.minsize(920, 600)
        self.root.configure(bg=BG)
        self._style()
        self.data = None
        self.view = "overview"
        self.range = "today"
        self.d1 = tk.StringVar()
        self.d2 = tk.StringVar()
        self.d1.set(date.today().isoformat())
        self.d2.set(date.today().isoformat())
        self.nav_buttons = {}
        self.busy = tk.StringVar(value="")
        self._build()
        self.refresh()
        self.root.after(15000, self._tick)
        self.root.mainloop()

    # ---------- 外观 ----------
    def _style(self):
        st = ttk.Style()
        try:
            st.theme_use("clam")
        except Exception:
            pass
        st.configure(".", background=BG, foreground=INK, font=FONT)
        st.configure("TFrame", background=BG)
        st.configure("TLabel", background=BG, foreground=INK, font=FONT)
        st.configure("H2.TLabel", font=FONT_B, foreground=INK, background=BG)
        st.configure("Muted.TLabel", foreground=MUTED, font=FONT_S, background=BG)
        st.configure("Card.TLabel", background=CARD, foreground=INK, font=FONT)
        st.configure("TButton", font=FONT, padding=(10, 5))
        st.configure("Sel.TButton", background=ACCENT, foreground="#ffffff",
                     font=FONT, padding=(10, 5), borderwidth=0)
        st.configure("Treeview", background="#ffffff", fieldbackground="#ffffff",
                     foreground=INK, rowheight=26, font=FONT, borderwidth=1)
        st.configure("Treeview.Heading", font=FONT_B, background="#eef2f7",
                     foreground=INK, padding=(6, 5))
        st.map("Treeview", background=[("selected", "#dbeafe")])
        st.configure("TEntry", font=FONT, padding=3)

    def _build(self):
        # 顶部工具栏
        top = tk.Frame(self.root, bg=CARD, height=54,
                       highlightbackground=BORDER, highlightthickness=1)
        top.pack(side="top", fill="x")
        tk.Label(top, text="Monitor", bg=CARD, fg=ACCENT,
                 font=FONT_TITLE).pack(side="left", padx=(16, 4), pady=10)
        tk.Label(top, text="电脑使用分析", bg=CARD, fg=MUTED,
                 font=FONT_S).pack(side="left", pady=10)

        seg = tk.Frame(top, bg=CARD)
        seg.pack(side="left", padx=(22, 8))
        self.range_buttons = {}
        for key, label in (("today", "今日"), ("week", "本周"), ("all", "全部")):
            b = ttk.Button(seg, text=label,
                           command=lambda k=key: self.set_range(k))
            b.pack(side="left", padx=2)
            self.range_buttons[key] = b

        tk.Label(top, text="自选", bg=CARD, fg=MUTED, font=FONT_S).pack(side="left", padx=(12, 4))
        ttk.Entry(top, textvariable=self.d1, width=12).pack(side="left")
        tk.Label(top, text="→", bg=CARD, fg=MUTED).pack(side="left", padx=3)
        ttk.Entry(top, textvariable=self.d2, width=12).pack(side="left")
        ttk.Button(top, text="应用", command=self.apply_custom).pack(side="left", padx=5)

        ttk.Button(top, text="立即刷新", command=lambda: self.refresh(force=True))\
            .pack(side="right", padx=14)
        self.range_label = tk.Label(top, text="", bg=CARD, fg=MUTED, font=FONT_S)
        self.range_label.pack(side="right", padx=8)

        # 主体：左导航 + 右滚动内容
        body = tk.Frame(self.root, bg=BG)
        body.pack(side="top", fill="both", expand=True)
        nav = tk.Frame(body, bg=CARD, width=150,
                       highlightbackground=BORDER, highlightthickness=1)
        nav.pack(side="left", fill="y")
        nav.pack_propagate(False)
        tk.Label(nav, text="板块", bg=CARD, fg=MUTED, font=FONT_S)\
            .pack(anchor="w", padx=16, pady=(16, 6))
        for key, label in self.VIEWS:
            b = ttk.Button(nav, text="  " + label,
                           command=lambda k=key: self.set_view(k))
            b.pack(fill="x", padx=10, pady=3, ipady=5)
            self.nav_buttons[key] = b
        tk.Label(nav, text="纯本地 · 不联网\n数据永不删除", bg=CARD, fg=MUTED,
                 font=FONT_S, justify="left").pack(side="bottom", anchor="w", padx=16, pady=16)

        self.canvas = tk.Canvas(body, bg=BG, highlightthickness=0)
        self.scrollbar = ttk.Scrollbar(body, orient="vertical",
                                       command=self.canvas.yview)
        self.content = tk.Frame(self.canvas, bg=BG)
        self._win = self.canvas.create_window((0, 0), window=self.content, anchor="nw")
        self.content.bind("<Configure>", lambda e: self.canvas.configure(
            scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfig(
            self._win, width=e.width - 4))
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.canvas.pack(side="left", fill="both", expand=True, padx=(12, 0), pady=10)
        self.scrollbar.pack(side="right", fill="y", pady=10)
        self.canvas.bind_all("<MouseWheel>", lambda e: self.canvas.yview_scroll(
            int(-1 * (e.delta / 120)), "units"))

        # 底部状态栏
        bar = tk.Frame(self.root, bg=CARD, height=30,
                       highlightbackground=BORDER, highlightthickness=1)
        bar.pack(side="bottom", fill="x")
        self.status = tk.Label(bar, text="", bg=CARD, fg=MUTED, font=FONT_S,
                               anchor="w")
        self.status.pack(side="left", padx=14)
        self.busy_label = tk.Label(bar, textvariable=self.busy, bg=CARD,
                                   fg=ACCENT, font=FONT_S)
        self.busy_label.pack(side="right", padx=14)
        self._mark_buttons()

    # ---------- 通用控件 ----------
    def _clear(self):
        for w in self.content.winfo_children():
            w.destroy()

    def heading(self, text, note=""):
        f = tk.Frame(self.content, bg=BG)
        f.pack(fill="x", pady=(4, 2))
        tk.Label(f, text=text, bg=BG, fg=INK, font=FONT_TITLE).pack(side="left")
        if note:
            tk.Label(f, text=note, bg=BG, fg=MUTED, font=FONT_S).pack(side="left", padx=10)

    def cards(self, items):
        f = tk.Frame(self.content, bg=BG)
        f.pack(fill="x", pady=(6, 8))
        for i, (k, v) in enumerate(items):
            c = tk.Frame(f, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
            tk.Label(c, text=k, bg=CARD, fg=MUTED, font=FONT_S)\
                .pack(anchor="w", padx=14, pady=(10, 0))
            tk.Label(c, text=v, bg=CARD, fg=INK,
                     font=("Microsoft YaHei UI", 17, "bold"))\
                .pack(anchor="w", padx=14, pady=(2, 12))
            c.grid(row=0, column=i, sticky="nsew", padx=(0, 8), pady=2)
            f.grid_columnconfigure(i, weight=1)

    def table(self, title, cols, rows, height=9, note=""):
        tk.Label(self.content, text=title, bg=BG, fg=INK, font=FONT_B)\
            .pack(anchor="w", pady=(12, 0))
        if note:
            tk.Label(self.content, text=note, bg=BG, fg=MUTED, font=FONT_S)\
                .pack(anchor="w")
        fr = tk.Frame(self.content, bg=BG)
        fr.pack(fill="x", pady=(5, 2))
        tv = ttk.Treeview(fr, columns=[c[0] for c in cols], show="headings",
                          height=height, style="Treeview")
        for key, label, width, anchor in cols:
            tv.heading(key, text=label)
            tv.column(key, width=width, anchor=anchor)
        for r in rows:
            tv.insert("", "end", values=r)
        sb = ttk.Scrollbar(fr, orient="vertical", command=tv.yview)
        tv.configure(yscrollcommand=sb.set)
        tv.pack(side="left", fill="x", expand=True)
        sb.pack(side="right", fill="y")
        if not rows:
            tk.Label(self.content, text="（暂无数据）", bg=BG, fg=MUTED,
                     font=FONT_S).pack(anchor="w")
        return tv

    def note(self, text):
        tk.Label(self.content, text=text, bg=BG, fg=MUTED, font=FONT_S,
                 wraplength=900, justify="left").pack(anchor="w", pady=(10, 4))

    # ---------- 数据 ----------
    def days_of(self):
        ds = self.data["days"] if self.data else []
        today = date.today()
        if self.range == "today":
            return [d for d in ds if d["day"] == today.isoformat()]
        if self.range == "week":
            start = (today - timedelta(days=today.weekday())).isoformat()
            return [d for d in ds if d["day"] >= start]
        if self.range == "custom":
            return [d for d in ds if self.d1.get() <= d["day"] <= self.d2.get()]
        return ds

    def aggregate(self, days):
        apps, browsers, cats, sites = {}, {}, {}, {}
        use = br = hang = idle = pri = 0
        for d in days:
            use += d["in_use"]
            br += d.get("browser", 0)
            hang += d["by_cat"].get("挂起", 0)
            idle += d["idle"] + d["leave"]
            pri += d["private"]
            for k, v in d["by_app"].items():
                apps[k] = apps.get(k, 0) + v
            for k, v in d.get("by_browser", {}).items():
                browsers[k] = browsers.get(k, 0) + v
            for k, v in d["by_cat"].items():
                n = "桌面应用" if k == "应用" else k
                cats[n] = cats.get(n, 0) + v
            for r in d["domains"]:
                e = sites.setdefault(r["domain"], {
                    "name": r.get("name") or r["domain"],
                    "domain": r["domain"], "category": r["category"], "visits": 0})
                e["visits"] += r["visits"]
        return {"apps": apps, "browsers": browsers, "cats": cats,
                "sites": sorted(sites.values(), key=lambda x: -x["visits"]),
                "use": use, "browser": br, "desktop": use - br,
                "hang": hang, "idle": idle, "private": pri}

    @staticmethod
    def _top(d, n=10):
        return sorted(d.items(), key=lambda x: -x[1])[:n]

    # ---------- 视图 ----------
    def render(self):
        pos = self.canvas.yview()[0]
        self._clear()
        days = self.days_of()
        a = self.aggregate(days)
        fn = getattr(self, "view_" + self.view)
        fn(days, a)
        self.canvas.update_idletasks()
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        self.canvas.yview_moveto(pos)
        self._mark_buttons()
        label = {"today": "今日", "week": "本周", "all": "全部",
                 "custom": self.d1.get() + " ~ " + self.d2.get()}[self.range]
        self.range_label.config(text="当前区间：" + label + "（%d 天有数据）" % len(days))

    def view_overview(self, days, a):
        self.heading("概览", "桌面应用与浏览器分开统计；挂起时间不计入使用")
        self.cards([("在用时长", fmt(a["use"])),
                    ("桌面应用", fmt(a["desktop"])),
                    ("浏览器（含隐私）", fmt(a["browser"])),
                    ("挂起（未使用）", fmt(a["hang"])),
                    ("浏览器·隐私", fmt(a["private"]))])
        self.table("桌面应用 Top 8",
                   [("n", "应用", 240, "w"), ("t", "时长", 110, "w"),
                    ("p", "占在用", 100, "w")],
                   [[k, fmt(v), pct(v, a["use"])]
                    for k, v in self._top(a["apps"], 8)], 8,
                   "仅本机安装的桌面程序，中文名；浏览器不算应用")
        self.table("浏览器明细",
                   [("n", "浏览器", 240, "w"), ("t", "时长", 110, "w"),
                    ("p", "占浏览器", 110, "w")],
                   [[k, fmt(v), pct(v, a["browser"])]
                    for k, v in self._top(a["browsers"], 8)], 8,
                   "夸克、QQ 浏览器、360、搜狗、UC 等一律算浏览器")
        self.table("访问过的网站 Top 10",
                   [("n", "网站", 190, "w"), ("c", "类别", 90, "w"),
                    ("d", "主域名", 200, "w"), ("v", "访问次数", 110, "w"),
                    ("p", "占比", 90, "w")],
                   [[r["name"], r["category"], r["domain"],
                     "%d 次" % r["visits"], pct(r["visits"], sum(x["visits"] for x in a["sites"]))]
                    for r in a["sites"][:10]], 10,
                   "按具体站点明细展示；访问次数 ≠ 停留时长")
        self.table("类别汇总（每类包含哪些网站）",
                   [("c", "类别", 100, "w"), ("v", "访问次数", 130, "w"),
                    ("s", "包含网站", 500, "w")],
                   self.cat_rows(a["sites"]), 6,
                   "大类只作溯源，不再当主角")

    @staticmethod
    def cat_rows(sites):
        m = defaultdict(lambda: {"n": 0, "sites": []})
        for r in sites:
            e = m[r["category"]]
            e["n"] += r["visits"]
            if r["name"] not in e["sites"]:
                e["sites"].append(r["name"])
        total = sum(v["n"] for v in m.values()) or 1
        return [[cat, "%d 次（%s）" % (v["n"], pct(v["n"], total)),
                 "、".join(v["sites"][:8]) + (" 等" if len(v["sites"]) > 8 else "")]
                for cat, v in sorted(m.items(), key=lambda x: -x[1]["n"])]

    def view_stats(self, days, a):
        self.heading("统计", "每日趋势与分布")
        self.cards([("在用总时长", fmt(a["use"])),
                    ("日均", fmt(a["use"] / len(days) if days else 0)),
                    ("桌面应用", fmt(a["desktop"])),
                    ("浏览器", fmt(a["browser"])),
                    ("挂起", fmt(a["hang"]))])
        self.trend(days)
        self.table("类别分布（在用时长）",
                   [("c", "类别", 200, "w"), ("t", "时长", 130, "w"),
                    ("p", "占比", 100, "w")],
                   [[k, fmt(v), pct(v, a["use"])]
                    for k, v in self._top(
                        {k: v for k, v in a["cats"].items() if k not in INACTIVE}, 10)], 10)
        self.table("网站分布（访问次数）",
                   [("n", "网站", 210, "w"), ("c", "类别", 110, "w"),
                    ("v", "访问次数", 120, "w")],
                   [[r["name"], r["category"], "%d 次" % r["visits"]]
                    for r in a["sites"][:15]], 12)

    def trend(self, days):
        tk.Label(self.content, text="每日在用趋势", bg=BG, fg=INK,
                 font=FONT_B).pack(anchor="w", pady=(12, 0))
        ds = days[-30:]
        w = max(560, self.canvas.winfo_width() - 60)
        h = 200
        c = tk.Canvas(self.content, width=w, height=h, bg=CARD,
                      highlightbackground=BORDER, highlightthickness=1)
        c.pack(fill="x", pady=5)
        if not ds:
            c.create_text(w / 2, h / 2, text="暂无数据", fill=MUTED, font=FONT)
            return
        vals = [d["in_use"] / 3600.0 for d in ds]
        mx = max(vals) or 1
        left, right, top, bottom = 44, 16, 18, 34
        n = len(ds)
        slot = (w - left - right) / n
        bw = max(3, min(38, slot * 0.62))
        for i, v in enumerate(vals):
            x = left + i * slot + (slot - bw) / 2
            bh = (h - top - bottom) * v / mx
            c.create_rectangle(x, h - bottom - bh, x + bw, h - bottom,
                               fill=ACCENT, outline="")
            if n <= 16 or i % max(1, n // 12) == 0:
                c.create_text(x + bw / 2, h - bottom + 12, text=ds[i]["day"][5:],
                              fill=MUTED, font=("Microsoft YaHei UI", 8))
            if v > 0:
                c.create_text(x + bw / 2, h - bottom - bh - 10,
                              text="%.1fh" % v, fill=INK,
                              font=("Microsoft YaHei UI", 8))
        for j in range(3):
            y = h - bottom - (h - top - bottom) * j / 2
            c.create_line(left - 6, y, w - right, y, fill="#eef2f7")
            c.create_text(left - 10, y, text="%.1f" % (mx * j / 2),
                          fill=MUTED, anchor="e", font=("Microsoft YaHei UI", 8))

    def view_detail(self, days, a):
        self.heading("详细", "活动流水，只到应用 / 浏览器粒度；不记录窗口标题和 URL")
        samples = self.data["samples"] if self.data else []
        keys = {d["day"] for d in days}
        rows = []
        for r in samples:
            if r["day"] not in keys:
                continue
            t = datetime.fromtimestamp(r["ts"]).strftime("%m-%d %H:%M:%S")
            rows.append([t, r["app"], r["category"], fmt(r["duration"]),
                         "是" if r.get("is_private") else ""])
            if len(rows) >= 400:
                break
        self.table("最近活动（最多 400 条）",
                   [("t", "时间", 150, "w"), ("a", "名称", 250, "w"),
                    ("c", "类别", 150, "w"), ("d", "时长", 100, "w"),
                    ("p", "隐私", 80, "w")], rows, 18)
        self.note("每 10 秒采样一次；超过 120 秒无键鼠输入且系统无声音时记为「挂起」，不计入任何使用时长。")

    def view_category(self, days, a):
        self.heading("分类", "网站明细与类别溯源")
        total = sum(r["visits"] for r in a["sites"]) or 1
        self.table("具体站点明细",
                   [("n", "网站", 200, "w"), ("c", "类别", 100, "w"),
                    ("d", "主域名", 230, "w"), ("v", "访问次数", 110, "w"),
                    ("p", "占比", 90, "w")],
                   [[r["name"], r["category"], r["domain"],
                     "%d 次" % r["visits"], pct(r["visits"], total)]
                    for r in a["sites"][:100]], 16)
        self.table("类别汇总（每类包含哪些网站）",
                   [("c", "类别", 100, "w"), ("v", "访问次数", 130, "w"),
                    ("s", "包含网站", 500, "w")],
                   self.cat_rows(a["sites"]), 6)
        f = tk.Frame(self.content, bg=BG)
        f.pack(anchor="w", pady=8)
        ttk.Button(f, text="编辑域名分类表",
                   command=lambda: self.open_path(config.DOMAIN_MAP_FILE)).pack(side="left", padx=4)
        ttk.Button(f, text="编辑网站中文名表",
                   command=lambda: self.open_path(config.SITE_NAMES_FILE)).pack(side="left", padx=4)
        ttk.Button(f, text="编辑应用中文名表",
                   command=lambda: self.open_path(config.APP_NAMES_FILE)).pack(side="left", padx=4)
        self.note("分类规则改完，点「立即刷新」即可生效。无痕窗口只记「浏览器·隐私」+ 时长，不产生站点记录。")

    def weekly_bars(self, days):
        """当前区间的单日用时柱状图；选「本周」时固定画周一到周日 7 根柱。"""
        tk.Label(self.content, text="每日用时（单日柱状图）", bg=BG, fg=INK,
                 font=FONT_B).pack(anchor="w", pady=(12, 0))
        if self.range == "week":
            today = date.today()
            monday = today - timedelta(days=today.weekday())
            by_day = {d["day"]: d for d in days}
            ds = []
            for i in range(7):
                key = (monday + timedelta(days=i)).isoformat()
                ds.append(by_day.get(key) or {"day": key, "in_use": 0})
        else:
            ds = days[-14:]
        w = max(560, self.canvas.winfo_width() - 60)
        h = 230
        c = tk.Canvas(self.content, width=w, height=h, bg=CARD,
                      highlightbackground=BORDER, highlightthickness=1)
        c.pack(fill="x", pady=5)
        if not ds:
            c.create_text(w / 2, h / 2, text="暂无数据", fill=MUTED, font=FONT)
            return
        vals = [d["in_use"] / 3600.0 for d in ds]
        mx = max(vals) or 1
        left, right, top, bottom = 48, 16, 26, 44
        n = len(ds)
        slot = (w - left - right) / n
        bw = max(10, min(48, slot * 0.6))
        wk = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
        for i, v in enumerate(vals):
            x = left + i * slot + (slot - bw) / 2
            bh = (h - top - bottom) * v / mx
            if bh > 0:
                c.create_rectangle(x, h - bottom - bh, x + bw, h - bottom,
                                   fill=ACCENT, outline="")
            c.create_text(x + bw / 2, h - bottom - bh - 12,
                          text="%.1fh" % v, fill=INK,
                          font=("Microsoft YaHei UI", 8))
            d = date.fromisoformat(ds[i]["day"])
            c.create_text(x + bw / 2, h - bottom + 11, text=wk[d.weekday()],
                          fill=MUTED, font=("Microsoft YaHei UI", 9))
            c.create_text(x + bw / 2, h - bottom + 27, text=ds[i]["day"][5:],
                          fill=MUTED, font=("Microsoft YaHei UI", 8))
        for j in range(3):
            y = h - bottom - (h - top - bottom) * j / 2
            c.create_line(left - 6, y, w - right, y, fill="#eef2f7")
            c.create_text(left - 10, y, text="%.1f" % (mx * j / 2),
                          fill=MUTED, anchor="e", font=("Microsoft YaHei UI", 8))
        self.note("仅统计在用时长（挂起 / 空闲 / 离开不计入）。柱子上方是当天小时数，横轴按周一到周日排列；切到「全部」时显示最近 14 天。")

    def view_weekly(self, days, a):
        self.heading("周报", "面板内直接查看，不需要打开浏览器")
        self.weekly_bars(days)
        weeks = defaultdict(list)
        for d in days:
            dt = date.fromisoformat(d["day"])
            weeks[dt.isocalendar()[:2]].append(d)
        rows = []
        for (y, wk), ds in sorted(weeks.items(), reverse=True):
            ag = self.aggregate(ds)
            top_app = self._top(ag["apps"], 3)
            top_site = ag["sites"][:3]
            rows.append(["%d 年第 %02d 周" % (y, wk),
                         ds[0]["day"] + " ~ " + ds[-1]["day"],
                         fmt(ag["use"]), fmt(ag["desktop"]), fmt(ag["browser"]),
                         "、".join(k for k, _ in top_app) or "—",
                         "、".join(r["name"] for r in top_site) or "—"])
        self.table("按周汇总",
                   [("w", "周次", 130, "w"), ("r", "区间", 180, "w"),
                    ("u", "在用", 90, "w"), ("d", "桌面应用", 100, "w"),
                    ("b", "浏览器", 100, "w"), ("a", "Top 3 应用", 220, "w"),
                    ("s", "Top 3 网站", 220, "w")], rows, 10)
        files = sorted(config.WEEKLY_DIR.glob("*.html"), reverse=True)
        self.table("已归档的周报文件",
                   [("n", "文件", 220, "w"), ("t", "生成时间", 180, "w")],
                   [[p.name, datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d %H:%M")]
                    for p in files], 6,
                   "每周日 10:00 本地自动生成，不推送、不弹窗")
        f = tk.Frame(self.content, bg=BG)
        f.pack(anchor="w", pady=8)
        ttk.Button(f, text="立即生成本周周报", command=self.build_weekly)\
            .pack(side="left", padx=4)
        ttk.Button(f, text="打开周报目录",
                   command=lambda: self.open_path(config.WEEKLY_DIR)).pack(side="left", padx=4)
        self.note("周报 HTML 只是归档文件；上面的表格才是面板里的查看方式。")

    def view_settings(self, days, a):
        self.heading("设置", "运行控制与口径说明")
        pid = runtime.collector_pid()
        ast = autostart.status()
        self.cards([("采集器", "运行中 pid=%d" % pid if pid else "未运行"),
                    ("开机自启", "已启用" if ast["collector"] else "未启用"),
                    ("开机显示面板", "是" if ast["panel"] else "否"),
                    ("累计样本", "%d 条" % (report.db.counts()["samples"],))])

        tk.Label(self.content, text="运行控制", bg=BG, fg=INK,
                 font=FONT_B).pack(anchor="w", pady=(12, 0))
        f = tk.Frame(self.content, bg=BG)
        f.pack(anchor="w", pady=6)
        ttk.Button(f, text="启用开机自启（开机自动采集，不弹窗）",
                   command=lambda: self.on_autostart(True)).pack(side="left", padx=4)
        ttk.Button(f, text="取消开机自启",
                   command=lambda: self.on_autostart(False)).pack(side="left", padx=4)
        f2 = tk.Frame(self.content, bg=BG)
        f2.pack(anchor="w", pady=6)
        ttk.Button(f2, text="开机时同时显示面板",
                   command=lambda: self.on_panel_autostart(True)).pack(side="left", padx=4)
        ttk.Button(f2, text="开机只后台采集",
                   command=lambda: self.on_panel_autostart(False)).pack(side="left", padx=4)
        f3 = tk.Frame(self.content, bg=BG)
        f3.pack(anchor="w", pady=6)
        ttk.Button(f3, text="启动采集", command=self.on_start).pack(side="left", padx=4)
        ttk.Button(f3, text="停止采集", command=self.on_stop).pack(side="left", padx=4)
        ttk.Button(f3, text="打开数据目录",
                   command=lambda: self.open_path(config.DATA_DIR)).pack(side="left", padx=4)
        ttk.Button(f3, text="打开每日归档",
                   command=lambda: self.open_path(config.DAILY_DIR)).pack(side="left", padx=4)

        cfg = self.data["config"] if self.data else {}
        self.table("当前配置", [("k", "项目", 220, "w"), ("v", "值", 680, "w")],
                   [[k, v] for k, v in cfg.items()], 12)
        self.note("开机自启写在当前用户的「启动」文件夹（" + ast["dir"] +
                  "），不需要管理员权限，可随时取消。"
                  "采集器是可见、可停止的后台程序，不做隐蔽、不联网、不上传。")
        self.note("数据只保存在本机 data/usage.db，永久保留、不自动删除；"
                  "每天 00:10 归档前一天的 HTML + CSV。窗口标题、完整 URL 均不落盘。")
        self.note("「桌面应用」= 本机安装的桌面程序，浏览器单独统计；"
                  "访问次数与时长使用两套独立格式，绝不混用。")

    # ---------- 动作 ----------
    def set_view(self, key):
        self.view = key
        self.render()

    def set_range(self, key):
        self.range = key
        self.render()

    def apply_custom(self):
        try:
            date.fromisoformat(self.d1.get())
            date.fromisoformat(self.d2.get())
        except Exception:
            messagebox.showwarning("Monitor", "日期格式应为 YYYY-MM-DD")
            return
        self.range = "custom"
        self.render()

    def _mark_buttons(self):
        for key, b in self.range_buttons.items():
            b.configure(style="Sel.TButton" if key == self.range else "TButton")
        for key, b in self.nav_buttons.items():
            b.configure(style="Sel.TButton" if key == self.view else "TButton")

    def refresh(self, force=False, silent=False):
        try:
            self.data = report.board_payload(refresh_domains=force)
        except Exception:
            if not silent:
                messagebox.showerror("Monitor", "读取数据失败：\n" + traceback.format_exc())
            return
        self.render()
        pid = runtime.collector_pid()
        ast = autostart.status()
        g = (self.data.get("generated") or "")[11:19] or "--:--:--"
        run = ("采集器运行中 pid=%d" % pid) if pid else "采集器未运行"
        self.status.config(
            text="数据更新于 %s · %s · 开机自启 %s · 每 15 秒自动刷新"
                 % (g, run, "已启用" if ast["collector"] else "未启用"),
            fg=GOOD if pid else BAD)

    def _tick(self):
        try:
            self.refresh(silent=True)
        except Exception:
            pass
        self.root.after(15000, self._tick)

    def on_autostart(self, on):
        s = autostart.enable() if on else autostart.disable()
        self.busy.set("开机自启已" + ("启用" if s["collector"] else "取消"))
        self.refresh()
        self.root.after(3000, lambda: self.busy.set(""))

    def on_panel_autostart(self, on):
        s = autostart.set_panel(on)
        self.busy.set("开机显示面板：" + ("是" if s["panel"] else "否"))
        self.refresh()
        self.root.after(3000, lambda: self.busy.set(""))

    def on_start(self):
        pid = runtime.start_collector()
        self.busy.set("采集器已启动" if pid else "采集器已在运行")
        self.root.after(1500, self.refresh)
        self.root.after(3000, lambda: self.busy.set(""))

    def on_stop(self):
        self.busy.set("正在停止采集（最多 10 秒）…")

        def work():
            try:
                runtime.stop_collector()
            except Exception:
                pass
            self.root.after(0, lambda: (self.busy.set("采集器已停止"), self.refresh()))
            self.root.after(3000, lambda: self.busy.set(""))

        threading.Thread(target=work, daemon=True).start()

    def build_weekly(self):
        try:
            p = report.build_weekly()
            self.busy.set("周报已生成：" + Path(p).name)
            self.refresh()
        except Exception as e:
            messagebox.showerror("Monitor", "生成周报失败：%s" % e)
        self.root.after(4000, lambda: self.busy.set(""))

    @staticmethod
    def open_path(p):
        try:
            os.startfile(str(p))
        except Exception as e:
            messagebox.showerror("Monitor", "打开失败：%s" % e)


def main():
    # 面板打开时确保采集器在跑；开机自启已开时这一步不会重复启动
    try:
        threading.Thread(target=runtime.start_collector, daemon=True).start()
    except Exception:
        pass
    try:
        App()
    except Exception:
        try:
            (config.DATA_DIR / "panel_error.log").write_text(
                datetime.now().isoformat() + "\n" + traceback.format_exc(),
                encoding="utf-8")
        except Exception:
            pass
        raise


if __name__ == "__main__":
    main()
