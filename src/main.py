"""Monitor 命令入口。全部本地运行，AI 不参与运行时。"""

import sys
from datetime import date

import autostart
import collector
import db
import report
import runtime
from config import (BOARD_DATA_FILE, BOARD_FILE, DAILY_DIR, DATA_DIR, DB_FILE,
                    LOG_FILE, PID_FILE, ROOT, STOP_FILE, WEEKLY_DIR)


def running_pid():
    return runtime.collector_pid()


def cmd_collect(args):
    once = 0
    if "--once" in args:
        i = args.index("--once")
        once = int(args[i + 1]) if i + 1 < len(args) else 3
    pid = running_pid()
    if pid and not once:
        print("Monitor collector already running (pid=%d)." % pid)
        return
    collector.run(once=once)


def ensure_collector():
    """面板 / 看板打开时若采集器没在跑，后台自动拉起（无黑窗）。"""
    return runtime.start_collector()


def cmd_board():
    pid = ensure_collector()
    if pid:
        import time
        time.sleep(0.8)  # 等采集器写好 pid 文件，状态栏才显示「运行中」
        print("Collector was stopped; started in background (pid=%d)." % pid)
    report.open_board()
    print("Board:", BOARD_FILE)


def cmd_weekly():
    p = report.build_weekly()
    print("Weekly:", p)


def cmd_archive():
    report.ensure_archives()
    print("Archives:", len(list(DAILY_DIR.glob("*.html"))))


def cmd_status():
    c = db.counts()
    pid = running_pid()
    print("database :", DB_FILE)
    print("samples  :", c["samples"], " domain rows:", c["domains"])
    print("collector:", "running pid=%d" % pid if pid else "stopped")
    print("board    :", BOARD_FILE.exists(), BOARD_FILE)
    if BOARD_DATA_FILE.exists():
        import datetime
        t = datetime.datetime.fromtimestamp(BOARD_DATA_FILE.stat().st_mtime)
        print("board data:", BOARD_DATA_FILE.name, "updated", t.strftime("%H:%M:%S"))
    else:
        print("board data: MISSING (collector not started with new version)")
    print("daily    :", len(list(DAILY_DIR.glob("*.html"))), "files")
    print("weekly   :", len(list(WEEKLY_DIR.glob("*.html"))), "files")
    s = autostart.status()
    print("autostart:", "ON" if s["collector"] else "OFF",
          "(panel: %s)" % ("ON" if s["panel"] else "OFF"))
    print("log      :", LOG_FILE)


def cmd_stop():
    pid = running_pid()
    if not pid:
        print("Collector is not running.")
        return
    print("Stopped gracefully (pid=%d)" % pid if runtime.stop_collector()
          else "Stop signal sent (pid=%d)" % pid)


def cmd_panel():
    runtime.start_collector()
    import monitor_panel
    monitor_panel.main()


def cmd_autostart(args):
    action = args[0] if args else "status"
    if action == "on":
        s = autostart.enable(with_panel="--panel" in args)
        print("Autostart ENABLED:", s["dir"])
    elif action == "off":
        s = autostart.disable()
        print("Autostart DISABLED")
    elif action == "panel":
        s = autostart.set_panel(True)
        print("Autostart with panel:", s["panel"])
    elif action == "nopanel":
        s = autostart.set_panel(False)
        print("Autostart with panel:", s["panel"])
    else:
        s = autostart.status()
        action = "status"
    print("  collector:", "ON" if s["collector"] else "OFF",
          "| panel:", "ON" if s["panel"] else "OFF")
    if action == "status" and s["command"]:
        print("  command:", s["command"])


def cmd_selftest():
    """短时自测：采 3 个样、生成看板与周报，随后清掉测试样本，保证明天数据干净。"""
    today = date.today().isoformat()
    collector.run(once=3)
    report.build_board()
    report.build_weekly()
    print("generated board :", BOARD_FILE)
    print("generated weekly:", sorted(p.name for p in WEEKLY_DIR.glob("*.html")))
    db.delete_day(today)
    for p in WEEKLY_DIR.glob("*.html"):
        p.unlink()
    for p in DAILY_DIR.glob(today + "*"):
        p.unlink()
    report.build_board(refresh=False)
    print("test samples cleaned; board rebuilt with empty data")


def main():
    args = sys.argv[1:]
    cmd = args[0] if args else "status"
    handlers = {
        "collect": lambda: cmd_collect(args[1:]),
        "board": cmd_board,
        "panel": cmd_panel,
        "weekly": cmd_weekly,
        "archive": cmd_archive,
        "status": cmd_status,
        "stop": cmd_stop,
        "autostart": lambda: cmd_autostart(args[1:]),
        "selftest": cmd_selftest,
    }
    if cmd not in handlers:
        print("Usage: main.py [collect|panel|board|weekly|archive|status|stop|"
              "autostart on|off|panel|nopanel|status|selftest]")
        return
    handlers[cmd]()


if __name__ == "__main__":
    main()
