"""本地 SQLite 存储。数据库永久保留，不删除任何行（只做每日归档）。"""

import sqlite3
from contextlib import closing
from datetime import date, timedelta

import desktop_apps
from config import DB_FILE

SCHEMA = """
CREATE TABLE IF NOT EXISTS samples (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  day TEXT NOT NULL,
  ts INTEGER NOT NULL,
  app TEXT NOT NULL,
  category TEXT NOT NULL,
  duration INTEGER NOT NULL,
  is_browser INTEGER NOT NULL DEFAULT 0,
  is_private INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_samples_day ON samples(day);
CREATE TABLE IF NOT EXISTS domains (
  day TEXT NOT NULL,
  domain TEXT NOT NULL,
  category TEXT NOT NULL,
  visits INTEGER NOT NULL DEFAULT 0,
  duration_sec INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (day, domain)
);
CREATE TABLE IF NOT EXISTS meta (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
"""

INACTIVE = ("空闲", "离开", "挂起")


def connect():
    c = sqlite3.connect(str(DB_FILE), timeout=15)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA busy_timeout=15000")
    return c


def init_db():
    with closing(connect()) as c:
        c.executescript(SCHEMA)
        c.commit()


def add_sample(day, ts, app, category, duration, is_browser, is_private):
    with closing(connect()) as c:
        c.execute(
            "INSERT INTO samples(day,ts,app,category,duration,is_browser,is_private) "
            "VALUES(?,?,?,?,?,?,?)",
            (day, ts, app, category, duration, int(is_browser), int(is_private)))
        c.commit()


def replace_domains(day, rows):
    with closing(connect()) as c:
        c.execute("DELETE FROM domains WHERE day=?", (day,))
        c.executemany(
            "INSERT INTO domains(day,domain,category,visits,duration_sec) "
            "VALUES(?,?,?,?,?)",
            [(day, r["domain"], r["category"], r["visits"], r["duration_sec"])
             for r in rows])
        c.commit()


def meta_get(key, default=None):
    with closing(connect()) as c:
        row = c.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default


def meta_set(key, value):
    with closing(connect()) as c:
        c.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
                  (key, str(value)))
        c.commit()


def all_days():
    with closing(connect()) as c:
        return [r["day"] for r in c.execute(
            "SELECT DISTINCT day FROM samples ORDER BY day")]


def daily_summary(day):
    with closing(connect()) as c:
        rows = c.execute(
            "SELECT app,category,SUM(duration) AS sec FROM samples "
            "WHERE day=? GROUP BY app,category", (day,)).fetchall()
        dom = c.execute(
            "SELECT domain,category,visits,duration_sec FROM domains "
            "WHERE day=? ORDER BY visits DESC", (day,)).fetchall()

    by_app, by_cat, by_browser = {}, {}, {}
    browser = 0
    for r in rows:
        sec = int(r["sec"] or 0)
        cat = r["category"]
        # 显示层订正：早期把夸克等国产浏览器记成了「应用」，这里归回浏览器。
        # 原始样本不动，账本可回溯；口径改了也不会丢历史。
        mislabeled = (cat not in INACTIVE
                      and cat not in ("浏览器", "浏览器·隐私")
                      and desktop_apps.is_browser_app(r["app"]))
        is_browser_row = cat in ("浏览器", "浏览器·隐私") or mislabeled
        eff_cat = "浏览器" if mislabeled else cat
        by_cat[eff_cat] = by_cat.get(eff_cat, 0) + sec
        if cat not in INACTIVE and is_browser_row:
            browser += sec
            label = desktop_apps.browser_display(r["app"], cat)
            by_browser[label] = by_browser.get(label, 0) + sec
        elif cat not in INACTIVE:
            by_app[r["app"]] = by_app.get(r["app"], 0) + sec
    in_use = sum(v for k, v in by_cat.items() if k not in INACTIVE)
    return {
        "day": day,
        "in_use": in_use,
        "browser": browser,
        "desktop": in_use - browser,
        "idle": by_cat.get("空闲", 0),
        "leave": by_cat.get("离开", 0),
        "private": by_cat.get("浏览器·隐私", 0),
        "by_app": by_app,
        "by_browser": by_browser,
        "by_cat": by_cat,
        "domains": [dict(x) for x in dom],
    }


def summaries_for_days(days):
    return [daily_summary(d) for d in days]


def days_between(start_day, end_day):
    d0 = date.fromisoformat(start_day)
    d1 = date.fromisoformat(end_day)
    out, cur = [], d0
    while cur <= d1:
        out.append(cur.isoformat())
        cur += timedelta(days=1)
    return out


def recent_samples(days=7, limit=4000):
    with closing(connect()) as c:
        rows = c.execute(
            "SELECT day,ts,app,category,duration,is_private FROM samples "
            "WHERE day >= date('now','localtime',?) "
            "ORDER BY ts DESC LIMIT ?", (f"-{days} days", limit)).fetchall()
    return [dict(x) for x in rows]


def delete_day(day):
    """仅供自测清理，正常运行时绝不调用。"""
    with closing(connect()) as c:
        c.execute("DELETE FROM samples WHERE day=?", (day,))
        c.execute("DELETE FROM domains WHERE day=?", (day,))
        c.commit()


def counts():
    with closing(connect()) as c:
        s = c.execute("SELECT COUNT(*) AS n FROM samples").fetchone()["n"]
        d = c.execute("SELECT COUNT(*) AS n FROM domains").fetchone()["n"]
    return {"samples": s, "domains": d}
