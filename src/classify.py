"""域名粗分类：读取浏览器本地历史快照，只保留主域名与访问次数。

完整 URL、页面标题、搜索词一律不落盘。无痕窗口本就不写历史库，
因此它的时长由采集器单独记为「浏览器·隐私」。
"""

import glob
import json
import os
import shutil
import sqlite3
import tempfile
from contextlib import closing
from datetime import datetime
from urllib.parse import urlparse

from config import (CATEGORIES, DEFAULT_DOMAINS, DEFAULT_SITE_NAMES,
                    DOMAIN_MAP_FILE, SITE_NAMES_FILE)

CHROME_EPOCH_OFFSET = 11644473600


def load_map():
    if DOMAIN_MAP_FILE.exists():
        try:
            return json.loads(DOMAIN_MAP_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    DOMAIN_MAP_FILE.write_text(
        json.dumps(DEFAULT_DOMAINS, ensure_ascii=False, indent=2), encoding="utf-8")
    return DEFAULT_DOMAINS


def main_domain(host):
    if not host:
        return ""
    h = host.lower().strip(".")
    if h.startswith("www."):
        h = h[4:]
    parts = h.split(".")
    if len(parts) >= 3 and parts[-2] in ("co", "com", "net", "org", "gov", "edu"):
        return ".".join(parts[-3:])
    if len(parts) >= 2:
        return ".".join(parts[-2:])
    return h


def categorize(domain, mapping=None):
    m = mapping or load_map()
    for cat in CATEGORIES:
        if domain in m.get(cat, []):
            return cat
    for cat in CATEGORIES:
        for rule in m.get(cat, []):
            if domain.endswith("." + rule):
                return cat
    return "其他"


def _history_files():
    base = os.environ.get("LOCALAPPDATA", "")
    pats = [
        os.path.join(base, "Microsoft", "Edge", "User Data", "*", "History"),
        os.path.join(base, "Google", "Chrome", "User Data", "*", "History"),
    ]
    out = []
    for p in pats:
        out.extend(glob.glob(p))
    return out


def _unix_to_chrome(ts):
    return int((ts + CHROME_EPOCH_OFFSET) * 1_000_000)


def collect_domains_for_day(day):
    """聚合某天访问过的主域名。浏览器运行时文件被锁，复制快照后再读。"""
    tz = datetime.now().astimezone().tzinfo
    d0 = datetime.fromisoformat(day).replace(tzinfo=tz)
    start, end = _unix_to_chrome(d0.timestamp()), _unix_to_chrome(d0.timestamp() + 86400)
    agg = {}
    for path in _history_files():
        tmp = os.path.join(tempfile.gettempdir(),
                           "monitor_hist_%d_%d.db" % (os.getpid(), abs(hash(path))))
        try:
            shutil.copy2(path, tmp)
        except Exception:
            continue
        try:
            with closing(sqlite3.connect(tmp, timeout=5)) as c:
                q = ("SELECT u.url, v.visit_duration FROM visits v "
                     "JOIN urls u ON v.url=u.id "
                     "WHERE v.visit_time >= ? AND v.visit_time < ?")
                for url, dur in c.execute(q, (start, end)):
                    dom = main_domain(urlparse(url).hostname or "")
                    if not dom or "." not in dom:
                        continue
                    e = agg.setdefault(dom, {"visits": 0, "duration_sec": 0})
                    e["visits"] += 1
                    e["duration_sec"] += int((dur or 0) / 1_000_000)
        except Exception:
            continue
        finally:
            try:
                os.remove(tmp)
            except Exception:
                pass
    m = load_map()
    rows = [{"domain": d, "category": categorize(d, m),
             "visits": v["visits"], "duration_sec": v["duration_sec"]}
            for d, v in agg.items()]
    rows.sort(key=lambda r: -r["visits"])
    return rows


def refresh_today_domains(today):
    rows = collect_domains_for_day(today)
    import db
    db.replace_domains(today, rows)
    return rows


# ---------------------------------------------------------------- 中文站点名
_SITE_CACHE = None


def load_site_names():
    """内置默认 + 用户可编辑的 config/site_names.json（用户值优先）。"""
    m = dict(DEFAULT_SITE_NAMES)
    if SITE_NAMES_FILE.exists():
        try:
            user = json.loads(SITE_NAMES_FILE.read_text(encoding="utf-8"))
            m.update({str(k).lower(): str(v) for k, v in user.items() if str(v).strip()})
        except Exception:
            pass
    else:
        try:
            SITE_NAMES_FILE.write_text(
                json.dumps(DEFAULT_SITE_NAMES, ensure_ascii=False, indent=2),
                encoding="utf-8")
        except Exception:
            pass
    return m


def site_name(domain):
    """主域名 -> 中文站点名；未收录时原样返回，用户可在 site_names.json 补。"""
    global _SITE_CACHE
    if _SITE_CACHE is None:
        _SITE_CACHE = load_site_names()
    d = (domain or "").lower().strip(".")
    return _SITE_CACHE.get(d) or _SITE_CACHE.get(main_domain(d)) or domain
