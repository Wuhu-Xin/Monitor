"""运行时管理：解释器定位、采集器单实例、启停、启动命令。

全部本地，不联网。打包成 Monitor.exe 后自动改用 EXE 自身启动，
源码运行时用固定的 Anaconda 解释器（含 psutil / tkinter）。
"""

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import config

ANACONDA_DIR = Path(r"C:\Users\Admin\anaconda3")
LOCK_FILE = config.DATA_DIR / "collector.lock"
CREATE_NO_WINDOW = 0x08000000


def python_exe(windowless=True):
    name = "pythonw.exe" if windowless else "python.exe"
    for p in (ANACONDA_DIR / name, Path(sys.executable).parent / name):
        if p.exists():
            return str(p)
    found = shutil.which(name)
    return found or sys.executable


def app_exe():
    """monitor 根目录下的独立 EXE；存在即优先作为启动目标。"""
    e = config.ROOT / "Monitor.exe"
    return e if e.exists() else None


def collect_argv():
    exe = app_exe()
    if exe:
        return [str(exe), "--collect"]
    return [python_exe(True), str(config.SRC_DIR / "main.py"), "collect"]


def panel_argv():
    exe = app_exe()
    if exe:
        return [str(exe), "--panel"]
    return [python_exe(True), str(config.SRC_DIR / "monitor_panel.py")]


def _is_collector_cmd(pid):
    try:
        import psutil
        if not psutil.pid_exists(pid):
            return False
        cmd = " ".join(psutil.Process(pid).cmdline() or []).lower()
        return ("--collect" in cmd
                or ("main.py" in cmd and "collect" in cmd)
                or ("monitor.exe" in cmd and "collect" in cmd))
    except Exception:
        return False


def collector_pid():
    """返回真正在跑的采集器 pid；陈旧 pid 文件不算。"""
    if not config.PID_FILE.exists():
        return None
    try:
        pid = int(config.PID_FILE.read_text(encoding="utf-8").strip())
    except Exception:
        return None
    return pid if _is_collector_cmd(pid) else None


def acquire_lock():
    """单实例锁：开机自启与手动双击撞在一起时，只留一个采集器。"""
    for _ in range(3):
        try:
            fd = os.open(str(LOCK_FILE), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            return True
        except FileExistsError:
            try:
                old = int(LOCK_FILE.read_text(encoding="utf-8").strip())
                if _is_collector_cmd(old):
                    return False
            except Exception:
                pass
            try:
                LOCK_FILE.unlink()
            except Exception:
                return False
    return False


def release_lock():
    try:
        if LOCK_FILE.read_text(encoding="utf-8").strip() == str(os.getpid()):
            LOCK_FILE.unlink()
    except Exception:
        pass


def start_collector():
    """后台拉起采集器（无黑窗）；已在跑则返回 None。"""
    if collector_pid():
        return None
    try:
        config.PID_FILE.unlink()
    except Exception:
        pass
    p = subprocess.Popen(collect_argv(), cwd=str(config.ROOT),
                         creationflags=CREATE_NO_WINDOW)
    return p.pid


def stop_collector(wait=12):
    """发停止标志并等待优雅退出；超时才强制结束。"""
    pid = collector_pid()
    if not pid:
        for f in (config.PID_FILE, config.STOP_FILE):
            try:
                f.unlink()
            except Exception:
                pass
        return False
    config.STOP_FILE.write_text("stop", encoding="utf-8")
    for _ in range(int(wait * 2)):
        if not collector_pid():
            return True
        time.sleep(0.5)
    try:
        import psutil
        psutil.Process(pid).terminate()
    except Exception:
        pass
    for f in (config.PID_FILE, config.STOP_FILE):
        try:
            f.unlink()
        except Exception:
            pass
    return True


def vbs_command(argv):
    """把 argv 转成 WScript.Shell.Run 里可用的字符串（vbs 内双引号需翻倍）。"""
    return subprocess.list2cmdline(argv).replace('"', '""')
