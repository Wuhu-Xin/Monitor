# -*- coding: utf-8 -*-
"""Monitor.exe 统一入口（打包用）。

双击无参数   -> 打开桌面面板
--collect    -> 后台采集（开机自启用，无窗口）
--panel      -> 打开桌面面板
--status/--stop/--weekly -> 维护命令
"""

import os
import sys
import traceback
from datetime import datetime

# --windowed 打包后没有控制台，stdout/stderr 为 None，先兜住
try:
    if sys.stdout is None or sys.stderr is None:
        _null = open(os.devnull, "w", encoding="utf-8")
        if sys.stdout is None:
            sys.stdout = _null
        if sys.stderr is None:
            sys.stderr = _null
except Exception:
    pass

import config


def _log_fatal(e):
    try:
        (config.DATA_DIR / "app_error.log").write_text(
            datetime.now().isoformat() + "\n" + traceback.format_exc(),
            encoding="utf-8")
    except Exception:
        pass


def _diag():
    """打包后自检：把关键路径与模块来源写进 data/diag.log（无控制台也能看）。"""
    import db
    import monitor_panel
    import report
    lines = [
        "time      : " + datetime.now().isoformat(timespec="seconds"),
        "executable: " + sys.executable,
        "frozen    : " + str(config.FROZEN),
        "ROOT      : " + str(config.ROOT),
        "DB        : " + str(config.DB_FILE),
        "panel mod : " + str(monitor_panel.__file__),
        "samples   : " + str(db.counts()),
        "collector : " + str(__import__("runtime").collector_pid()),
    ]
    try:
        d = report.board_payload(refresh_domains=False)
        lines.append("days      : %d, samples in payload: %d" % (len(d["days"]), len(d["samples"])))
    except Exception:
        lines.append("payload   : FAILED\n" + traceback.format_exc())
    (config.DATA_DIR / "diag.log").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _check_panel():
    """无窗口自检：逐个渲染六个板块，把结果写进 data/panel_check.log。"""
    import tkinter as tk
    import monitor_panel as mp

    def once(self):
        self.withdraw()
        self.update_idletasks()

    tk.Tk.mainloop = once          # 不进入事件循环，跑完即退出
    app = mp.App()
    lines = ["panel module: " + str(mp.__file__)]
    for key, label in mp.App.VIEWS:
        try:
            app.set_view(key)
            app.root.update()
            lines.append("%-10s %-4s OK, %d widgets" %
                         (key, label, len(app.content.winfo_children())))
        except Exception:
            lines.append("%-10s FAILED\n%s" % (key, traceback.format_exc()))
    (config.DATA_DIR / "panel_check.log").write_text("\n".join(lines) + "\n",
                                                      encoding="utf-8")
    app.root.destroy()


def main():
    args = sys.argv[1:]
    cmd = args[0] if args else "panel"
    try:
        if cmd in ("--collect", "collect"):
            import collector
            collector.run()
        elif cmd in ("--status", "status"):
            import main as m
            m.cmd_status()
        elif cmd in ("--stop", "stop"):
            import main as m
            m.cmd_stop()
        elif cmd in ("--weekly", "weekly"):
            import report
            report.build_weekly()
        elif cmd in ("--autostart-on",):
            import autostart
            autostart.enable()
        elif cmd in ("--autostart-off",):
            import autostart
            autostart.disable()
        elif cmd == "--diag":
            _diag()
        elif cmd == "--check-panel":
            _check_panel()
        else:
            import monitor_panel
            monitor_panel.main()
    except Exception:
        _log_fatal(None)
        raise


if __name__ == "__main__":
    main()
