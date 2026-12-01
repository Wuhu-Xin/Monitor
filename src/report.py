"""本地 HTML 生成：看板（主入口）、每日归档、每周周报。

全部静态文件、零外网依赖。周报只在每周日 10:00 由采集器本地生成，不推送。
数据永久保留，不做任何删除。
"""

import csv
import html
import json
import os
from datetime import date, datetime, timedelta

import classify
import db
import desktop_apps
from config import (APP_NAMES_FILE, BOARD_DATA_FILE, BOARD_FILE,
                    BOARD_PAGE_REFRESH, DAILY_DIR, DATA_RETENTION,
                    DOMAIN_MAP_FILE, PID_FILE, SAMPLE_INTERVAL,
                    SITE_NAMES_FILE, WEEKLY_DIR)

INACTIVE = ("空闲", "离开", "挂起")


def fmt(sec):
    sec = int(sec or 0)
    if sec < 60:
        return "<1m"          # 不显示「0m」，避免和百分比并列时产生歧义
    h, m = divmod(sec // 60, 60)
    if h:
        return "%dh %02dm" % (h, m)
    return "%dm" % m


def esc(s):
    return html.escape(str(s), quote=True)


def _top(d, n=10):
    return sorted(d.items(), key=lambda x: -x[1])[:n]


def _rename_apps(by_app):
    """把落库的进程名统一换成桌面应用显示名；撞名则累加。"""
    out = {}
    for k, v in (by_app or {}).items():
        name = desktop_apps.display(k)
        out[name] = out.get(name, 0) + v
    return out


def _bar_rows(pairs, total, color="#2563eb", unit="time"):
    """unit='time' 传秒数，unit='count' 传访问次数；两者绝不混用。"""
    if not pairs:
        return '<p class="empty">暂无数据</p>'
    out = []
    mx = max(v for _, v in pairs) or 1
    for name, val in pairs:
        w = val / mx * 100
        pct = (val / total * 100) if total else 0
        label = ("%d 次" % val) if unit == "count" else fmt(val)
        out.append(
            '<div class="bar-row"><div class="bar-label">%s</div>'
            '<div class="bar-track"><div class="bar-fill" style="width:%.1f%%;background:%s"></div></div>'
            '<div class="bar-val">%s <span class="pct">%.0f%%</span></div></div>'
            % (esc(name), w, color, label, pct))
    return "".join(out)


def _site_rows(days):
    """把域名汇总成站点明细；中文名优先，未收录则显示主域名。"""
    m = {}
    for d in days:
        for r in d["domains"]:
            k = r["domain"]
            e = m.setdefault(k, {"domain": k, "name": classify.site_name(k),
                                 "category": r["category"], "visits": 0})
            e["visits"] += r["visits"]
    return sorted(m.values(), key=lambda x: -x["visits"])


def _site_table(rows, limit=15):
    if not rows:
        return '<p class="empty">暂无网站记录（可能只用了无痕窗口）</p>'
    total = sum(r["visits"] for r in rows) or 1
    body = "".join(
        "<tr><td><b>%s</b></td><td>%s</td><td>%s</td><td>%d 次</td><td>%.0f%%</td></tr>"
        % (esc(r["name"]), esc(r["category"]), esc(r["domain"]),
           r["visits"], r["visits"] / total * 100)
        for r in rows[:limit])
    return ("<table><tr><th>网站</th><th>类别</th><th>主域名</th>"
            "<th>访问次数</th><th>占比</th></tr>" + body + "</table>")


def _cat_table(rows):
    """类别汇总：直接列出该类别下有哪些网站，回答「什么是资讯 / 视频 / 工作」。"""
    if not rows:
        return '<p class="empty">暂无数据</p>'
    m = {}
    for r in rows:
        e = m.setdefault(r["category"], {"n": 0, "sites": []})
        e["n"] += r["visits"]
        if r["name"] not in e["sites"]:
            e["sites"].append(r["name"])
    total = sum(v["n"] for v in m.values()) or 1
    body = "".join(
        "<tr><td><b>%s</b></td><td>%d 次（%.0f%%）</td><td>%s</td></tr>"
        % (esc(cat), v["n"], v["n"] / total * 100,
           esc("、".join(v["sites"][:8]) + (" 等" if len(v["sites"]) > 8 else "")))
        for cat, v in sorted(m.items(), key=lambda x: -x[1]["n"]))
    return ("<table><tr><th>类别</th><th>访问次数</th><th>包含哪些网站</th></tr>"
            + body + "</table>")


def _trend_svg(days, color="#2563eb"):
    if not days:
        return '<p class="empty">暂无数据</p>'
    vals = [d["in_use"] for d in days]
    mx = max(vals) or 1
    w, h, pad = 720, 170, 24
    n = max(1, len(days))
    bw = (w - pad * 2) / n * 0.62
    gap = (w - pad * 2) / n
    bars = []
    for i, (d, v) in enumerate(zip(days, vals)):
        bh = (v / mx) * (h - 50)
        x = pad + i * gap + (gap - bw) / 2
        y = h - 26 - bh
        bars.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" rx="3" fill="%s" opacity="0.85"><title>%s %s</title></rect>'
                    % (x, y, bw, max(1, bh), color, d["day"], fmt(v)))
        if n <= 10 or i % max(1, n // 8) == 0:
            bars.append('<text x="%.1f" y="%d" font-size="10" fill="#6b7280" text-anchor="middle">%s</text>'
                        % (x + bw / 2, h - 8, d["day"][5:]))
    return '<svg viewBox="0 0 %d %d" width="100%%" height="%d">%s</svg>' % (w, h, h, "".join(bars))


# ---------------------------------------------------------------- 每日归档
def build_daily(day):
    s = db.daily_summary(day)
    DAILY_DIR.mkdir(parents=True, exist_ok=True)
    html_path = DAILY_DIR / ("%s.html" % day)
    csv_path = DAILY_DIR / ("%s.csv" % day)
    dom_csv = DAILY_DIR / ("%s-domains.csv" % day)

    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["日期", "时间戳", "应用/类别", "类别", "时长(秒)", "隐私窗口"])
        with db.connect() as c:
            for r in c.execute("SELECT ts,app,category,duration,is_private FROM samples WHERE day=? ORDER BY ts", (day,)):
                w.writerow([day, r["ts"], r["app"], r["category"], r["duration"], r["is_private"]])

    with open(dom_csv, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["日期", "网站", "主域名", "分类", "访问次数", "页面停留(秒,仅参考)"])
        for r in s["domains"]:
            w.writerow([day, classify.site_name(r["domain"]), r["domain"],
                        r["category"], r["visits"], r["duration_sec"]])

    site_rows = _site_rows([s])
    body = """
    <div class="cards">
      <div class="card"><div class="k">在用时长</div><div class="v">%(use)s</div></div>
      <div class="card"><div class="k">桌面应用</div><div class="v">%(desk)s</div></div>
      <div class="card"><div class="k">浏览器（含隐私）</div><div class="v">%(br)s</div></div>
      <div class="card"><div class="k">挂起（未使用）</div><div class="v">%(hang)s</div></div>
      <div class="card"><div class="k">其中：隐私窗口</div><div class="v">%(pri)s</div></div>
    </div>
    <h2>桌面应用时长 <small>仅本机安装程序，不含浏览器</small></h2>%(apps)s
    <h2>浏览器明细 <small>夸克 / 微软 Edge / 隐私窗口…</small></h2>%(browsers)s
    <h2>访问过的网站 <small>按访问次数；次数不等于停留时长</small></h2>%(sites)s
    <h2>类别汇总 <small>看清每类到底包含哪些网站</small></h2>%(cats)s
    <p class="note">每日归档 · 数据永久保留 · 同名 CSV 可用 Excel 打开。窗口标题、完整 URL 均未落盘。访问次数来自浏览器历史记录，不代表真实停留时长。</p>
    """ % {
        "use": fmt(s["in_use"]), "hang": fmt(s["by_cat"].get("挂起", 0)),
        "idle": fmt(s["idle"] + s["leave"]), "pri": fmt(s["private"]),
        "br": fmt(s.get("browser", 0)), "desk": fmt(s.get("desktop", s["in_use"])),
        "apps": _bar_rows(_top(_rename_apps(s["by_app"]), 15), s["in_use"]),
        "browsers": _bar_rows(_top(s.get("by_browser", {}), 8), s.get("browser", 0), "#8b5cf6"),
        "sites": _site_table(site_rows, 30),
        "cats": _cat_table(site_rows),
    }
    html_path.write_text(_page("每日归档 %s" % day, body, "Monitor · 每日归档"), encoding="utf-8")
    return html_path


def archive_day(day):
    rows = classify.collect_domains_for_day(day)
    db.replace_domains(day, rows)
    return build_daily(day)


def ensure_archives():
    today = date.today().isoformat()
    for d in db.all_days():
        if d >= today:
            continue
        if not (DAILY_DIR / ("%s.html" % d)).exists():
            try:
                archive_day(d)
            except Exception:
                pass


# ---------------------------------------------------------------- 周报
def build_weekly(now=None):
    now = now or datetime.now()
    end = now
    start = end - timedelta(days=7)
    d0, d1 = start.date().isoformat(), end.date().isoformat()
    days = db.summaries_for_days(db.days_between(d0, d1))
    total = sum(d["in_use"] for d in days)
    apps, browsers = {}, {}
    for d in days:
        for k, v in d["by_app"].items():
            apps[k] = apps.get(k, 0) + v
        for k, v in (d.get("by_browser") or {}).items():
            browsers[k] = browsers.get(k, 0) + v
    site_rows = _site_rows(days)
    private = sum(d["private"] for d in days)
    hang = sum(d["by_cat"].get("挂起", 0) for d in days)
    browser = sum(d.get("browser", 0) for d in days)

    prev_days = db.summaries_for_days(
        db.days_between((start - timedelta(days=14)).date().isoformat(),
                        (start - timedelta(days=1)).date().isoformat()))
    prev_avg = (sum(d["in_use"] for d in prev_days) / 7) if prev_days else 0
    anomaly = "暂无足够历史数据做对比"
    if prev_avg > 0:
        delta = (total / 7 - prev_avg) / prev_avg * 100
        anomaly = "日均在用时长较前两周均值 %s%.0f%%" % ("+" if delta >= 0 else "", delta)

    iso = now.isocalendar()
    name = "%04d-W%02d" % (iso[0], iso[1])
    WEEKLY_DIR.mkdir(parents=True, exist_ok=True)
    path = WEEKLY_DIR / ("%s.html" % name)
    body = """
    <p class="sub">覆盖区间：%(d0)s 00:00 → %(d1)s %(hh)s:%(mm)s（滚动 7 天） · 生成于 %(gen)s</p>
    <div class="cards">
      <div class="card"><div class="k">在用总时长</div><div class="v">%(total)s</div></div>
      <div class="card"><div class="k">日均</div><div class="v">%(avg)s</div></div>
      <div class="card"><div class="k">桌面应用</div><div class="v">%(desk)s</div></div>
      <div class="card"><div class="k">浏览器（含隐私）</div><div class="v">%(br)s</div></div>
      <div class="card"><div class="k">挂起（未使用）</div><div class="v">%(hang)s</div></div>
    </div>
    <h2>每日趋势</h2>%(trend)s
    <h2>桌面应用 Top 10 <small>仅本机安装程序，不含浏览器</small></h2>%(apps)s
    <h2>浏览器明细</h2>%(browsers)s
    <h2>访问过的网站 <small>按访问次数；次数不等于停留时长</small></h2>%(sites)s
    <h2>类别汇总 <small>每类包含哪些网站</small></h2>%(cats)s
    <h2>本周最反常的一件事</h2><div class="callout">%(anomaly)s</div>
    <p class="note">周报由本程序每周日 10:00 本地生成，不推送、不弹窗、不联网。数据永久保留。</p>
    """ % {
        "d0": d0, "d1": d1, "hh": "%02d" % now.hour, "mm": "%02d" % now.minute,
        "gen": now.isoformat(timespec="seconds"),
        "total": fmt(total), "avg": fmt(total / 7), "hang": fmt(hang), "pri": fmt(private),
        "br": fmt(browser), "desk": fmt(total - browser),
        "trend": _trend_svg(days),
        "apps": _bar_rows(_top(_rename_apps(apps), 10), total),
        "browsers": _bar_rows(_top(browsers, 8), browser, "#8b5cf6"),
        "sites": _site_table(site_rows, 20),
        "cats": _cat_table(site_rows),
        "anomaly": esc(anomaly),
    }
    path.write_text(_page("周报 %s" % name, body, "Monitor · 周报"), encoding="utf-8")
    return path


# ---------------------------------------------------------------- 看板
BOARD_TPL = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Monitor 看板</title>
<style>
:root{--bg:#f5f7fa;--panel:#fff;--line:#e4e8ee;--text:#1f2328;--muted:#6b7280;--accent:#2563eb;--cyan:#0ea5e9;--orange:#f59e0b}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:14px/1.6 system-ui,-apple-system,"Segoe UI","Microsoft YaHei",sans-serif}
.app{display:flex;min-height:100vh}aside{width:210px;background:#fff;border-right:1px solid var(--line);padding:22px 14px;flex-shrink:0}
.brand{font-size:17px;font-weight:700;margin:0 8px 4px}.brand span{color:var(--accent)}
.tag{font-size:11px;color:var(--muted);margin:0 8px 22px}
nav button{display:block;width:100%;text-align:left;border:0;background:transparent;padding:9px 12px;margin:2px 0;border-radius:8px;color:#374151;cursor:pointer;font-size:14px}
nav button:hover{background:#f1f5f9}nav button.on{background:#e8f0fe;color:var(--accent);font-weight:600}
main{flex:1;padding:22px 30px;max-width:1200px}header{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:20px}
header h1{font-size:19px;margin:0 12px 0 0}.seg{display:flex;border:1px solid var(--line);border-radius:8px;overflow:hidden;background:#fff}
.seg button{border:0;background:#fff;padding:6px 14px;cursor:pointer;color:#374151}.seg button.on{background:var(--accent);color:#fff}
input[type=date]{border:1px solid var(--line);border-radius:8px;padding:5px 8px;background:#fff;color:var(--text)}
.btn{border:1px solid var(--line);background:#fff;border-radius:8px;padding:6px 12px;cursor:pointer}
.rangelog{margin-left:auto;color:var(--muted);font-size:12px}
.statusbar{color:var(--muted);font-size:12px;margin:-10px 0 18px;padding:7px 12px;background:#fff;border:1px solid var(--line);border-radius:8px}
.statusbar b{color:#15803d;font-weight:600}.statusbar .bad{color:#b91c1c}
#refresh:hover{background:#e8f0fe;border-color:#c7d8fb}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:12px;margin-bottom:22px}
.card{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:14px 16px}
.card .k{color:var(--muted);font-size:12px}.card .v{font-size:22px;font-weight:700;margin-top:4px}
h2{font-size:15px;margin:26px 0 12px}h2 small{font-weight:400;color:var(--muted);font-size:12px}
.panel{background:#fff;border:1px solid var(--line);border-radius:12px;padding:16px 18px;margin-bottom:14px}
.bar-row{display:flex;align-items:center;gap:10px;margin:7px 0}.bar-label{width:150px;flex-shrink:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:13px}
.bar-track{flex:1;background:#f1f4f8;border-radius:6px;height:14px;overflow:hidden}.bar-fill{height:100%;border-radius:6px}
.bar-val{width:110px;text-align:right;font-size:12px;color:#374151}.pct{color:var(--muted)}
table{width:100%;border-collapse:collapse;font-size:13px}th,td{text-align:left;padding:7px 10px;border-bottom:1px solid var(--line)}th{color:var(--muted);font-weight:600}
.empty{color:var(--muted);padding:10px 0}.note{color:var(--muted);font-size:12px;margin-top:24px}
.callout{background:#fff8e8;border:1px solid #fde3a7;border-radius:10px;padding:14px 16px;color:#92400e}
.view{display:none}.view.on{display:block}a{color:var(--accent)}
.kv{display:grid;grid-template-columns:220px 1fr;gap:8px 16px;font-size:13px}.kv b{font-weight:600;color:#374151}
</style></head><body>
<div class="app"><aside>
<p class="brand">Monitor<span>.</span></p><p class="tag">本地 · 独立 · 不联网</p>
<nav>
<button data-view="overview" class="on">概览</button>
<button data-view="stats">统计</button>
<button data-view="detail">详细</button>
<button data-view="category">分类</button>
<button data-view="weekly">周报</button>
<button data-view="settings">设置</button>
</nav></aside><main>
<header><h1>使用看板</h1>
<div class="seg"><button data-range="today" class="on">今日</button><button data-range="week">本周</button></div>
<input type="date" id="d1"><input type="date" id="d2"><button class="btn" id="apply">自选区间</button>
<button class="btn" id="refresh">立即刷新</button>
<span class="rangelog" id="rangelog"></span></header>
<div class="statusbar" id="statusbar">正在读取本地数据…</div>
<section class="view on" id="v-overview"></section>
<section class="view" id="v-stats"></section>
<section class="view" id="v-detail"></section>
<section class="view" id="v-category"></section>
<section class="view" id="v-weekly"></section>
<section class="view" id="v-settings"></section>
</main></div>
<script src="board_data.js"></script>
<script>
// 数据来自外置 board_data.js：采集器持续覆盖写，页面刷新 / 自动重载都会读到最新数据。
let DATA = window.MONITOR_DATA || __FALLBACK__;
const S = {view:'overview', range:'today', d1:null, d2:null};
const fmt=s=>{s=Math.round(s||0);if(s<60)return '<1m';const m=Math.floor(s/60),h=Math.floor(m/60);return h? h+'h '+String(m%60).padStart(2,'0')+'m' : m+'m';};
const esc=s=>String(s==null?'':s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const daysOf=()=>{
  if(!DATA.days.length)return [];
  if(S.range==='today'){const t=DATA.days[DATA.days.length-1].day;return DATA.days.filter(d=>d.day===t);}
  if(S.range==='week'){return DATA.days.slice(-7);}
  return DATA.days.filter(d=>d.day>=S.d1&&d.day<=S.d2);
};
const agg=ds=>{
  const apps={},cats={},dom={},browsers={};let use=0,hang=0,idle=0,pri=0,br=0;
  ds.forEach(d=>{use+=d.in_use;hang+=(d.by_cat['挂起']||0);idle+=(d.idle+d.leave);pri+=d.private;br+=(d.browser||0);
    Object.entries(d.by_app||{}).forEach(([k,v])=>apps[k]=(apps[k]||0)+v);
    Object.entries(d.by_browser||{}).forEach(([k,v])=>browsers[k]=(browsers[k]||0)+v);
    Object.entries(d.by_cat||{}).forEach(([k,v])=>{const n=k==='应用'?'桌面应用':k;cats[n]=(cats[n]||0)+v;});
    (d.domains||[]).forEach(r=>dom[r.category]=(dom[r.category]||0)+r.visits);
  });
  return {apps,cats,dom,browsers,use,hang,idle,pri,br,desk:use-br};
};
// unit='time' 传秒数，unit='count' 传访问次数。两者绝不混用，避免「0m 占 4%」。
const bars=(obj,total,color,limit,unit)=>{
  const p=Object.entries(obj||{}).sort((a,b)=>b[1]-a[1]).slice(0,limit||10);
  if(!p.length)return '<p class="empty">暂无数据</p>';
  const mx=Math.max(...p.map(x=>x[1]))||1;
  return p.map(([k,v])=>'<div class="bar-row"><div class="bar-label">'+esc(k)+'</div><div class="bar-track"><div class="bar-fill" style="width:'+(v/mx*100)+'%;background:'+color+'"></div></div><div class="bar-val">'+(unit==='count'?v+' 次':fmt(v))+' <span class="pct">'+(total?Math.round(v/total*100):0)+'%</span></div></div>').join('');
};
const siteRows=ds=>{
  const m={};
  ds.forEach(d=>(d.domains||[]).forEach(r=>{
    const k=r.domain;
    if(!m[k])m[k]={domain:k,name:r.name||r.domain,cat:r.category,visits:0};
    m[k].visits+=r.visits;
  }));
  return Object.values(m).sort((a,b)=>b.visits-a.visits);
};
const siteTable=(rows,limit)=>{
  if(!rows.length)return '<p class="empty">暂无网站记录（可能只用了无痕窗口）</p>';
  const tot=rows.reduce((s,r)=>s+r.visits,0)||1;
  return '<table><tr><th>网站</th><th>类别</th><th>主域名</th><th>访问次数</th><th>占比</th></tr>'+
    rows.slice(0,limit||10).map(r=>'<tr><td><b>'+esc(r.name)+'</b></td><td>'+esc(r.cat)+'</td><td style="color:#6b7280">'+esc(r.domain)+'</td><td>'+r.visits+' 次</td><td>'+Math.round(r.visits/tot*100)+'%</td></tr>').join('')+'</table>';
};
const catTable=rows=>{
  if(!rows.length)return '<p class="empty">暂无数据</p>';
  const m={},tot=rows.reduce((s,r)=>s+r.visits,0)||1;
  rows.forEach(r=>{if(!m[r.cat])m[r.cat]={n:0,sites:[]};m[r.cat].n+=r.visits;if(!m[r.cat].sites.includes(r.name))m[r.cat].sites.push(r.name);});
  return '<table><tr><th>类别</th><th>访问次数</th><th>包含哪些网站</th></tr>'+
    Object.entries(m).sort((a,b)=>b[1].n-a[1].n).map(([c,v])=>'<tr><td><b>'+esc(c)+'</b></td><td>'+v.n+' 次 · '+Math.round(v.n/tot*100)+'%</td><td>'+esc(v.sites.slice(0,8).join('、')+(v.sites.length>8?' 等':''))+'</td></tr>').join('')+'</table>';
};
const trend=ds=>{
  if(!ds.length)return '<p class="empty">暂无数据</p>';
  const mx=Math.max(...ds.map(d=>d.in_use),1),w=720,h=170,pad=24,gap=(w-pad*2)/ds.length,bw=gap*0.62;
  let s='<svg viewBox="0 0 '+w+' '+h+'" width="100%" height="'+h+'">';
  ds.forEach((d,i)=>{const bh=d.in_use/mx*(h-50),x=pad+i*gap+(gap-bw)/2,y=h-26-bh;
    s+='<rect x="'+x+'" y="'+y+'" width="'+bw+'" height="'+Math.max(1,bh)+'" rx="3" fill="#2563eb" opacity="0.85"><title>'+d.day+' '+fmt(d.in_use)+'</title></rect>';
    if(ds.length<=10||i%Math.max(1,Math.floor(ds.length/8))===0)s+='<text x="'+(x+bw/2)+'" y="'+(h-8)+'" font-size="10" fill="#6b7280" text-anchor="middle">'+d.day.slice(5)+'</text>';
  });return s+'</svg>';
};
function render(){
  const ds=daysOf(),a=agg(ds),sr=siteRows(ds);
  document.getElementById('rangelog').textContent=ds.length?ds[0].day+' ~ '+ds[ds.length-1].day+'（'+ds.length+' 天有数据）':'暂无数据';
  document.querySelectorAll('nav button').forEach(b=>b.classList.toggle('on',b.dataset.view===S.view));
  document.querySelectorAll('.view').forEach(v=>v.classList.toggle('on',v.id==='v-'+S.view));
  const cards='<div class="cards"><div class="card"><div class="k">在用时长</div><div class="v">'+fmt(a.use)+'</div></div>'+
    '<div class="card"><div class="k">桌面应用</div><div class="v">'+fmt(a.desk)+'</div></div>'+
    '<div class="card"><div class="k">浏览器（含隐私）</div><div class="v">'+fmt(a.br)+'</div></div>'+
    '<div class="card"><div class="k">挂起（未使用）</div><div class="v">'+fmt(a.hang)+'</div></div>'+
    '<div class="card"><div class="k">其中：隐私窗口</div><div class="v">'+fmt(a.pri)+'</div></div></div>';
  if(S.view==='overview')document.getElementById('v-overview').innerHTML=cards+
    '<div class="panel"><h2 style="margin-top:0">桌面应用 Top 8 <small>仅本机安装程序，不含浏览器</small></h2>'+bars(a.apps,a.use,'#2563eb',8)+'</div>'+
    '<div class="panel"><h2 style="margin-top:0">浏览器明细 <small>夸克 / 微软 Edge / 隐私窗口…</small></h2>'+bars(a.browsers,a.br,'#8b5cf6',8)+'</div>'+
    '<div class="panel"><h2 style="margin-top:0">访问过的网站 Top 10 <small>按访问次数；次数不等于停留时长</small></h2>'+siteTable(sr,10)+'</div>'+
    '<div class="panel"><h2 style="margin-top:0">类别汇总 <small>「资讯 / 视频 / 工作」到底指哪些网站</small></h2>'+catTable(sr)+'</div>';
  if(S.view==='stats')document.getElementById('v-stats').innerHTML=cards+
    '<div class="panel"><h2 style="margin-top:0">每日在用趋势</h2>'+trend(ds)+'</div>'+
    '<div class="panel"><h2 style="margin-top:0">类别分布（在用时长）</h2>'+bars(Object.fromEntries(Object.entries(a.cats).filter(([k])=>!['挂起','空闲','离开'].includes(k))),a.use,'#8b5cf6',10)+'</div>'+
    '<div class="panel"><h2 style="margin-top:0">网站访问明细 Top 20 <small>按访问次数</small></h2>'+siteTable(sr,20)+'</div>'+
    '<div class="panel"><h2 style="margin-top:0">类别汇总</h2>'+catTable(sr)+'</div>';
  if(S.view==='detail'){
    const lo=ds.length?ds[0].day:'',hi=ds.length?ds[ds.length-1].day:'';
    const rows=DATA.samples.filter(s=>s.day>=lo&&s.day<=hi).slice(0,600);
    document.getElementById('v-detail').innerHTML='<div class="panel"><h2 style="margin-top:0">活动流水（最近 600 条）</h2>'+
      (rows.length?'<table><tr><th>时间</th><th>应用 / 类别</th><th>归类</th><th>时长</th></tr>'+rows.map(s=>'<tr><td>'+new Date(s.ts*1000).toLocaleString('zh-CN',{hour12:false})+'</td><td>'+esc(s.app)+'</td><td>'+esc(s.category)+'</td><td>'+fmt(s.duration)+'</td></tr>').join('')+'</table>':'<p class="empty">暂无明细</p>')+
      '<p class="note">更早的明细请查看 reports/daily/ 下每日归档 CSV。窗口标题、完整 URL 均未落盘。</p></div>';
  }
  if(S.view==='category'){
    document.getElementById('v-category').innerHTML=
      '<div class="panel"><h2 style="margin-top:0">类别汇总 <small>每类包含哪些网站，一眼看清口径</small></h2>'+catTable(sr)+'</div>'+
      '<div class="panel"><h2 style="margin-top:0">全部访问过的网站 <small>按访问次数排序</small></h2>'+siteTable(sr,200)+'</div>'+
      '<p class="note">中文站点名可在 config/site_names.json 补；分类规则在 config/domains.json；未命中一律归「其他」。访问次数来自浏览器历史记录，不代表停留时长；无痕窗口不产生网站记录。</p>';
  }
  if(S.view==='weekly')document.getElementById('v-weekly').innerHTML='<div class="panel"><h2 style="margin-top:0">历史周报</h2>'+
    (DATA.weekly.length?'<table><tr><th>文件</th><th>生成时间</th></tr>'+DATA.weekly.map(w=>'<tr><td><a href="'+esc(w.href)+'" target="_blank">'+esc(w.name)+'</a></td><td>'+esc(w.time)+'</td></tr>').join('')+'</table>':'<p class="empty">还没有周报。每周日 10:00 由本程序在本地自动生成第一份。</p>')+
    '<p class="note">周报不推送、不弹窗，只在这里多出一条可点开的记录。</p></div>';
  if(S.view==='settings'){
    const c=DATA.config;
    document.getElementById('v-settings').innerHTML='<div class="panel"><h2 style="margin-top:0">当前配置</h2><div class="kv">'+
      Object.entries(c).map(([k,v])=>'<b>'+esc(k)+'</b><span>'+esc(v)+'</span>').join('')+'</div></div>'+
      '<div class="panel"><h2 style="margin-top:0">口径说明</h2><p>「桌面应用」＝本机安装的桌面程序，应用名统一用中文可读名（'+esc(DATA.app_names_file||'config/app_names.json')+' 可改）。<b>夸克、QQ 浏览器、360、搜狗、UC 等与 Edge / Chrome 一样都算浏览器</b>，单独统计、不进桌面应用栏，并在「浏览器明细」里按具体浏览器拆开。</p><p>「访问过的网站」列的是具体站点（如哔哩哔哩、百度、GitHub），按<b>访问次数</b>排序；「类别汇总」会列出每个类别下究竟有哪些网站，所以「资讯 / 视频 / 工作 / 社交」不是空标签。次数来自浏览器历史记录，<b>不等于停留时长，也绝不当成秒数显示</b>。</p><p>超过 '+DATA.active_idle+' 秒无键鼠输入、且系统没有播放声音时记为「挂起」，不计入任何应用或浏览器时长。窗口标题与完整 URL 均不落盘。</p><p>数据只保存在本机 data/usage.db，永久保留、不自动删除；每天生成一份 reports/daily/ 归档（HTML + CSV）。看板数据来自 reports/board_data.js，采集器每 '+(DATA.page_refresh||15)+' 秒重写一次，页面自动重载，按 F5 也会重新读取。程序不联网、不推送、AI 不参与运行时。</p></div>';
  }
}
document.querySelectorAll('nav button').forEach(b=>b.onclick=()=>{S.view=b.dataset.view;render();});
document.querySelectorAll('.seg button').forEach(b=>b.onclick=()=>{S.range=b.dataset.range;render();});
document.getElementById('apply').onclick=()=>{const a=document.getElementById('d1').value,b=document.getElementById('d2').value;if(!a||!b)return;S.d1=a;S.d2=b;S.range='custom';render();};
function stamp(fail){
  const g=DATA.generated||'', t=g.slice(11,19)||'--:--:--';
  const run=DATA.collector_running?'<b>采集器运行中</b>':'<b class="bad">采集器未运行</b>';
  const lead=fail?'<b class="bad">未找到 board_data.js</b> · 当前显示生成时快照（预览或文件被移走）；正式使用请双击「打开看板.bat」 · '
                 :'数据更新于 '+esc(t)+' · '+run+' · 每 '+(DATA.page_refresh||15)+' 秒自动刷新，按 F5 也会重新读取最新数据';
  document.getElementById('statusbar').innerHTML=lead+
    (fail?'快照时间 '+esc(t):'<span style="color:#9ca3af">（数据文件：reports/board_data.js）</span>');
}
function loadData(){
  const s=document.createElement('script');
  s.src='board_data.js?v='+Date.now();   // 带时间戳，绕开浏览器缓存
  s.onload=function(){
    if(window.MONITOR_DATA){DATA=window.MONITOR_DATA;render();}
    stamp(false);
    if(s.parentNode)s.parentNode.removeChild(s);
  };
  s.onerror=function(){
    // 个别浏览器不接受 file:// 带查询串，回退到不带参数的地址
    const f=document.createElement('script');
    f.src='board_data.js';
    f.onload=function(){if(window.MONITOR_DATA){DATA=window.MONITOR_DATA;render();}stamp(false);};
    f.onerror=function(){stamp(true);};
    document.head.appendChild(f);
    if(s.parentNode)s.parentNode.removeChild(s);
  };
  document.head.appendChild(s);
}
document.getElementById('refresh').onclick=loadData;
setInterval(loadData,(DATA.page_refresh||15)*1000);
render();stamp(!window.MONITOR_DATA);loadData();
</script></body></html>"""


def _atomic_write(path, text):
    """先写临时文件再替换，避免看板读到写了一半的文件。

    临时文件带 pid 后缀：多实例同时发布时不会互相踩。
    Windows 上目标文件被浏览器 / 预览服务占用时 os.replace 会抛 WinError 32，
    这里重试并在最后降级为直接覆盖，保证数据不会永远停在旧快照。
    """
    import time
    tmp = path.with_name("%s.tmp.%d" % (path.name, os.getpid()))
    try:
        tmp.write_text(text, encoding="utf-8")
        for _ in range(8):
            try:
                os.replace(str(tmp), str(path))
                return
            except PermissionError:
                time.sleep(0.2)
        path.write_text(text, encoding="utf-8")
    finally:
        try:
            tmp.unlink()
        except Exception:
            pass


def _collector_running():
    try:
        import runtime
        return runtime.collector_pid() is not None
    except Exception:
        return False


def board_payload(refresh_domains=True):
    """从数据库现场组装看板数据；每次调用都是最新快照。"""
    today = date.today().isoformat()
    if refresh_domains:
        try:
            classify.refresh_today_domains(today)
        except Exception:
            pass
    summaries = db.summaries_for_days(db.all_days())
    for s in summaries:
        s["by_app"] = _rename_apps(s["by_app"])
        for r in s["domains"]:
            r["name"] = classify.site_name(r["domain"])
    samples = db.recent_samples(7, 1200)   # 详细页只展示前 600 条，够用且控制数据文件体积
    for r in samples:
        cat = r["category"]
        if (cat not in INACTIVE and cat not in ("浏览器", "浏览器·隐私")
                and desktop_apps.is_browser_app(r["app"])):
            # 早期把夸克记成「应用」的流水，展示时一并订正（原始行不改）
            r["category"] = "浏览器"
            r["app"] = "浏览器·" + desktop_apps.browser_display(r["app"], cat)
        else:
            r["app"] = desktop_apps.display(r["app"])
    weekly = []
    for p in sorted(WEEKLY_DIR.glob("*.html"), reverse=True):
        weekly.append({"name": p.name, "href": "weekly/" + p.name,
                       "time": datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d %H:%M")})
    import config
    return {
        "days": summaries,
        "samples": samples,
        "weekly": weekly,
        "active_idle": config.ACTIVE_IDLE_SECONDS,
        "page_refresh": BOARD_PAGE_REFRESH,
        "collector_running": _collector_running(),
        "app_names_file": str(APP_NAMES_FILE),
        "config": {
            "采样间隔": "%d 秒" % SAMPLE_INTERVAL,
            "看板联动": "采集器每 %d 秒重写 board_data.js，页面自动重载；F5 也读最新" % BOARD_PAGE_REFRESH,
            "活跃判定": "%d 秒无输入且无声音 → 挂起" % config.ACTIVE_IDLE_SECONDS,
            "应用口径": "桌面应用＝本机安装程序，中文名；夸克等一律算浏览器、单独统计",
            "网站口径": "按具体站点明细展示；类别汇总列出所含网站；访问次数≠停留时长",
            "周报生成": "每周日 10:00，本地生成、不推送",
            "每日归档": "每天 00:10 生成前一天 HTML + CSV",
            "数据保留": "永久保留，不删除任何数据",
            "域名分类表": str(DOMAIN_MAP_FILE),
            "应用名称表": str(APP_NAMES_FILE),
            "网站名称表": str(SITE_NAMES_FILE),
            "运行方式": "本地独立程序，AI 不参与运行时",
        },
        "generated": datetime.now().isoformat(timespec="seconds"),
    }


def _json_js(obj):
    return json.dumps(obj, ensure_ascii=False).replace("</", "<\\/")


def write_board_data(payload):
    _atomic_write(BOARD_DATA_FILE, "window.MONITOR_DATA = " + _json_js(payload) + ";\n")
    return BOARD_DATA_FILE


def publish():
    """采集器周期性调用：只重写数据文件，不动 HTML 骨架。"""
    return write_board_data(board_payload(refresh_domains=False))


def build_board(refresh=True):
    """生成 / 刷新 HTML 骨架 + 数据文件。

    数据主要外置在 board_data.js（实时）；HTML 里另内嵌一份生成时的快照作为兜底，
    保证把 HTML 单独复制到别处 / 在预览面板打开时也不会是一片空白。
    """
    payload = board_payload(refresh_domains=refresh)
    write_board_data(payload)
    # 兜底快照不放几千条活动流水，保持 HTML 轻量；正式使用始终读外置数据文件。
    fallback = dict(payload)
    fallback["samples"] = []
    html = BOARD_TPL.replace("__FALLBACK__", _json_js(fallback))
    _atomic_write(BOARD_FILE, html)
    return BOARD_FILE


def open_board():
    build_board()
    os.startfile(str(BOARD_FILE))


# ---------------------------------------------------------------- 页面骨架
def _page(title, body, brand):
    return """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>%s</title>
<style>
:root{--bg:#f5f7fa;--panel:#fff;--line:#e4e8ee;--text:#1f2328;--muted:#6b7280;--accent:#2563eb}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:14px/1.6 system-ui,-apple-system,"Segoe UI","Microsoft YaHei",sans-serif}
.wrap{max-width:960px;margin:0 auto;padding:32px 24px}.brand{color:var(--muted);font-size:12px;margin-bottom:4px}
h1{font-size:23px;margin:0 0 6px}h2{font-size:15px;margin:26px 0 12px}h2 small{font-weight:400;color:var(--muted);font-size:12px}
.sub{color:var(--muted);font-size:12px;margin:0 0 20px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:12px;margin-bottom:18px}
.card{background:#fff;border:1px solid var(--line);border-radius:12px;padding:14px 16px}
.card .k{color:var(--muted);font-size:12px}.card .v{font-size:22px;font-weight:700;margin-top:4px}
.panel,.bar-row,table{background:#fff}.bar-row{display:flex;align-items:center;gap:10px;margin:7px 0}
.bar-label{width:170px;flex-shrink:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:13px}
.bar-track{flex:1;background:#f1f4f8;border-radius:6px;height:14px;overflow:hidden}.bar-fill{height:100%%;border-radius:6px}
.bar-val{width:110px;text-align:right;font-size:12px;color:#374151}.pct{color:var(--muted)}
table{width:100%%;border-collapse:collapse;font-size:13px;border:1px solid var(--line);border-radius:10px;overflow:hidden}
th,td{text-align:left;padding:7px 10px;border-bottom:1px solid var(--line)}th{color:var(--muted);font-weight:600;background:#fafbfc}
.empty{color:var(--muted);padding:10px 0}.note{color:var(--muted);font-size:12px;margin-top:24px}
.callout{background:#fff8e8;border:1px solid #fde3a7;border-radius:10px;padding:14px 16px;color:#92400e}
svg{background:#fff;border:1px solid var(--line);border-radius:10px}
</style></head><body><div class="wrap"><div class="brand">%s</div><h1>%s</h1>%s</div></body></html>""" % (
        esc(title), esc(brand), esc(title), body)
