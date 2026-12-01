"""开机自启：用户级「启动」文件夹，无需管理员权限。

只做一件事——开机后在后台把采集器拉起来，不弹窗、不打开面板。
用户可在桌面面板「设置」里一键启用 / 取消，随时可见可控，不做隐蔽。
"""

import os
from pathlib import Path

import runtime

COLLECTOR_VBS = "MonitorCollector.vbs"
PANEL_VBS = "MonitorPanel.vbs"


def startup_dir():
    return (Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows"
            / "Start Menu" / "Programs" / "Startup")


def collector_path():
    return startup_dir() / COLLECTOR_VBS


def panel_path():
    return startup_dir() / PANEL_VBS


def _write(path, argv):
    cmd = runtime.vbs_command(argv)
    text = ("' Monitor local startup entry. Managed by Monitor panel > Settings.\r\n"
            "Set sh = CreateObject(\"WScript.Shell\")\r\n"
            "sh.Run \"%s\", 0, False\r\n" % cmd)
    # 纯 ASCII 内容 + CRLF，避免中文路径 / 编码破坏脚本
    path.write_bytes(text.encode("ascii"))


def _remove(path):
    if path.exists():
        path.unlink()


def enable(with_panel=False):
    """启用开机自启。with_panel=True 时开机额外显示桌面面板。"""
    d = startup_dir()
    d.mkdir(parents=True, exist_ok=True)
    _write(collector_path(), runtime.collect_argv())
    if with_panel:
        _write(panel_path(), runtime.panel_argv())
    else:
        _remove(panel_path())
    return status()


def disable():
    _remove(collector_path())
    _remove(panel_path())
    return status()


def set_panel(with_panel):
    if not collector_path().exists():
        return enable(with_panel=with_panel)
    if with_panel:
        _write(panel_path(), runtime.panel_argv())
    else:
        _remove(panel_path())
    return status()


def status():
    cp, pp = collector_path(), panel_path()
    try:
        cmd = cp.read_bytes().decode("ascii", "ignore").strip() if cp.exists() else ""
    except Exception:
        cmd = ""
    return {
        "collector": cp.exists(),
        "panel": pp.exists(),
        "dir": str(startup_dir()),
        "command": cmd,
    }
