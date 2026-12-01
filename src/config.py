"""Monitor 全局配置。所有路径与可调参数集中在这里；数据只落本机。"""

import sys
from pathlib import Path

# 打包成单文件 EXE 后 __file__ 指向临时解压目录，数据必须落在 EXE 所在目录；
# 源码运行时则落在 src/ 的上一级（monitor 根目录）。
FROZEN = getattr(sys, "frozen", False)
ROOT = (Path(sys.executable).resolve().parent if FROZEN
        else Path(__file__).resolve().parent.parent)
SRC_DIR = ROOT / "src"
CONFIG_DIR = ROOT / "config"
DATA_DIR = ROOT / "data"
REPORTS_DIR = ROOT / "reports"
DAILY_DIR = REPORTS_DIR / "daily"
WEEKLY_DIR = REPORTS_DIR / "weekly"

BOARD_FILE = REPORTS_DIR / "看板.html"
BOARD_DATA_FILE = REPORTS_DIR / "board_data.js"   # 外置数据：采集器持续覆盖写，看板刷新即读最新
DB_FILE = DATA_DIR / "usage.db"
LOG_FILE = DATA_DIR / "collector.log"
PID_FILE = DATA_DIR / "collector.pid"
STOP_FILE = DATA_DIR / "stop.flag"
DOMAIN_MAP_FILE = CONFIG_DIR / "domains.json"
APP_NAMES_FILE = CONFIG_DIR / "app_names.json"     # 用户可编辑：进程名 -> 中文显示名
SITE_NAMES_FILE = CONFIG_DIR / "site_names.json"   # 用户可编辑：主域名 -> 中文站点名

for _d in (CONFIG_DIR, DATA_DIR, REPORTS_DIR, DAILY_DIR, WEEKLY_DIR):
    _d.mkdir(parents=True, exist_ok=True)

# 采集参数
SAMPLE_INTERVAL = 10           # 秒，采样间隔
ACTIVE_IDLE_SECONDS = 120      # 超过 2 分钟无键鼠输入视为「未使用」→ 记为「挂起」，不计入时长
AUDIO_GRACE = True             # 但系统正在播放声音时视为仍在使用（看视频/听音乐）

# 看板联动：采集器每 N 秒重写一次数据文件；看板页面每 15 秒自动重载一次。
# 域名分类要复制浏览器历史库，开销较大，单独按更长的间隔刷新。
BOARD_DATA_REFRESH = 15        # 秒
BOARD_PAGE_REFRESH = 15        # 秒（写进看板页面）
DOMAIN_REFRESH = 120           # 秒

# 归档与周报
DAILY_ARCHIVE_HOUR = 0
DAILY_ARCHIVE_MINUTE = 10      # 每天 00:10 归档前一天
WEEKLY_WEEKDAY = 6             # 周日（周一=0）
WEEKLY_HOUR = 10               # 周日 10:00 生成本地周报，不推送
DATA_RETENTION = "forever"     # 永久保留：不删除任何数据，只做每日归档

CATEGORIES = ["工作", "社交", "视频", "资讯", "购物", "其他"]

# 浏览器进程 -> 中文名。夸克、QQ 浏览器、360、搜狗、UC 等同样是浏览器，
# 不能因为不是 Edge / Chrome 就落到「桌面应用」里。
BROWSER_LABELS = {
    "quark.exe": "夸克", "quarkbrowser.exe": "夸克", "quarkpc.exe": "夸克",
    "msedge.exe": "微软 Edge", "chrome.exe": "谷歌 Chrome",
    "firefox.exe": "火狐浏览器", "brave.exe": "Brave 浏览器",
    "opera.exe": "Opera 浏览器", "vivaldi.exe": "Vivaldi 浏览器",
    "360chrome.exe": "360 浏览器", "360se.exe": "360 安全浏览器",
    "qqbrowser.exe": "QQ 浏览器", "sogouexplorer.exe": "搜狗浏览器",
    "ucbrowser.exe": "UC 浏览器", "2345chrome.exe": "2345 浏览器",
    "115browser.exe": "115 浏览器", "liebao.exe": "猎豹浏览器",
    "maxthon.exe": "傲游浏览器", "centbrowser.exe": "百分浏览器",
    "yandex.exe": "Yandex 浏览器", "iexplore.exe": "IE 浏览器",
    "safari.exe": "Safari 浏览器", "tor.exe": "Tor 浏览器",
}
BROWSER_PROCS = set(BROWSER_LABELS)
BROWSER_BASES = {k[:-4] for k in BROWSER_LABELS}   # 不含 .exe 的进程名

# 进程名 -> 中文显示名（内置表优先于快捷方式扫描，保证中文可读）
APP_NAMES = {
    "code.exe": "VS Code", "winword.exe": "Word", "excel.exe": "Excel",
    "powerpnt.exe": "PowerPoint", "notepad.exe": "记事本",
    "explorer.exe": "文件资源管理器", "wechat.exe": "微信",
    "weixin.exe": "微信", "qq.exe": "QQ", "python.exe": "Python",
    "pythonw.exe": "Python 后台", "cmd.exe": "命令行",
    "powershell.exe": "PowerShell", "windowsterminal.exe": "终端",
    "acrobat.exe": "Acrobat", "ms-teams.exe": "Teams",
    "feishu.exe": "飞书", "dingtalk.exe": "钉钉",
    "wps.exe": "WPS", "et.exe": "WPS 表格", "wpp.exe": "WPS 演示",
    "360desktoplite64.exe": "360 桌面助手",
    "photolaunch.exe": "图片工具",
    "bdcam.exe": "Bandicam 录屏",
    "potplayermini64.exe": "PotPlayer 播放器",
    "dnplayer.exe": "雷电模拟器",
    "dwm.exe": "桌面窗口管理器",
    "searchapp.exe": "Windows 搜索",
    "shellexperiencehost.exe": "开始菜单",
    "taskmgr.exe": "任务管理器",
    "marktext.exe": "MarkText 编辑器",
    "pixpin.exe": "PixPin 截图",
}

# 带版本号 / 变体进程名的前缀规则（按顺序匹配）
APP_PREFIX_RULES = [
    ("quark", "夸克"), ("feishu", "飞书"), ("deepseek", "DeepSeek 客户端"),
    ("paseo", "Paseo"), ("360desktoplite", "360 桌面助手"),
    ("photolaunch", "图片工具"), ("bdcam", "Bandicam 录屏"),
    ("dnplayer", "雷电模拟器"), ("potplayer", "PotPlayer 播放器"),
    ("pixpin", "PixPin 截图"), ("workbuddy", "WorkBuddy"),
    ("steam++", "Watt Toolkit"), ("marktext", "MarkText 编辑器"),
]

# 主域名 -> 中文站点名（可被 config/site_names.json 覆盖）
DEFAULT_SITE_NAMES = {
    "bilibili.com": "哔哩哔哩", "youtube.com": "YouTube", "douyin.com": "抖音",
    "iqiyi.com": "爱奇艺", "youku.com": "优酷", "v.qq.com": "腾讯视频",
    "acfun.cn": "AcFun", "mgtv.com": "芒果 TV", "ixigua.com": "西瓜视频",
    "baidu.com": "百度", "bing.com": "必应搜索", "google.com": "谷歌搜索",
    "news.qq.com": "腾讯新闻", "sina.com.cn": "新浪", "thepaper.cn": "澎湃新闻",
    "36kr.com": "36氪", "huxiu.com": "虎嗅", "sohu.com": "搜狐",
    "163.com": "网易", "ifeng.com": "凤凰网", "jiemian.com": "界面新闻",
    "qq.com": "腾讯网", "weixin.qq.com": "微信网页版", "weibo.com": "微博",
    "zhihu.com": "知乎", "xiaohongshu.com": "小红书", "douban.com": "豆瓣",
    "tieba.baidu.com": "百度贴吧", "linkedin.com": "LinkedIn",
    "reddit.com": "Reddit", "facebook.com": "Facebook", "x.com": "X",
    "twitter.com": "Twitter",
    "github.com": "GitHub", "gitlab.com": "GitLab", "gitee.com": "Gitee",
    "docs.qq.com": "腾讯文档", "doc.weixin.qq.com": "企业微信文档",
    "exmail.qq.com": "腾讯企业邮箱", "mail.qq.com": "QQ 邮箱",
    "cnki.net": "中国知网", "arxiv.org": "arXiv",
    "scholar.google.com": "谷歌学术", "stackoverflow.com": "Stack Overflow",
    "notion.so": "Notion", "feishu.cn": "飞书", "tencent.com": "腾讯官网",
    "office.com": "Microsoft 365", "microsoft.com": "微软官网",
    "juejin.cn": "掘金", "cnblogs.com": "博客园", "csdn.net": "CSDN",
    "work.weixin.qq.com": "企业微信", "workbuddy.cn": "WorkBuddy 官网",
    "deepseek.com": "DeepSeek", "paseo.sh": "Paseo", "flowus.cn": "FlowUs",
    "trae.cn": "Trae", "arena.ai": "Arena", "whu.edu.cn": "武汉大学",
    "huasheng.cn": "花生壳",
    "taobao.com": "淘宝", "jd.com": "京东", "pinduoduo.com": "拼多多",
    "tmall.com": "天猫", "amazon.cn": "亚马逊中国", "suning.com": "苏宁",
    "xiaomi.com": "小米商城", "dangdang.com": "当当", "netflix.com": "Netflix",
    "tiktok.com": "TikTok",
}

PRIVATE_TITLE_KEYS = ["无痕", "隐身", "incognito", "inprivate", "private browsing", "隐私浏览"]
PRIVATE_CMD_KEYS = ["--incognito", "--inprivate", "-private-window"]

DEFAULT_DOMAINS = {
    "工作": ["github.com", "gitlab.com", "gitee.com", "docs.qq.com", "doc.weixin.qq.com",
             "exmail.qq.com", "mail.qq.com", "cnki.net", "arxiv.org", "scholar.google.com",
             "stackoverflow.com", "notion.so", "feishu.cn", "tencent.com", "office.com",
             "microsoft.com", "juejin.cn", "cnblogs.com", "csdn.net", "work.weixin.qq.com"],
    "社交": ["weixin.qq.com", "weibo.com", "zhihu.com", "xiaohongshu.com", "douban.com",
             "qq.com", "facebook.com", "x.com", "twitter.com", "reddit.com",
             "tieba.baidu.com", "linkedin.com"],
    "视频": ["bilibili.com", "youtube.com", "douyin.com", "iqiyi.com", "youku.com",
             "v.qq.com", "netflix.com", "tiktok.com", "acfun.cn", "mgtv.com", "ixigua.com"],
    "资讯": ["baidu.com", "news.qq.com", "sina.com.cn", "thepaper.cn", "36kr.com",
             "huxiu.com", "google.com", "bing.com", "sohu.com", "163.com", "ifeng.com"],
    "购物": ["taobao.com", "jd.com", "pinduoduo.com", "tmall.com", "amazon.cn",
             "suning.com", "xiaomi.com", "dangdang.com"],
    "其他": [],
}
