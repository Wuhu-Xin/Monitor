"""桌面应用友好名：从本机快捷方式推断「进程名 -> 桌面上的应用名」。

纯本地读取 .lnk 二进制，不用 COM、不联网、不需要管理员权限。
用户可在 config/app_names.json 里覆盖任意映射（优先级最高）。
找不到映射时退化为内置表，再退化为去掉 .exe 的进程名。
"""

import glob
import json
import os
import re

from config import (APP_NAMES, APP_NAMES_FILE, APP_PREFIX_RULES,
                    BROWSER_BASES, BROWSER_LABELS)

_EXE_RE = re.compile(rb"([A-Za-z0-9_\-. ]{1,80}?\.exe)", re.I)
# 这些是系统壳程序，不是「桌面应用」本身，跳过以免误映射
_SHELL_EXES = {
    "rundll32.exe", "control.exe", "explorer.exe", "svchost.exe",
    "openwith.exe", "dllhost.exe", "cmd.exe", "powershell.exe",
    "wscript.exe", "cscript.exe", "msiexec.exe", "xlicons.exe",
    "joticon.exe", "uninstall.exe", "setup.exe",
}


def _shortcut_dirs():
    home = os.environ.get("USERPROFILE", "")
    pub = os.environ.get("PUBLIC", "")
    appdata = os.environ.get("APPDATA", "")
    pdata = os.environ.get("ProgramData", "")
    out = [
        os.path.join(home, "Desktop"),
        os.path.join(home, "OneDrive", "Desktop"),
        os.path.join(pub, "Desktop"),
        os.path.join(appdata, "Microsoft", "Windows", "Start Menu", "Programs"),
        os.path.join(pdata, "Microsoft", "Windows", "Start Menu", "Programs"),
    ]
    return [d for d in out if d and os.path.isdir(d)]


def scan_shortcuts():
    """返回 {exe名小写: 快捷方式显示名}。任何失败都静默跳过。"""
    out = {}
    for d in _shortcut_dirs():
        files = glob.glob(os.path.join(d, "*.lnk"))
        files += glob.glob(os.path.join(d, "*", "*.lnk"))
        for f in files:
            name = os.path.splitext(os.path.basename(f))[0]
            if not name or any(k in name for k in ("卸载", "Uninstall", "帮助", "Help")):
                continue
            try:
                with open(f, "rb") as fh:
                    raw = fh.read()
            except Exception:
                continue
            exe = ""
            for m in _EXE_RE.finditer(raw):
                cand = m.group(1).decode("latin1").strip().replace("\\", "/").split("/")[-1]
                if cand.lower() in _SHELL_EXES:
                    continue
                exe = cand
                break
            if not exe:
                # 部分 .lnk 用 UTF-16 存路径
                txt = raw.decode("utf-16-le", "ignore")
                for m in re.finditer(r"([A-Za-z0-9_\-. ]{1,80}?\.exe)", txt, re.I):
                    cand = m.group(1).strip().replace("\\", "/").split("/")[-1]
                    if cand.lower() not in _SHELL_EXES:
                        exe = cand
                        break
            if exe:
                out.setdefault(exe.lower(), name)
    return out


def user_overrides():
    if not APP_NAMES_FILE.exists():
        try:
            APP_NAMES_FILE.write_text(
                '{}\n', encoding="utf-8")
        except Exception:
            pass
        return {}
    try:
        d = json.loads(APP_NAMES_FILE.read_text(encoding="utf-8"))
        return {str(k).lower(): str(v) for k, v in d.items() if str(v).strip()}
    except Exception:
        return {}


_CACHE = None


def mapping():
    global _CACHE
    if _CACHE is None:
        m = scan_shortcuts()                          # 未知软件先靠本机快捷方式名
        m.update({k.lower(): v for k, v in BROWSER_LABELS.items()})
        m.update({k.lower(): v for k, v in APP_NAMES.items()})  # 内置中文表优先，避免冒出 quark / 360DesktopLite64
        m.update(user_overrides())                    # 用户手工覆盖最优先
        _CACHE = m
    return _CACHE


def _prefix_name(low):
    for prefix, name in APP_PREFIX_RULES:
        if low.startswith(prefix):
            return name
    return None


def display(proc):
    """把进程名 / 已存的应用名转成中文可读名称。"""
    if not proc:
        return "未知"
    s = str(proc)
    low = s.lower()
    m = mapping()
    if low in m:
        return m[low]
    if low.endswith(".exe") and low[:-4] in BROWSER_BASES:
        return BROWSER_LABELS.get(low, s[:-4])
    if low + ".exe" in m:                # 落库时已去掉 .exe
        return m[low + ".exe"]
    hit = _prefix_name(low)
    if hit:
        return hit
    if s in m.values():                  # 已经是中文显示名（历史数据）
        return s
    return s.rsplit(".", 1)[0] if low.endswith(".exe") else s


def is_browser_app(app):
    """历史样本里被误记为「应用」的浏览器（如 quark）也能被认出来。"""
    s = str(app or "").lower().strip()
    if not s:
        return False
    if s in BROWSER_BASES or (s.endswith(".exe") and s[:-4] in BROWSER_BASES):
        return True
    if s.startswith("浏览器"):
        return True
    if s in {v.lower() for v in BROWSER_LABELS.values()}:
        return True
    return False


def browser_display(app, cat):
    """把浏览器样本换算成「夸克 / 微软 Edge / 隐私窗口」等明细名。"""
    if cat == "浏览器·隐私" or str(app) == "浏览器·隐私":
        return "隐私窗口"
    s = str(app or "")
    if s.startswith("浏览器·"):
        return s[4:]
    low = s.lower()
    if low in BROWSER_BASES:
        return BROWSER_LABELS.get(low + ".exe", s)
    if low.endswith(".exe") and low[:-4] in BROWSER_BASES:
        return BROWSER_LABELS.get(low, s)
    if s in BROWSER_LABELS.values():
        return s
    return "浏览器（早期未细分）"


def is_browser_category(cat):
    return cat in ("浏览器", "浏览器·隐私")
