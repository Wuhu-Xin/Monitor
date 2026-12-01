"""常驻采集器。纯本地运行，AI 不参与；不联网、不推送、不删除数据。"""

import os
import time
import traceback
from datetime import datetime, timedelta

import classify
import db
import desktop_apps
import report
import runtime
from config import (ACTIVE_IDLE_SECONDS, AUDIO_GRACE, BOARD_DATA_REFRESH,
                    BROWSER_LABELS, BROWSER_PROCS, DAILY_ARCHIVE_HOUR,
                    DAILY_ARCHIVE_MINUTE, DOMAIN_REFRESH, LOG_FILE, PID_FILE,
                    PRIVATE_CMD_KEYS, PRIVATE_TITLE_KEYS, SAMPLE_INTERVAL,
                    STOP_FILE, WEEKLY_HOUR, WEEKLY_WEEKDAY)
from winapi import (get_foreground, idle_seconds, is_audio_playing,
                    is_session_locked)


def log(msg):
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (datetime.now().isoformat(timespec="seconds"), msg))
    except Exception:
        pass


def friendly(proc):
    """桌面应用显示名：本机快捷方式 / 用户映射 / 内置表，逐级退化。"""
    return desktop_apps.display(proc)


def is_private(info):
    text = (info["title"] + " " + info["cmdline"]).lower()
    return any(k.lower() in text for k in PRIVATE_TITLE_KEYS + PRIVATE_CMD_KEYS)


def classify_sample(info):
    """返回 (显示名, 类别, 是否浏览器, 是否隐私)。

    活跃判定：窗口在前台不等于人在用。超过 ACTIVE_IDLE_SECONDS 没有键鼠输入，
    且系统没有在播放声音时，记为「挂起」，不计入任何应用 / 浏览器时长。
    """
    if info is None:
        return ("离开", "离开", 0, 0)
    if is_session_locked(info):
        return ("空闲", "空闲", 0, 0)
    if idle_seconds() > ACTIVE_IDLE_SECONDS:
        if AUDIO_GRACE and is_audio_playing():
            pass  # 正在播放视频 / 音乐，视为仍在使用
        else:
            return ("挂起", "挂起", 0, 0)
    proc = info["proc"].lower()
    if proc in BROWSER_PROCS:
        if is_private(info):
            return ("浏览器·隐私", "浏览器·隐私", 1, 1)
        # 记录具体是哪一个浏览器（夸克 / 微软 Edge / QQ 浏览器…），仍统一归「浏览器」类
        return ("浏览器·" + BROWSER_LABELS.get(proc, "其他"), "浏览器", 1, 0)
    return (friendly(info["proc"]), "应用", 0, 0)


def _scheduled(now):
    y = (now.date() - timedelta(days=1)).isoformat()
    if now.hour == DAILY_ARCHIVE_HOUR and now.minute >= DAILY_ARCHIVE_MINUTE:
        if db.meta_get("last_archived") != y:
            try:
                report.archive_day(y)
                db.meta_set("last_archived", y)
                log("archived " + y)
            except Exception:
                log("archive failed\n" + traceback.format_exc())
    if now.weekday() == WEEKLY_WEEKDAY and now.hour >= WEEKLY_HOUR:
        key = now.date().isoformat()
        if db.meta_get("last_weekly") != key:
            try:
                report.build_weekly(now)
                db.meta_set("last_weekly", key)
                log("weekly built " + key)
            except Exception:
                log("weekly failed\n" + traceback.format_exc())


def run(once=0):
    db.init_db()
    # 开机自启与手动双击撞车时只保留一个采集器，避免并发写坏数据文件
    if not runtime.acquire_lock():
        log("another collector is already running; exit pid=%s" % os.getpid())
        return
    try:
        STOP_FILE.unlink()  # 清掉上一次遗留的停止标志
    except Exception:
        pass
    if not once:
        PID_FILE.write_text(str(os.getpid()), encoding="utf-8")
    log("collector started pid=%s once=%s" % (os.getpid(), once))
    try:
        try:
            report.ensure_archives()
        except Exception:
            log("catch-up archives failed\n" + traceback.format_exc())
        # 启动时先把看板骨架与数据文件备好：即使不双击「打开看板.bat」，
        # 直接打开 reports/看板.html 也能读到数据。
        try:
            report.build_board(refresh=False)
        except Exception:
            log("initial board failed\n" + traceback.format_exc())
        last_board = time.time()
        last_domain = 0.0
        cycles = 0
        while True:
            if STOP_FILE.exists():
                log("stop flag detected")
                break
            now = datetime.now()
            day = now.date().isoformat()
            try:
                info = get_foreground()
                app, cat, is_br, is_pr = classify_sample(info)
                db.add_sample(day, int(time.time()), app, cat,
                              SAMPLE_INTERVAL, is_br, is_pr)
            except Exception:
                log("sample failed\n" + traceback.format_exc())
            try:
                _scheduled(now)
            except Exception:
                log("schedule failed\n" + traceback.format_exc())
            # 看板联动：域名分类按较长的间隔刷新（要复制浏览器历史库），
            # 数据文件按较短的间隔重写，页面就能随时读到最新账本。
            tick = time.time()
            if tick - last_domain >= DOMAIN_REFRESH:
                last_domain = tick
                try:
                    classify.refresh_today_domains(day)
                except Exception:
                    log("domain refresh failed\n" + traceback.format_exc())
            if tick - last_board >= BOARD_DATA_REFRESH:
                last_board = tick
                try:
                    report.publish()
                except Exception:
                    log("publish failed\n" + traceback.format_exc())
            if once:
                cycles += 1
                if cycles >= once:
                    break
            time.sleep(SAMPLE_INTERVAL)
    except Exception:
        log("FATAL\n" + traceback.format_exc())
    finally:
        if not once:
            for f in (PID_FILE, STOP_FILE):
                try:
                    f.unlink()
                except Exception:
                    pass
        runtime.release_lock()
        log("collector stopped")
