import streamlit as st
import yfinance as yf
import pandas as pd
import numpy as np
import plotly.graph_objects as go
from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor, as_completed
from fredapi import Fred
import requests

# ==============================================================================
# 0. 【两池战略配置区】—— 记录“为什么选它”与“何时晋升/证伪”，同步传承给 AI
# ==============================================================================
ACTIVE_TIER1 = [
    {
        "name": "半导体材料设备",
        "ticker": "159558.SZ",
        "role": "TIER1",
        "reason": "人民币内循环+美国芯片管制(NDAA/MATCH卡存量维保)双托底；SMIC(97%)/华虹(103%)满产、长存三期100%国产设备、长鑫HBM3适配+存储涨价+40%；中微/华创/盛美/拓荆订单饱满。",
        "trigger_exit": "清仓证伪开关：2027晶圆厂CAPEX下修 / 年报合同负债下滑 / 上游核心零部件(MFC/射频电源/阀门)长期断供卡交付 / 有效跌破20MA且RS20转负。"
    }
]

TIER1_CANDIDATES = [
    {
        "name": "纯创新药",
        "ticker": "159992.SZ",
        "role": "CANDIDATE",
        "reason": "AI for Science最大商业变现载体(首批AI原生药进三期临床)+中国千亿美元BD出海+2027.1医保商保双目录落地；与半导体设备近零相关，独立周期极佳。",
        "trigger_exit": "晋升条件：L3放量+放量站稳50MA+RS20进前5；若与159883同达标则医药内部二选一。证伪：商保进院不及预期或核心三期失败。"
    },
    {
        "name": "医疗器械(脑机接口)",
        "ticker": "159883.SZ",
        "role": "CANDIDATE",
        "reason": "历经14季出清+2026Q3四大子板块扣非全转正+PE极低分位+迈瑞海外53%/联影海外+50%替代GPS+Q4-27H1招标兑现+AI大模型硬件赋能与脑机接口期权；与创新药同源二选一。",
        "trigger_exit": "晋升条件：L3放量+放量站稳50MA+RS20进前5；证伪：乙类设备省级集采降价恶化超预期或海外扩张失速。"
    },
    {
        "name": "纯稀土产业",
        "ticker": "516150.SS",
        "role": "CANDIDATE",
        "reason": "中国对称反制王牌(与159558成镜像)+无锂矿拖累；北方稀土前三季扣非+168%、氧化镨钕稳于74万/吨+2027.1.10中美稀土管控暂停到期窗。",
        "trigger_exit": "晋升条件：L3放量+放量站稳50MA+RS20进前5+氧化镨钕涨价确认；证伪：1.10管制无限期妥协放宽或下游磁材需求坍塌。"
    },
    {
        "name": "中概互联",
        "ticker": "513050.SS",
        "role": "CANDIDATE",
        "reason": "10年1%极寒估值+1.5万亿现金回购底+美团Q3实锤外卖停火扭亏改发点心债；当下社零/CPI仍弱且美元极度拥挤(HK=RED)，仅作深水候补。",
        "trigger_exit": "晋升条件(DeepSeek时刻)：2027.7前港股通人民币柜台落地 / 内需CPI拐头 / 放量站稳50MA且HK=GRN。"
    }
]

# ==============================================================================
# 1. 界面配置与视觉主题
# ==============================================================================
st.set_page_config(page_title="GSMI v3.2.3 | 上帝视角双核作战系统", layout="wide")

st.markdown("""
    <style>
    .main { background-color: #0e1117; }
    div[data-testid="stMetricValue"] { font-size: 24px; font-weight: bold; color: #00ffcc; }
    .quadrant-box { padding: 12px; border-radius: 6px; border: 1px solid #333; background-color: #1a1c24; text-align: center; min-height: 60px; }
    .card-box { padding: 12px 15px; border-radius: 6px; border: 1px solid #2d313e; background-color: #151820; margin-bottom: 10px; }
    .eco-box { padding: 11px 14px; border-radius: 6px; border: 1px solid #1f4e5f; background-color: #111923; margin-bottom: 10px; }
    .card-title { color: #9aa0a6; font-size: 13px; font-weight: 600; margin-bottom: 4px; }
    .card-val { color: #ffffff; font-size: 20px; font-weight: bold; }
    .card-sub { font-size: 12px; margin-top: 4px; color: #bbb; }
    </style>
    """, unsafe_allow_html=True)

def get_beijing_now():
    return datetime.now(timezone.utc) + timedelta(hours=8)

bj_now_global = get_beijing_now()

cutoff_str = ""
if bj_now_global.weekday() < 5:
    cur_m = bj_now_global.hour * 60 + bj_now_global.minute
    if 9 * 60 + 30 <= cur_m < 15 * 60:
        left_m = 15 * 60 - cur_m
        if left_m <= 35:
            cutoff_str = f"⏰ 尾盘决策窗口！距 15:00 场外申赎截止仅剩 **{left_m} 分钟**"
        else:
            cutoff_str = f"🕒 北京时间 {bj_now_global.strftime('%H:%M')} | 距 15:00 场外申赎截止还有 {left_m // 60}小时{left_m % 60}分"
    elif cur_m >= 15 * 60:
        cutoff_str = f"🔒 北京时间 {bj_now_global.strftime('%H:%M')} | 今日 15:00 场外申赎已截止"
    else:
        cutoff_str = f"🌅 北京时间 {bj_now_global.strftime('%H:%M')} | 盘前准备时段"
else:
    cutoff_str = f"📅 北京时间 {bj_now_global.strftime('%Y-%m-%d %H:%M')} | 周末复盘模式"

st.title("🏹 GSMI Dual-Core v3.2.3 | 上帝视角双核作战系统")
st.caption(cutoff_str)

status_placeholder = st.empty()

# ==============================================================================
# 2. 侧边栏参数配置与 14:30 强制刷新控制台
# ==============================================================================
st.sidebar.header("⚡ 14:30 尾盘实盘控制")
if st.sidebar.button("🔄 强制拉取最新实时行情 (清缓存)", use_container_width=True, type="primary"):
    st.cache_data.clear()
    for k in ['xray_df', 'xray_records', 'xray_cn_records', 'ai_brief_text', 'ai_brief_lang', 'handover_pkg']:
        if k in st.session_state:
            del st.session_state[k]
    st.rerun()

st.sidebar.caption(f"上次渲染：{bj_now_global.strftime('%Y-%m-%d %H:%M:%S')} (北京时间)")
st.sidebar.markdown("---")

st.sidebar.header("📐 上帝视角风险预算 (Rmax)")
r_max_l2 = st.sidebar.slider(
    "🟨 L2 单核风险预算 R1 (%)", 3.0, 8.0, 6.0, 0.5,
    help="L2存量市数学基准预算。按3×ATR_down≈11.5%~14%反推，R1=5.5%~6.0%对应约40%~52%基准仓位（个人偏移量另行自主掌控）。"
)
r_max_l3 = st.sidebar.slider(
    "🟩 L3 联合风险预算 R_total (%)", 6.0, 14.0, 10.0, 0.5,
    help="L3增量市允许双正交Tier 1共振，联合最大回撤预算按约7:3分配给老/新Tier 1。"
)
st.sidebar.markdown("---")

st.sidebar.header("🛠️ 本土与全球双核参数")
cn_turnover_manual = st.sidebar.number_input("🌊 A股两市成交额 (万亿¥, 0为全自动U型折算)", min_value=0.0, max_value=5.0, value=0.0, step=0.05)
cn_10y_bond = st.sidebar.number_input("🏛️ 中国 10Y 国债收益率 (%)", min_value=0.5, max_value=4.0, value=1.65, step=0.02)

st.sidebar.markdown("---")
st.sidebar.header("🗳️ BofA FMS 与 TGA 配置")
DEFAULT_FMS_CASH = 3.5
fms_cash = st.sidebar.slider("FMS 机构现金水平 (%, 26.12=3.5)", 2.5, 6.5, DEFAULT_FMS_CASH, 0.1)
tga_target = st.sidebar.number_input("本季末 TGA 余额目标 (十亿USD)", value=850, step=50)

if "fred_api_key" in st.secrets:
    fred_key = st.secrets["fred_api_key"]
else:
    fred_key = st.sidebar.text_input("FRED API Key", type="password")

if not fred_key:
    st.warning("⚠️ 请在 Streamlit Secrets 或左侧边栏配置 FRED API Key 以启动系统。")
    st.stop()

# ==============================================================================
# 3. 核心映射字典：23 大行业探头 (21 国内/港股通 + 2 美股参照) / 龙头 / 权重篮子
# ==============================================================================
US_BENCHMARK_TICKERS = {"SOXX", "QQQ"}

SECTOR_MAP = {
    "🔬 半导体设备 (国产扩产)": "159558.SZ",
    "🧬 纯创新药 (双目录+BD出海)": "159992.SZ",
    "🩺 医疗器械 (反转+脑机接口)": "159883.SZ",
    "🪙 纯稀土 (反制+供需缺口)": "516150.SS",
    "🌐 中概互联 (离岸港股科技)": "513050.SS",
    "🤖 机器人 (产业趋势观察)": "159530.SZ",
    "🔋 储能电池 (提价+AIDC配储)": "159566.SZ",
    "⚡ 电网设备 (十五五+出海)": "159326.SZ",
    "🧪 细分化工 (反内卷+材料)": "159870.SZ",
    "🏠 家电出海 (出口现金流)": "159996.SZ",
    "🎬 影视院线 (大片事件观察)": "516620.SS",
    "🎮 传媒文娱 (分众+游戏AI)": "512980.SS",
    "⚔️ 纯证券公司 (量能温度计)": "512880.SS",
    "🏦 银行低费率 (指数恒温器)": "516310.SS",
    "⚓ 红利低波 (实物垄断底座)": "512890.SS",
    "💊 全体医药白马 (中药+CXO)": "512010.SS",
    "🍶 消费白酒 (内需探头)": "512690.SS",
    "⛏️ 有色金属 (铜铝原子源头)": "512400.SS",
    "🔥 能源/煤炭 (高息基载)": "515220.SS",
    "🪙 黄金 ETF (主权信用脱钩)": "518880.SS",
    "📡 通信/光模块 (北美算力)": "515880.SS",
    "🇺🇸 费城半导体 (芯片风向标)": "SOXX",
    "🌎 纳斯达克 100 (全球科技)": "QQQ"
}

LEADER_TX_MAP = {
    "159558.SZ": ("sz002371", "北方华创"),
    "159516.SZ": ("sz002371", "北方华创"),
    "159992.SZ": ("sh600276", "恒瑞医药"),
    "159883.SZ": ("sz300760", "迈瑞医疗"),
    "516150.SS": ("sh600111", "北方稀土"),
    "513050.SS": ("hk00700",  "腾讯控股"),
    "159530.SZ": ("sz002472", "双环传动"),
    "159566.SZ": ("sz300274", "阳光电源"),
    "159796.SZ": ("sz300750", "宁德时代"),
    "159326.SZ": ("sz002028", "思源电气"),
    "515880.SS": ("sz300308", "中际旭创"),
    "516620.SS": ("sz002739", "儒意电影"),
    "159855.SZ": ("sz002739", "儒意电影"),
    "512980.SS": ("sz002027", "分众传媒"),
    "159996.SZ": ("sz000333", "美的集团"),
    "159870.SZ": ("sh600309", "万华化学"),
    "512880.SS": ("sh600030", "中信证券"),
    "516310.SS": ("sh601288", "农业银行"),
    "512890.SS": ("sh601009", "南京银行"),
    "512010.SS": ("sh603259", "药明康德"),
    "512690.SS": ("sh600519", "贵州茅台"),
    "512400.SS": ("sh601899", "紫金矿业"),
    "515220.SS": ("sh601088", "中国神华"),
    "518880.SS": ("sh600547", "山东黄金"),
    "510300.SS": ("sh600519", "贵州茅台"),
    "159915.SZ": ("sz300750", "宁德时代"),
    "588000.SS": ("sh688981", "中芯国际"),
}

BASKET_MAP = {
    "159558.SZ": [("sz002371", "华创", 0.35), ("sh688012", "中微", 0.28), ("sh688072", "拓荆", 0.19), ("sz300604", "长川", 0.18)],
    "159992.SZ": [("sh600276", "恒瑞", 0.32), ("sh603259", "药明", 0.28), ("sh688235", "百济", 0.22), ("sz002422", "科伦", 0.18)],
    "159883.SZ": [("sz300760", "迈瑞", 0.50), ("sh688271", "联影", 0.27), ("sz300677", "英科", 0.12), ("sh688617", "惠泰", 0.11)],
    "516150.SS": [("sh600111", "北方", 0.44), ("sz000831", "中稀", 0.21), ("sh600010", "包钢", 0.18), ("sh601600", "中铝", 0.17)],
    "513050.SS": [("hk00700",  "腾讯", 0.34), ("hk09988",  "阿里", 0.30), ("hk03690",  "美团", 0.20), ("hk09618",  "京东", 0.16)],
    "159530.SZ": [("sz002472", "双环", 0.29), ("sz002600", "领益", 0.28), ("sh688017", "绿的", 0.22), ("sz300024", "机器", 0.21)],
    "159566.SZ": [("sz300750", "宁德", 0.35), ("sz300274", "阳光", 0.30), ("sz300014", "亿纬", 0.20), ("sz002074", "国轩", 0.15)],
    "159326.SZ": [("sh600089", "特变", 0.30), ("sz002028", "思源", 0.28), ("sh600406", "南瑞", 0.27), ("sh688676", "金盘", 0.15)],
    "159996.SZ": [("sz000333", "美的", 0.35), ("sz000651", "格力", 0.25), ("sh600690", "海尔", 0.22), ("sz002050", "三花", 0.18)],
    "515880.SS": [("sz300308", "旭创", 0.35), ("sz300502", "新易盛", 0.30), ("sz300394", "天孚", 0.20), ("sh600498", "烽火", 0.15)],
    "512400.SS": [("sh601899", "紫金", 0.35), ("sh603993", "洛钼", 0.25), ("sh601600", "中铝", 0.20), ("sh600547", "山金", 0.20)],
    "159870.SZ": [("sh600309", "万华", 0.35), ("sz000792", "盐湖", 0.23), ("sh600160", "巨化", 0.22), ("sz002709", "天赐", 0.20)],
    "516620.SS": [("sz002739", "儒意", 0.30), ("sh600977", "中影", 0.25), ("sz300251", "光线", 0.25), ("sz300413", "芒果", 0.20)],
}

TX_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Referer": "https://gu.qq.com/"
}

def to_tx_symbol(ticker):
    t = ticker.strip().upper()
    if t.endswith(".SS") or t.endswith(".SH"):
        return "sh" + t.split(".")[0]
    if t.endswith(".SZ"):
        return "sz" + t.split(".")[0]
    if t.isdigit() and len(t) == 6:
        return ("sh" if t.startswith(("5", "6", "9")) else "sz") + t
    return None

def is_cn_ticker(ticker):
    t = ticker.strip().upper()
    return t.endswith((".SS", ".SZ", ".SH")) or (t.isdigit() and len(t) == 6)

def is_month_end_window(dt_obj):
    if dt_obj is None:
        return False
    d = pd.to_datetime(dt_obj).date()
    return ((d + timedelta(days=2)).month != d.month) or (d.day <= 1)

def get_intraday_multiplier(last_bar_date_obj, is_cn_market=True):
    bj_now = get_beijing_now()
    last_date = pd.to_datetime(last_bar_date_obj).date()
    if is_cn_market and last_date == bj_now.date() and bj_now.weekday() < 5:
        cur_mins = bj_now.hour * 60 + bj_now.minute
        open_mins, lunch_start, lunch_end, close_mins = 9*60+30, 11*60+30, 13*60, 15*60
        if open_mins <= cur_mins < close_mins:
            if cur_mins <= lunch_start: elapsed = cur_mins - open_mins
            elif cur_mins <= lunch_end: elapsed = 120.0
            else: elapsed = 120.0 + (cur_mins - lunch_end)
            u_mins =   [0.0,  15.0, 30.0, 60.0, 90.0, 120.0, 150.0, 180.0, 210.0, 240.0]
            u_shares = [0.01, 0.17, 0.28, 0.42, 0.51, 0.60,  0.70,  0.78,  0.88,  1.00]
            cum_share = float(np.interp(max(float(elapsed), 15.0), u_mins, u_shares))
            return 1.0 / cum_share, True
    return 1.0, False

# ==============================================================================
# 4. 极速防卡死数据引擎 (v3.2.3 含实时IOPV精准折溢价 + 东财/腾讯/新浪历史成交修复)
# ==============================================================================
@st.cache_data(ttl=300)
def fetch_all_realtime_quotes():
    syms = {sym for items in BASKET_MAP.values() for sym, _, _ in items}
    syms.update({sym for sym, _ in LEADER_TX_MAP.values()})
    etf_tx_map = {}
    for tkr in SECTOR_MAP.values():
        tx_s = to_tx_symbol(tkr)
        if tx_s:
            etf_tx_map[tx_s] = tkr
            syms.add(tx_s)

    all_syms = sorted(list(syms))
    res = {}
    iopv_res = {}
    if not all_syms:
        return res, iopv_res

    for i in range(0, len(all_syms), 45):
        chunk = all_syms[i:i+45]
        try:
            r = requests.get("https://qt.gtimg.cn/q=" + ",".join(chunk), headers=TX_HEADERS, timeout=4.5)
            if r.status_code != 200:
                continue
            text = r.content.decode("gbk", errors="ignore")
            for line in text.strip().split(";"):
                if '="' not in line:
                    continue
                head, body = line.split('="', 1)
                sym = head.replace("v_", "").strip()
                parts = body.split('"')[0].split("~")
                if len(parts) > 5 and parts[3] and parts[4]:
                    p_now, p_prev = float(parts[3]), float(parts[4])
                    if p_now > 0 and p_prev > 0:
                        res[sym] = (p_now / p_prev - 1.0) * 100.0
                        if sym in etf_tx_map and len(parts) > 81:
                            try:
                                v78 = float(parts[78]) if parts[78] else 0.0
                                v81 = float(parts[81]) if parts[81] else 0.0
                                if v78 > 0 and 0.5 < (v78 / p_now) < 2.0:
                                    prem_p = (p_now / v78 - 1.0) * 100.0
                                    iopv_r = ((v78 / v81 - 1.0) * 100.0) if (v81 > 0 and 0.5 < (v81 / p_now) < 2.0) else None
                                    iopv_res[etf_tx_map[sym]] = {"iopv": v78, "prem_pct": prem_p, "iopv_ret_pct": iopv_r}
                            except Exception:
                                pass
        except Exception:
            pass
    return res, iopv_res

def calc_basket_nav_estimate(ticker, etf_ret_1d_pct, recent_max_ret_pct, q_map, iopv_map=None):
    """
    v3.2.3 精准折溢价判定：有官方 IOPV 时只认真实折溢价 (|prem_pct|>=1.0%)，
    彻底消除前四大龙头领涨导致的假“!”失真警报；top4 回归观察龙头强弱的本职。
    """
    iopv_info = (iopv_map or {}).get(ticker, {})
    prem_pct = iopv_info.get("prem_pct")
    iopv_ret = iopv_info.get("iopv_ret_pct")
    prem_tag = f" · IOPV溢价{prem_pct:+.2f}%" if prem_pct is not None else ""

    if ticker not in BASKET_MAP:
        if iopv_ret is not None:
            is_dist = (prem_pct is not None and abs(prem_pct) >= 1.0) or (abs(etf_ret_1d_pct - iopv_ret) >= 1.0)
            s_tag = f"{iopv_ret:+.1f}% ⚠️" if is_dist else f"{iopv_ret:+.1f}%"
            f_det = f"{'⚠️折溢价·' if is_dist else ''}IOPV估 {iopv_ret:+.2f}%{prem_tag}"
            return iopv_ret, s_tag, f_det, "-", is_dist
        return None, "-", "-", "-", False

    valid_w, weighted_sum = 0.0, 0.0
    parts_str = []
    for sym, short_name, w in BASKET_MAP[ticker]:
        if sym in q_map:
            pct = q_map[sym]
            weighted_sum += pct * w
            valid_w += w
            parts_str.append(f"{short_name}{pct:+.1f}")
    if valid_w <= 0:
        return None, "-", "-", "-", False

    est_pct = weighted_sum / valid_w
    gap = abs(etf_ret_1d_pct - est_pct)

    if prem_pct is not None:
        is_distorted = (abs(prem_pct) >= 1.0) or (iopv_ret is not None and abs(etf_ret_1d_pct - iopv_ret) >= 1.0)
    else:
        is_distorted = (gap >= 1.8) or (recent_max_ret_pct >= 9.5 and gap >= 1.0)

    short_tag = f"{est_pct:+.1f}% ⚠️" if is_distorted else f"{est_pct:+.1f}%"
    compact_top4 = "/".join(parts_str)
    full_detail = f"{'⚠️折溢价·' if is_distorted else ''}四大权重估 {est_pct:+.2f}% ({'/'.join([p + '%' for p in parts_str])}){prem_tag}"
    return est_pct, short_tag, full_detail, compact_top4, is_distorted

def get_leader_fast_str(ticker, q_map):
    if ticker not in LEADER_TX_MAP:
        return "自选"
    sym, l_name = LEADER_TX_MAP[ticker]
    if sym not in q_map:
        return f"{l_name} (-)"
    l_ret = q_map[sym]
    l_tag = "✅领涨" if l_ret >= 0.5 else ("✅企稳" if l_ret >= -0.6 else "⏳消化")
    return f"{l_name} {l_ret:+.1f}% {l_tag}"

def fetch_tx_live_quote(tx_sym):
    try:
        r = requests.get(f"https://qt.gtimg.cn/q={tx_sym}", headers=TX_HEADERS, timeout=4)
        if r.status_code != 200 or '="' not in r.text:
            return None
        body = r.content.decode("gbk", errors="ignore").split('="')[1].split('"')[0]
        f = body.split("~")
        if len(f) < 38:
            return None
        price = float(f[3]) if f[3] else 0.0
        prev_c = float(f[4]) if f[4] else 0.0
        open_p = float(f[5]) if f[5] else 0.0
        vol = float(f[6]) if f[6] else 0.0
        high_p = float(f[33]) if f[33] else max(price, open_p)
        low_p = float(f[34]) if f[34] else min(price, open_p)
        amt_wan = float(f[37]) if f[37] else 0.0
        ts_raw = f[30].strip() if len(f) > 30 else ""
        q_date = pd.to_datetime(ts_raw[:8], format="%Y%m%d").normalize() if (len(ts_raw) >= 8 and ts_raw[:8].isdigit()) else None
        if price <= 0 or open_p <= 0 or q_date is None:
            return None
        return {
            "date": q_date, "open": open_p, "high": max(high_p, price, open_p),
            "low": min(low_p, price, open_p) if low_p > 0 else min(price, open_p),
            "close": price, "prev_close": prev_c, "volume": vol, "amt_wan": amt_wan
        }
    except Exception:
        return None

def fetch_tx_kline(tx_sym, count=260, adjust="qfq", retries=2):
    url = f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={tx_sym},day,,,{count},{adjust}"
    for _ in range(retries):
        try:
            r = requests.get(url, headers=TX_HEADERS, timeout=6.5)
            if r.status_code != 200:
                continue
            node = r.json().get("data", {}).get(tx_sym, {})
            if not isinstance(node, dict):
                continue
            rows = node.get("qfqday") or node.get("day") or []
            clean_rows = [row[:6] for row in rows if isinstance(row, list) and len(row) >= 6]
            if not clean_rows:
                continue
            df = pd.DataFrame(clean_rows, columns=["Date", "Open", "Close", "High", "Low", "Volume"])
            df["Date"] = pd.to_datetime(df["Date"], errors="coerce")
            df = df.dropna(subset=["Date"]).set_index("Date").sort_index()
            for col in ["Open", "High", "Low", "Close", "Volume"]:
                df[col] = pd.to_numeric(df[col], errors="coerce").astype(float)
            return df[["Open", "High", "Low", "Close", "Volume"]].loc[lambda x: ~x.index.duplicated(keep="last")]
        except Exception:
            continue
    return pd.DataFrame()

def _fetch_etf_uncached(ticker, days=260):
    tkr_clean = ticker.strip()
    bj_now = get_beijing_now()
    end_dt = bj_now.date()
    start_dt = end_dt - timedelta(days=int(days * 1.6))

    tx_sym = to_tx_symbol(tkr_clean)
    if tx_sym:
        df_tx = fetch_tx_kline(tx_sym, count=days, adjust="qfq", retries=2)
        if not df_tx.empty and len(df_tx) >= 20:
            qt = fetch_tx_live_quote(tx_sym)
            src_tag = "TX_Hist"
            if qt is not None:
                q_dt = qt["date"]
                med_v = float(df_tx["Volume"].tail(10).replace(0, np.nan).median())
                if np.isnan(med_v) or med_v <= 0:
                    med_v = max(qt["volume"], 1.0)
                if q_dt in df_tx.index:
                    df_tx.loc[q_dt, ["Open", "High", "Low", "Close"]] = [qt["open"], qt["high"], qt["low"], qt["close"]]
                    if qt["volume"] > 0 and (0.02 * med_v <= qt["volume"] <= 40 * med_v):
                        df_tx.loc[q_dt, "Volume"] = qt["volume"]
                    src_tag = "TX_Live" if q_dt.date() == bj_now.date() else "TX_Close"
                elif q_dt > df_tx.index[-1]:
                    v_aligned = qt["volume"]
                    if v_aligned > 50 * med_v: v_aligned /= 100.0
                    elif 0 < v_aligned < 0.005 * med_v: v_aligned *= 100.0
                    new_row = pd.DataFrame(
                        [[qt["open"], qt["high"], qt["low"], qt["close"], v_aligned]],
                        index=[q_dt], columns=["Open", "High", "Low", "Close", "Volume"]
                    )
                    df_tx = pd.concat([df_tx, new_row]).sort_index()
                    src_tag = "TX_Live" if q_dt.date() == bj_now.date() else "TX_Close"
            df_tx["Volume"] = df_tx["Volume"].replace(0.0, np.nan).ffill()
            return df_tx, src_tag

    yf_ticker = tkr_clean.replace(".SH", ".SS")
    try:
        df_yf = yf.Ticker(yf_ticker).history(
            start=start_dt.strftime('%Y-%m-%d'),
            end=(end_dt + timedelta(days=2)).strftime('%Y-%m-%d'),
            timeout=6
        )
        if df_yf is not None and not df_yf.empty:
            df_yf.index = pd.to_datetime(df_yf.index).tz_localize(None).normalize()
            for col in ['Open', 'High', 'Low', 'Close', 'Volume']:
                df_yf[col] = pd.to_numeric(df_yf[col], errors='coerce').astype(float)
            df_yf['Volume'] = df_yf['Volume'].replace(0.0, np.nan).ffill()
            return df_yf[['Open', 'High', 'Low', 'Close', 'Volume']].sort_index(), "YF"
    except Exception:
        pass
    return pd.DataFrame(), "FAIL"

@st.cache_data(ttl=600)
def get_etf_data_v3(ticker, days=260):
    return _fetch_etf_uncached(ticker, days=days)

@st.cache_data(ttl=600)
def fetch_tickers_parallel(tickers_tuple, days=260):
    out = {}
    with ThreadPoolExecutor(max_workers=8) as ex:
        fut_map = {ex.submit(_fetch_etf_uncached, t, days): t for t in tickers_tuple}
        for fut in as_completed(fut_map):
            t = fut_map[fut]
            try:
                out[t] = fut.result(timeout=12)
            except Exception:
                out[t] = (pd.DataFrame(), "FAIL")
    return out

def get_cn_turnover_live_split():
    sh_qt = fetch_tx_live_quote("sh000001")
    sz_qt = fetch_tx_live_quote("sz399001")
    if sh_qt and sz_qt and (sh_qt["amt_wan"] + sz_qt["amt_wan"]) > 1e7:
        return sh_qt, sz_qt, "TX"
    try:
        r = requests.get("https://hq.sinajs.cn/list=s_sh000001,s_sz399001", headers={"Referer": "https://finance.sina.com.cn"}, timeout=4)
        if r.status_code == 200 and "hq_str_s_sh000001=" in r.text:
            amts = []
            for line in r.text.strip().split(";"):
                if '="' in line:
                    parts = line.split('="')[1].rstrip('"\r\n ').split(",")
                    if len(parts) >= 6:
                        amts.append(float(parts[5]))
            if len(amts) == 2 and sum(amts) > 1e7:
                bj_dt = pd.Timestamp(get_beijing_now().date())
                return {"date": bj_dt, "amt_wan": amts[0]}, {"date": bj_dt, "amt_wan": amts[1]}, "Sina"
    except Exception:
        pass
    return None, None, None

def _fetch_em_index_amt_trillion(secid, lmt=350):
    try:
        r = requests.get(
            "https://push2his.eastmoney.com/api/qt/stock/kline/get",
            params={
                "secid": secid, "fields1": "f1,f3", "fields2": "f51,f57",
                "klt": "101", "fqt": "0", "end": "20500101", "lmt": str(lmt)
            },
            headers={"User-Agent": TX_HEADERS["User-Agent"], "Referer": "https://quote.eastmoney.com/"},
            timeout=4.5
        )
        klines = (r.json().get("data") or {}).get("klines") or [] if r.status_code == 200 else []
        if not klines:
            return pd.Series(dtype="float64")
        rows = [line.split(",") for line in klines if "," in line]
        s = pd.Series(
            [float(x[1]) / 1e12 for x in rows],
            index=pd.to_datetime([x[0] for x in rows])
        ).sort_index()
        return s[s > 0]
    except Exception:
        return pd.Series(dtype="float64")

def _fetch_sina_index_kline(sym, count=320):
    try:
        r = requests.get(
            "https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/CN_MarketData.getKLineData",
            params={"symbol": sym, "scale": "240", "ma": "no", "datalen": str(count)},
            headers={"User-Agent": TX_HEADERS["User-Agent"], "Referer": "https://finance.sina.com.cn/"},
            timeout=5
        )
        data = r.json() if r.status_code == 200 else []
        if not isinstance(data, list) or len(data) < 30:
            return pd.DataFrame()
        df = pd.DataFrame(data)
        df["Date"] = pd.to_datetime(df["day"], errors="coerce")
        df = df.dropna(subset=["Date"]).set_index("Date").sort_index()
        for col in ["close", "volume"]:
            df[col] = pd.to_numeric(df[col], errors="coerce").astype(float)
        return df.rename(columns={"close": "Close", "volume": "Volume"})[["Close", "Volume"]]
    except Exception:
        return pd.DataFrame()

def build_real_cn_turnover_series(index_dates, fallback_amt_300=None):
    sh_qt, sz_qt, live_src = get_cn_turnover_live_split()

    # 1. 首选：东财原生指数成交额（历史零缩放误差）
    em_sh = _fetch_em_index_amt_trillion("1.000001", lmt=350)
    em_sz = _fetch_em_index_amt_trillion("0.399001", lmt=350)
    common_em = em_sh.index.intersection(em_sz.index)
    if len(common_em) > 30:
        s_total = (em_sh.loc[common_em] + em_sz.loc[common_em]).copy()
        if sh_qt and sz_qt:
            q_dt = sh_qt["date"]
            live_raw = (sh_qt["amt_wan"] + sz_qt["amt_wan"]) / 1e8
            mult_live, is_ext_live = get_intraday_multiplier(q_dt, is_cn_market=True)
            s_total.loc[q_dt] = round(live_raw * mult_live, 2) if is_ext_live else round(live_raw, 2)
            s_total = s_total.sort_index()
            tag = f"✅(EM+{live_src}{'_U' if is_ext_live else '_Close'})"
        else:
            tag = "✅(EM_Daily)"
        return s_total.reindex(index_dates).ffill().bfill().round(2), tag

    # 2. 备用：腾讯(320+qfq) -> 新浪指数K线（严格剔除今日未收盘柱，绝不用盘中柱放大历史）
    sh_df = fetch_tx_kline("sh000001", count=320, adjust="qfq", retries=2)
    sz_df = fetch_tx_kline("sz399001", count=320, adjust="qfq", retries=2)
    hist_src = "TX"
    if sh_df.empty or sz_df.empty:
        sh_df = _fetch_sina_index_kline("sh000001", count=320)
        sz_df = _fetch_sina_index_kline("sz399001", count=320)
        hist_src = "Sina"

    if sh_qt and sz_qt and not sh_df.empty and not sz_df.empty:
        q_dt = sh_qt["date"]
        common = sh_df.index.intersection(sz_df.index)
        hist_idx = common[common < q_dt]
        if len(hist_idx) > 30:
            sh_p = (sh_df.loc[hist_idx, "Close"] * sh_df.loc[hist_idx, "Volume"]).replace(0, np.nan).ffill()
            sz_p = (sz_df.loc[hist_idx, "Close"] * sz_df.loc[hist_idx, "Volume"]).replace(0, np.nan).ffill()
            live_raw = (sh_qt["amt_wan"] + sz_qt["amt_wan"]) / 1e8
            mult_live, is_ext_live = get_intraday_multiplier(q_dt, is_cn_market=True)
            est_today = round(live_raw * mult_live, 2) if is_ext_live else round(live_raw, 2)

            sh_est = (sh_qt["amt_wan"] / 1e8) * (mult_live if is_ext_live else 1.0)
            sz_est = (sz_qt["amt_wan"] / 1e8) * (mult_live if is_ext_live else 1.0)

            sh_ref_pv = float(sh_p.iloc[-1])
            sz_ref_pv = float(sz_p.iloc[-1])
            if live_src == "TX" and hist_src == "TX" and sh_qt.get("volume", 0) > 0 and sz_qt.get("volume", 0) > 0:
                sh_v_est = sh_qt["volume"] * (mult_live if is_ext_live else 1.0)
                sz_v_est = sz_qt["volume"] * (mult_live if is_ext_live else 1.0)
                if 0.15 <= (sh_v_est / (float(sh_df.loc[hist_idx[-1], "Volume"]) + 1e-9)) <= 6.0:
                    sh_ref_pv = sh_qt["close"] * sh_v_est
                if 0.15 <= (sz_v_est / (float(sz_df.loc[hist_idx[-1], "Volume"]) + 1e-9)) <= 6.0:
                    sz_ref_pv = sz_qt["close"] * sz_v_est

            s_hist = sh_p * (sh_est / (sh_ref_pv + 1e-12)) + sz_p * (sz_est / (sz_ref_pv + 1e-12))
            s_hist.loc[q_dt] = est_today
            tag = f"✅({live_src}+{hist_src}Hist_{'U' if is_ext_live else 'Close'})"
            return s_hist.sort_index().reindex(index_dates).ffill().bfill().round(2), tag

    # 3. 终极兜底：同样剥离今日柱，用昨日已收盘 510300 波形锚定
    if sh_qt and sz_qt:
        q_dt = sh_qt["date"]
        live_raw = (sh_qt["amt_wan"] + sz_qt["amt_wan"]) / 1e8
        mult_live, is_ext_live = get_intraday_multiplier(q_dt, is_cn_market=True)
        est_amt = round(live_raw * mult_live, 2) if is_ext_live else round(live_raw, 2)
        if fallback_amt_300 is not None and fallback_amt_300.dropna().nunique() > 30:
            fb_s = fallback_amt_300.ffill().bfill()
            fb_hist = fb_s[fb_s.index < q_dt]
            if not fb_hist.empty and float(fb_hist.iloc[-1]) > 0:
                shaped = (fb_hist * (est_amt / float(fb_hist.iloc[-1]))).clip(0.8, 3.2)
                shaped.loc[q_dt] = est_amt
                return shaped.sort_index().reindex(index_dates).ffill().bfill().round(2), f"⚠️({live_src}_Live+300Fix)"
        return pd.Series(est_amt, index=index_dates), f"⚠️({live_src}_LiveOnly)"

    return pd.Series(np.nan, index=index_dates), "❌(Fallback_4ETF)"

# ==============================================================================
# 5. 统一微观量价与时机信号引擎 (v3.2.3 含 dd20 恐慌坑探针 + CD-SW 缩量豁免)
# ==============================================================================
def calc_smart_vr(vol_series, is_cn_market=True):
    if len(vol_series) < 6:
        return 1.0, False
    prev_5_vols = vol_series.iloc[-6:-1]
    base_vol = 0.5 * prev_5_vols.mean() + 0.5 * prev_5_vols.median()
    if base_vol <= 0:
        return 1.0, False
    mult, is_extrap = get_intraday_multiplier(vol_series.index[-1], is_cn_market=is_cn_market)
    return (float(vol_series.iloc[-1]) * mult) / (base_vol + 1e-9), is_extrap

def is_bar_distribution(close_p, prev_close_p, high_p, low_p, vr_val):
    ret_1d = (close_p / (prev_close_p + 1e-9)) - 1.0
    c_pos = (close_p - low_p) / max(high_p - low_p, 1e-6)
    upper_shadow_pct = (high_p - close_p) / (close_p + 1e-9)
    day_amp_pct = (high_p - low_p) / (low_p + 1e-9)
    return (vr_val > 1.38) and ((ret_1d < -0.015) or ((c_pos < 0.35) and (upper_shadow_pct > 0.012) and (day_amp_pct > 0.015)))

def check_cooldown_lock(close_s, high_s, low_s, vol_s, lookback=3):
    n = len(close_s)
    if n < lookback + 7:
        return False
    curr_close = float(close_s.iloc[-1])
    for offset in range(2, lookback + 2):
        idx = n - offset
        c_p, prev_c = float(close_s.iloc[idx]), float(close_s.iloc[idx - 1])
        h_p, l_p = float(high_s.iloc[idx]), float(low_s.iloc[idx])
        prev_5_v = vol_s.iloc[idx - 5:idx]
        v_bar = float(vol_s.iloc[idx]) / (0.5 * prev_5_v.mean() + 0.5 * prev_5_v.median() + 1e-9)
        if is_bar_distribution(c_p, prev_c, h_p, l_p, v_bar) and curr_close < h_p:
            return True
    return False

def analyze_etf_from_df(ticker, raw_df, src_tag, base_close_series, q_map, iopv_map=None, ma_period=200, manual_ma_val=None, is_active_t1=False):
    if raw_df is None or raw_df.empty or len(raw_df) < 55:
        return None

    s_close = raw_df['Close'].ffill().dropna()
    s_vol = raw_df['Volume'].ffill().fillna(0)
    s_high = raw_df['High'].ffill().dropna()
    s_low = raw_df['Low'].ffill().dropna()

    bj_today = get_beijing_now().date()
    last_bar_dt = s_close.index[-1].date()
    is_cn = is_cn_ticker(ticker)
    if is_cn and bj_now_global.weekday() < 5 and bj_now_global.hour >= 10:
        fresh_tag = f"{last_bar_dt.strftime('%m-%d')} 实时" if last_bar_dt == bj_today else f"⚠️ {last_bar_dt.strftime('%m-%d')} 滞后"
    else:
        fresh_tag = f"{last_bar_dt.strftime('%m-%d')}"

    base_aligned = (
        base_close_series.reindex(base_close_series.index.union(s_close.index))
        .sort_index().ffill().reindex(s_close.index).dropna()
    )
    common_idx = s_close.index.intersection(base_aligned.index)
    if len(common_idx) >= 25:
        rs_curve = s_close.loc[common_idx] / base_aligned.loc[common_idx]
        rs_20d = float((rs_curve.iloc[-1] / rs_curve.iloc[-20]) - 1.0)
        rs_10d = float((rs_curve.iloc[-1] / rs_curve.iloc[-10]) - 1.0)
        rs_5d = float((rs_curve.iloc[-1] / rs_curve.iloc[-5]) - 1.0)
    else:
        rs_20d = rs_10d = rs_5d = 0.0

    curr_p, prev_p = float(s_close.iloc[-1]), float(s_close.iloc[-2])
    ret_1d = (curr_p / prev_p) - 1.0
    ret_3d = (curr_p / float(s_close.iloc[-4])) - 1.0 if len(s_close) >= 4 else 0.0
    abs_ret_20d = (curr_p / float(s_close.iloc[-20])) - 1.0
    recent_max_ret_pct = float(s_close.pct_change().tail(3).max() * 100.0)

    # 20日高点回撤 (dd20)：直观判断“跌得够不够惨”
    high_20 = float(s_high.tail(20).max())
    dd_20 = (curr_p / (high_20 + 1e-9)) - 1.0

    prev_c_s = s_close.shift(1)
    tr_abs = pd.concat([s_high - s_low, (s_high - prev_c_s).abs(), (s_low - prev_c_s).abs()], axis=1).max(axis=1)
    tr_pct_60 = (tr_abs / (prev_c_s + 1e-9)).tail(60)
    ret_60 = s_close.pct_change().tail(60)
    tr_down_pool = tr_pct_60[ret_60 <= 0.035].dropna()
    down_tr_med = float(tr_down_pool.median()) if len(tr_down_pool) >= 15 else (float(tr_pct_60.dropna().median()) if not tr_pct_60.dropna().empty else 0.035)
    atr3_down_pct = float(np.clip(3.0 * down_tr_med, 0.08, 0.14))

    basket_est_pct, basket_short, basket_detail, compact_top4, is_distorted = calc_basket_nav_estimate(
        ticker, ret_1d * 100.0, recent_max_ret_pct, q_map, iopv_map=iopv_map
    )

    ma10_s = s_close.rolling(10).mean()
    ma20_s = s_close.rolling(20).mean()
    ma50_s = s_close.rolling(50).mean()
    ma10, prev_ma10 = float(ma10_s.iloc[-1]), float(ma10_s.iloc[-2])
    ma20, prev_ma20 = float(ma20_s.iloc[-1]), float(ma20_s.iloc[-2])
    ma50 = float(ma50_s.iloc[-1])
    ma50_up = ma50 >= float(ma50_s.iloc[-5])
    ma_main = manual_ma_val if manual_ma_val is not None else (float(s_close.rolling(ma_period).mean().iloc[-1]) if len(s_close) >= ma_period else ma50)
    above_main = curr_p >= ma_main

    bias_10 = (curr_p / ma10) - 1.0
    bias_20 = (curr_p / ma20) - 1.0
    bias_50 = (curr_p / ma50) - 1.0
    was_above_10 = prev_p >= prev_ma10
    was_above_20 = prev_p >= prev_ma20

    vr, is_extrap = calc_smart_vr(s_vol, is_cn_market=is_cn)
    c_pos = (curr_p - float(s_low.iloc[-1])) / max(float(s_high.iloc[-1]) - float(s_low.iloc[-1]), 1e-6)
    today_dist = is_bar_distribution(curr_p, prev_p, float(s_high.iloc[-1]), float(s_low.iloc[-1]), vr)
    in_cooldown = check_cooldown_lock(s_close, s_high, s_low, s_vol, lookback=3)

    # 现役 Tier 1 恐慌安全区判定（三眼直觉法量化投影：够惨 + 卖干了，且避开第一刀放量砸盘）
    leader_resilient = (basket_est_pct is not None) and ((basket_est_pct - ret_1d * 100.0) >= 0.8)
    is_deep_enough = ((bias_20 < 0) and (bias_50 >= -0.035)) or (dd_20 <= -0.10)
    is_exhausted = (not today_dist) and ((vr < 0.80) or (c_pos >= 0.55) or leader_resilient)
    is_panic_pit = is_deep_enough and is_exhausted

    if rs_20d > 0.03:
        if rs_5d <= -0.03: fund_state = "⚠️ 高位急杀/退潮"
        elif abs_ret_20d <= 0: fund_state = "🛡️ 逆势抗跌"
        elif rs_5d > 0.05: fund_state = "🔥 强势吸筹 & 逼空"
        elif rs_20d > 0.04 and rs_5d < 0.008 and (rs_5d < rs_20d * 0.15): fund_state = "⏳ 动量衰减 (防抽血)"
        else: fund_state = "🌊 稳健吸筹 (真涨)"
    elif rs_20d < -0.03:
        if rs_5d >= 0.04: fund_state = "🌱 深坑强反抽"
        elif rs_5d >= -0.015 and bias_10 > -0.025 and vr >= 1.0: fund_state = "🛡️ 深坑抗跌企稳"
        elif rs_5d < -0.05: fund_state = "🩸 持续失血抛售"
        else: fund_state = "📉 阴跌失血"
    else:
        if rs_5d > 0.05: fund_state = "🚀 短期暴力点火"
        elif rs_5d < -0.05: fund_state = "⚠️ 短期砸盘"
        else: fund_state = "⚖️ 随波逐流"

    is_overextended = (bias_10 > 0.08) or (ret_3d > 0.145)
    is_under_rebound_20 = (bias_50 < 0) and (-0.025 <= bias_20 <= 0.005) and (not was_above_20) and (ret_1d > 0.0) and (vr < 1.15)
    is_true_pullback = (
        ((-0.025 <= bias_10 <= 0.025) and (was_above_10 or ret_1d <= 0.008)) or
        ((-0.010 <= bias_20 <= 0.022) and was_above_20 and (ret_1d <= 0.008))
    )
    is_cd_shrinking_dip = (bias_50 > 0) and (bias_20 > 0) and (vr < 0.80) and (-0.030 <= bias_10 <= 0.005)

    if today_dist:
        micro_mirror, otc_cmd, st_code = "🩸 放量长上影/阴线 (派发)", "🩸 5.放量派发警戒 (禁接第一刀/守20MA)", "DS"
    elif is_active_t1 and is_panic_pit:
        micro_mirror, otc_cmd, st_code = "🎯 恐慌回踩安全区 (核查非证伪)", "🎯 恐慌安全区 (验明非证伪→15%左弹窗口)", "PIT"
    elif is_overextended and ret_1d < -0.015:
        micro_mirror, otc_cmd, st_code = "🌊 脉冲后回调消化 (等贴10MA)", "🌊 脉冲回调消化 (暂缓申购/等贴10MA)", "PB"
    elif is_overextended:
        if bias_50 > 0.05:
            micro_mirror, otc_cmd, st_code = "🚨 高位乖离过热 (禁追/呼气)", "🚨 4A.高位过热 (禁追/可分批呼气)", "OB"
        else:
            micro_mirror, otc_cmd, st_code = "⚡ 低位政策脉冲 (禁追/莫轻卖)", "⚡ 4B.低位脉冲 (禁追/持仓稳拿)", "LI"
    elif in_cooldown:
        if is_cd_shrinking_dip:
            micro_mirror, otc_cmd, st_code = "🎯 冷却期缩量贴10MA (洗盘观察)", "🎯 冷却缩量贴10MA (核验资金流→可评估小左侧)", "CD-SW"
        else:
            micro_mirror, otc_cmd, st_code = "⚠️ 分歧冷却期 (前3日未反包)", "⚠️ 分歧冷却期 (暂缓追高/等缩量)", "CD"
    elif vr > 1.30 and ret_1d > 0.015 and c_pos >= 0.58 and bias_10 <= 0.065:
        if bias_50 >= -0.01:
            micro_mirror, otc_cmd, st_code = "💎 放量真阳起跑 (扫货)", "🔥 2.起跑突破买点 (可右侧吸气)", "BO"
        else:
            micro_mirror, otc_cmd, st_code = "🚀 水下放量点火", "🌱 2B.水下点火 (轻仓/防50MA压制)", "IG"
    elif is_under_rebound_20:
        micro_mirror, otc_cmd, st_code = "🧱 无量反抽20MA遇阻 (防回落)", "🧱 无量反抽20MA压制 (禁追高/等放量突破)", "UR"
    elif is_true_pullback and vr < 0.95 and (rs_20d > -0.02 or rs_5d > 0.008):
        if bias_50 >= 0:
            micro_mirror, otc_cmd, st_code = "🎯 水上回踩10/20MA (甜点)", "🎯 1.水上回踩甜点 (最佳低吸申购)", "SW"
        elif bias_50 >= -0.038:
            micro_mirror, otc_cmd, st_code = "🚧 逼近50MA天花板", "🚧 逼近50MA颈线 (等突破或回踩)", "CE"
        else:
            micro_mirror, otc_cmd, st_code = "🌱 水下回踩10MA (中继)", "🌱 3.水下回踩中继 (仅小额试仓)", "UP"
    elif -0.038 <= bias_50 < 0 and not ma50_up:
        micro_mirror, otc_cmd, st_code = "🚧 逼近50MA天花板", "🚧 50MA颈线压制 (观望)", "CE"
    elif bias_50 < -0.05 and vr < 0.75:
        micro_mirror, otc_cmd, st_code = "❄️ 低位地量冰点", "❄️ 左侧地量冰点 (等放量企稳)", "FZ"
    else:
        micro_mirror, st_code = "⚖️ 量价常态博弈", "NM"
        if above_main and bias_50 >= 0 and rs_10d > 0: otc_cmd = "🌊 中线多头趋势 (持有/等贴10MA)"
        elif bias_50 >= 0: otc_cmd = "⚖️ 水上震荡消化 (等贴10MA)"
        else: otc_cmd = "❄️ 水下重力压制 (观望蛰伏)"

    if is_distorted:
        st_code = st_code + "!"

    return {
        "ticker": ticker, "df": raw_df, "fresh_tag": fresh_tag,
        "curr_p": curr_p, "ret_1d": ret_1d, "ret_3d": ret_3d,
        "dd_20": dd_20, "is_panic_pit": is_panic_pit,
        "atr3_pct": atr3_down_pct,
        "basket_est_pct": basket_est_pct, "basket_short": basket_short,
        "basket_detail": basket_detail, "compact_top4": compact_top4, "is_distorted": is_distorted,
        "bias_10": bias_10, "bias_20": bias_20, "bias_50": bias_50,
        "rs_20d": rs_20d, "rs_10d": rs_10d, "rs_5d": rs_5d,
        "vr": vr, "is_extrap": is_extrap,
        "fund_state": fund_state, "micro_mirror": micro_mirror, "otc_cmd": otc_cmd,
        "st_code": st_code, "leader_str": get_leader_fast_str(ticker, q_map), "today_dist": today_dist
    }

# ==============================================================================
# 6. 并发宏观数据抓取、双核评分 & 三维生态评分引擎
# ==============================================================================
def score_linear(val, min_val, max_val, max_score, reverse=False):
    if pd.isna(val):
        return max_score * 0.5
    score = ((val - min_val) / (max_val - min_val) * max_score) if not reverse else ((max_val - val) / (max_val - min_val) * max_score)
    return max(0.0, min(float(max_score), float(score)))

def get_tga_forecast(curr_tga_billion, target_val):
    today = get_beijing_now()
    m, d = today.month, today.day
    msg, risk = "⚪ 平稳周期", "Normal"
    if m == 4 and 10 <= d <= 22: msg, risk = "🚨 4.15税期吸水", "High"
    elif m in [6, 9, 10, 12] and 12 <= d <= 20: msg, risk = "🟠 季中缴税吸水", "High"
    elif 13 <= d <= 18: msg, risk = "🟢 国债付息释放", "Low"
    elif 1 <= d <= 5: msg, risk = "🔵 月初财政支出", "Low"
    return msg, target_val - curr_tga_billion, risk

@st.cache_data(ttl=900)
def fetch_and_sync_data(api_key_str):
    bj_now = get_beijing_now()
    end = bj_now.replace(tzinfo=None)
    start = end - timedelta(days=500)
    status_report = {}

    fred_map = {
        'tips': 'DFII10', 'spread': 'BAMLH0A0HYM2', 'assets': 'WALCL',
        'tga': 'WTREGEN', 'rrp': 'RRPONTSYD', 'sofr': 'SOFR',
        'iorb': 'IORB', 'us2y': 'DGS2', 'us10y': 'DGS10',
        'term_premium': 'THREEFYTP10'
    }

    def _get_fred_one(key, fid):
        fr = Fred(api_key=api_key_str)
        try:
            s = fr.get_series(fid, start - timedelta(days=30), end)
            if s is not None and not s.empty:
                s.index = pd.to_datetime(s.index).tz_localize(None).normalize()
                return key, s, "✅"
        except Exception:
            if key == 'term_premium':
                try:
                    s_fb = fr.get_series('ACMTP10', start - timedelta(days=30), end)
                    if s_fb is not None and not s_fb.empty:
                        s_fb.index = pd.to_datetime(s_fb.index).tz_localize(None).normalize()
                        return key, s_fb, "✅(ACM)"
                except Exception:
                    pass
        return key, None, "❌"

    data_dict = {}
    with ThreadPoolExecutor(max_workers=5) as ex:
        futs = [ex.submit(_get_fred_one, k, v) for k, v in fred_map.items()]
        for fut in as_completed(futs):
            try:
                k, s, st_s = fut.result(timeout=10)
                status_report[f"FRED:{k}"] = st_s
                if s is not None:
                    data_dict[k] = s
            except Exception:
                pass

    sofr_meta = {"raw_date": None, "raw_val": -1.0, "raw_prev": -1.0, "is_month_end": False}
    if 'sofr' in data_dict and 'iorb' in data_dict:
        raw_bp = pd.DataFrame({'sofr': data_dict['sofr'], 'iorb': data_dict['iorb']})
        raw_bp['iorb'] = raw_bp['iorb'].ffill()
        raw_bp = raw_bp.dropna(subset=['sofr', 'iorb'])
        if not raw_bp.empty:
            raw_sp = ((raw_bp['sofr'] - raw_bp['iorb']) * 100.0).round(2)
            sofr_meta["raw_date"] = raw_sp.index[-1]
            sofr_meta["raw_val"] = float(raw_sp.iloc[-1])
            sofr_meta["raw_prev"] = float(raw_sp.iloc[-2]) if len(raw_sp) >= 2 else float(raw_sp.iloc[-1])
            sofr_meta["is_month_end"] = is_month_end_window(raw_sp.index[-1])

    yf_sym_map = {
        'dxy': 'DX-Y.NYB', 'copper': 'HG=F', 'gold': 'GC=F',
        'hkd': 'HKD=X', 'cny': 'CNY=X', 'hsi': '^HSI',
        'btc': 'BTC-USD', 'qqq': 'QQQ', 'move': '^MOVE', 'vix': '^VIX'
    }
    yf_dict = {k: pd.Series(dtype='float64') for k in yf_sym_map}
    try:
        df_yf_all = yf.download(
            list(yf_sym_map.values()),
            start=start - timedelta(days=15),
            end=end + timedelta(days=2),
            progress=False, threads=True, timeout=8
        )
        if df_yf_all is not None and not df_yf_all.empty and 'Close' in df_yf_all.columns:
            close_tbl = df_yf_all['Close']
            for k, sym in yf_sym_map.items():
                if sym in close_tbl.columns:
                    s_c = pd.to_numeric(close_tbl[sym], errors='coerce').astype(float).dropna()
                    if not s_c.empty:
                        s_c.index = pd.to_datetime(s_c.index).tz_localize(None).normalize()
                        yf_dict[k] = s_c
                        status_report[k.upper()] = "✅"
                    else:
                        status_report[k.upper()] = "❌"
                else:
                    status_report[k.upper()] = "❌"
    except Exception:
        for k in yf_sym_map:
            status_report[k.upper()] = "❌"

    btc_raw_s = yf_dict.pop('btc', pd.Series(dtype='float64'))
    btc_pos_days = 14
    if not btc_raw_s.empty:
        btc_ret = btc_raw_s.pct_change().dropna() * 100
        btc_pos_days = int((btc_ret.tail(28) > 0).sum())
    sofr_meta["btc_pos_days"] = btc_pos_days

    cn_proxies = {"AS300": "510300.SS", "ChiNext": "159915.SZ", "DivLowVol": "512890.SS"}
    cn_raw_map = {}
    with ThreadPoolExecutor(max_workers=3) as ex:
        futs = {ex.submit(_fetch_etf_uncached, tkr, 320): name for name, tkr in cn_proxies.items()}
        for fut in as_completed(futs):
            nm = futs[fut]
            try:
                cn_raw_map[nm] = fut.result(timeout=8)
            except Exception:
                cn_raw_map[nm] = (pd.DataFrame(), "FAIL")

    def _extract_cn(name):
        df_c, src = cn_raw_map.get(name, (pd.DataFrame(), "FAIL"))
        if df_c.empty:
            status_report[name] = "❌"
            return pd.Series(dtype='float64'), pd.Series(dtype='float64')
        status_report[name] = f"✅({src})"
        v_s = df_c['Volume'].copy()
        mult_v, is_ext_v = get_intraday_multiplier(v_s.index[-1], is_cn_market=True)
        if is_ext_v and pd.notna(v_s.iloc[-1]) and v_s.iloc[-1] > 0:
            v_s.iloc[-1] = float(v_s.iloc[-1]) * mult_v
        return df_c['Close'], v_s

    as300_c, as300_v = _extract_cn("AS300")
    chinext_c, chinext_v = _extract_cn("ChiNext")
    div_low_c, _ = _extract_cn("DivLowVol")

    yf_dict.update({
        'as300': as300_c, 'as300_vol': as300_v,
        'chinext': chinext_c, 'chinext_vol': chinext_v,
        'div_low': div_low_c
    })

    df = pd.DataFrame({**data_dict, **yf_dict})
    df.index = pd.to_datetime(df.index).tz_localize(None).normalize()
    df = df[df.index.weekday < 5]
    df = df.sort_index().loc[pd.Timestamp(start.date()):pd.Timestamp(end.date())]
    for v_col in ['as300_vol', 'chinext_vol']:
        if v_col in df.columns:
            df[v_col] = df[v_col].replace(0.0, np.nan)
    df = df.ffill().dropna(subset=['qqq', 'as300'], how='all')

    if not df.empty:
        assets_s = df.get('assets', pd.Series(0.0, index=df.index)).ffill().fillna(0.0)
        tga_s = df.get('tga', pd.Series(0.0, index=df.index)).ffill().fillna(0.0)
        rrp_s = df.get('rrp', pd.Series(0.0, index=df.index)).ffill().fillna(0.0)

        df['nl'] = (assets_s / 1000000.0) - (tga_s / 1000000.0) - (rrp_s / 1000.0)
        if 'copper' in df.columns and 'gold' in df.columns:
            df['cg_ratio'] = df['copper'] / df['gold']
        if 'sofr' in df.columns and 'iorb' in df.columns:
            df['sofr_spread'] = ((df['sofr'] - df['iorb']) * 100.0).round(2)
        if 'us10y' in df.columns and 'us2y' in df.columns:
            df['yield_curve'] = (df['us10y'] - df['us2y']).round(3)

        amt_300 = df['as300'] * df['as300_vol']
        real_to_s, to_tag = build_real_cn_turnover_series(df.index, fallback_amt_300=amt_300)
        if real_to_s.notna().sum() > 20:
            df['cn_turnover_series'] = real_to_s
            status_report["CN_Turnover"] = to_tag
        else:
            ratio_fb = (amt_300 / (amt_300.rolling(30, min_periods=5).median() + 1e-9)).clip(0.6, 2.4).fillna(1.0)
            df['cn_turnover_series'] = (1.60 * ratio_fb).round(2)
            status_report["CN_Turnover"] = "⚠️(ETF_Fallback)"

    return df, status_report, sofr_meta

def calculate_dual_scores(df, fms_val, cn_turnover_input, cn_bond):
    if df.empty:
        return df, 50.0, 1.55, {}
    if 'spread' in df.columns and df['spread'].max() < 50:
        df['spread'] = df['spread'] * 100.0

    gsmi_history, cn_score_history = [], []
    nl_ma20 = df['nl'].rolling(20).mean()
    tips_ma20 = df['tips'].rolling(20).mean()
    cg_ma200 = df['cg_ratio'].rolling(200).mean()
    as300_ma20 = df['as300'].rolling(20).mean()
    chinext_ma20 = df['chinext'].rolling(20).mean()
    div_ma60 = df['div_low'].rolling(60).mean()

    latest_panic_vol = False
    latest_s_nl, latest_s_tips, latest_s_cg = 0.0, 0.0, 0.0

    for i in range(len(df)):
        if i < 20:
            gsmi_history.append(np.nan)
            cn_score_history.append(np.nan)
            continue

        nl_b20 = (df['nl'].iloc[i] / (nl_ma20.iloc[i] + 1e-9)) - 1.0 if pd.notna(nl_ma20.iloc[i]) else 0.0
        nl_c5 = (df['nl'].iloc[i] / (df['nl'].iloc[i-5] + 1e-9)) - 1.0
        s_nl = score_linear(nl_b20, -0.02, 0.02, 15, reverse=False) + score_linear(nl_c5, -0.015, 0.015, 10, reverse=False)

        tips_cur = df['tips'].iloc[i]
        tips_diff20 = (tips_cur - tips_ma20.iloc[i]) if pd.notna(tips_ma20.iloc[i]) else 0.0
        s_tips = score_linear(tips_cur, 0.8, 3.2, 14, reverse=True) + score_linear(tips_diff20, -0.20, 0.20, 6, reverse=True)

        s_dxy = score_linear(df['dxy'].iloc[i], 98, 108, 15, reverse=True)
        s_fms = score_linear(fms_val, 3.5, 6.0, 15, reverse=False)

        cg_b200 = (df['cg_ratio'].iloc[i] / (cg_ma200.iloc[i] + 1e-9)) - 1.0 if pd.notna(cg_ma200.iloc[i]) else 0.0
        cg_prev = df['cg_ratio'].iloc[i-10:i-5].mean()
        cg_mom = (df['cg_ratio'].iloc[i] / (cg_prev + 1e-9)) - 1.0 if pd.notna(cg_prev) else 0.0
        s_cg = score_linear(cg_b200, -0.08, 0.08, 10, reverse=False) + score_linear(cg_mom, -0.03, 0.03, 5, reverse=False)

        s_spread = score_linear(df['spread'].iloc[i], 300, 600, 10, reverse=True)
        gsmi_history.append(round(s_nl + s_tips + s_dxy + s_fms + s_cg + s_spread, 1))

        day_to = cn_turnover_input if (i == len(df) - 1 and cn_turnover_input > 0) else df['cn_turnover_series'].iloc[i]
        s_vol_abs = score_linear(day_to, 1.2, 2.2, 25, reverse=False)
        v_ratio_5d = df['cn_turnover_series'].iloc[i-4:i+1].mean() / (df['cn_turnover_series'].iloc[i-19:i+1].median() + 1e-9)
        s_vol_mom = score_linear(v_ratio_5d, 0.7, 1.35, 10, reverse=False)

        as300_r1 = (df['as300'].iloc[i] / (df['as300'].iloc[i-1] + 1e-9)) - 1.0
        chinext_r1 = (df['chinext'].iloc[i] / (df['chinext'].iloc[i-1] + 1e-9)) - 1.0
        is_panic_day = (as300_r1 < -0.012) or (chinext_r1 < -0.022)
        if is_panic_day:
            worst_drop = min(as300_r1, chinext_r1 * 0.65)
            vol_pen = float(np.clip(1.0 + worst_drop * 18.0, 0.35, 0.85))
            s_vol_abs = s_vol_abs * vol_pen
            s_vol_mom = 0.0 if v_ratio_5d > 1.05 else s_vol_mom * vol_pen

        as300_bias20 = (df['as300'].iloc[i] / (as300_ma20.iloc[i] + 1e-9)) - 1.0 if pd.notna(as300_ma20.iloc[i]) else 0.0
        chinext_bias20 = (df['chinext'].iloc[i] / (chinext_ma20.iloc[i] + 1e-9)) - 1.0 if pd.notna(chinext_ma20.iloc[i]) else 0.0
        s_cn_trend = score_linear(as300_bias20, -0.05, 0.05, 15, reverse=False) + score_linear(chinext_bias20, -0.07, 0.07, 15, reverse=False)

        div_price_ratio = (div_ma60.iloc[i] / (df['div_low'].iloc[i] + 1e-9)) if pd.notna(div_ma60.iloc[i]) else 1.0
        erp_val = 4.66 * np.clip(div_price_ratio, 0.85, 1.15) - cn_bond
        s_cn_erp = score_linear(erp_val, 1.6, 3.3, 20, reverse=False)

        cny_chg10 = (df['cny'].iloc[i] / (df['cny'].iloc[i-10] + 1e-9)) - 1.0
        s_cn_fx = score_linear(cny_chg10, -0.015, 0.015, 9, reverse=True) + score_linear(df['hkd'].iloc[i], 7.76, 7.85, 6, reverse=True)
        cn_score_history.append(round(s_vol_abs + s_vol_mom + s_cn_trend + s_cn_erp + s_cn_fx, 1))

        if i == len(df) - 1:
            latest_panic_vol = is_panic_day
            latest_s_nl, latest_s_tips, latest_s_cg = round(s_nl, 1), round(s_tips, 1), round(s_cg, 1)

    df['gsmi_score'] = gsmi_history
    df['cn_score'] = cn_score_history

    effective_turnover = cn_turnover_input if cn_turnover_input > 0 else float(df['cn_turnover_series'].iloc[-1])
    latest_cn_score = float(df['cn_score'].iloc[-1])
    latest_div_ratio = (div_ma60.iloc[-1] / df['div_low'].iloc[-1]) if pd.notna(div_ma60.iloc[-1]) else 1.0
    latest_erp_bps = round((4.66 * np.clip(latest_div_ratio, 0.85, 1.15) - cn_bond) * 100, 0)

    hsi_c = df['hsi'].dropna()
    hsi_above_20 = (float(hsi_c.iloc[-1]) >= float(hsi_c.rolling(20).mean().iloc[-1])) if len(hsi_c) >= 20 else False
    hkd_last = float(df['hkd'].iloc[-1])
    tips_last = float(df['tips'].iloc[-1])
    tips_ma20_last = float(tips_ma20.iloc[-1]) if pd.notna(tips_ma20.iloc[-1]) else tips_last
    tips_easing = (tips_last < tips_ma20_last)

    if (hkd_last < 7.82) and hsi_above_20 and (tips_easing or tips_last < 2.30):
        hk_valve, hk_code = "🟢 港股顺风可配 (利率松绑+HKD脱险+站上20MA)", "GRN"
    elif (hkd_last >= 7.83) and (not hsi_above_20):
        hk_valve, hk_code = "🔴 离岸失血承压 (暂缓重仓·防尾盘盲区)", "RED"
    elif hsi_above_20:
        hk_valve, hk_code = "🟡 离岸紧箍下的反弹 (仅限观察·莫追高)", "YLW"
    else:
        hk_valve, hk_code = "⚖️ 港股磨底观望 (盯TIPS破20MA与HKD<7.82)", "NEU"

    cn_details = {
        "erp_bps": latest_erp_bps, "hk_valve": hk_valve, "hk_code": hk_code,
        "is_panic_vol": latest_panic_vol, "tips_easing": tips_easing, "tips_ma20": tips_ma20_last,
        "s_nl": latest_s_nl, "s_tips": latest_s_tips, "s_cg": latest_s_cg
    }
    return df, latest_cn_score, round(effective_turnover, 2), cn_details

def calc_volume_ecosystem_and_budget(df, eff_to_today, is_real_shock, r_l2_pct, r_l3_pct, breadth_pct=50.0, breadth_tag="预估"):
    cn_sub = df[['as300', 'chinext', 'cn_turnover_series']].copy()
    cn_sub.iloc[-1, cn_sub.columns.get_loc('cn_turnover_series')] = eff_to_today
    is_cn_day = (
        (cn_sub['as300'].diff().abs() > 1e-8) |
        (cn_sub['chinext'].diff().abs() > 1e-8) |
        (cn_sub['cn_turnover_series'].diff().abs() > 1e-8)
    )
    is_cn_day.iloc[0] = True
    is_cn_day.iloc[-1] = True
    cn_pure = cn_sub.loc[is_cn_day].copy()

    to_raw = cn_pure['cn_turnover_series'].copy()
    as300_r1 = cn_pure['as300'].pct_change().fillna(0.0)
    chinext_r1 = cn_pure['chinext'].pct_change().fillna(0.0)
    panic_mask = (as300_r1 <= -0.015) | (chinext_r1 <= -0.025)

    to_eff = to_raw.copy()
    to_eff[panic_mask] = to_eff[panic_mask] * 0.60

    to_3d_now = float(to_eff.tail(3).mean())
    hist_250 = to_eff.tail(250).dropna()
    s_abs = float(np.interp(to_3d_now, [1.15, 1.50, 2.00, 2.65], [0.0, 35.0, 70.0, 100.0]))

    is_flat_to = hist_250.nunique() < 15
    if is_flat_to:
        p_250 = s_abs
    else:
        p_250 = float((hist_250 <= to_3d_now).mean() * 100.0) if len(hist_250) > 10 else s_abs

    s_breadth = score_linear(breadth_pct, 20.0, 80.0, 100.0, reverse=False)
    eco_raw = 0.40 * s_abs + 0.30 * p_250 + 0.30 * s_breadth

    to_20d_med = float(to_raw.iloc[-21:-1].median()) if len(to_raw) > 21 else float(to_raw.median())
    to_60d_med = float(to_raw.iloc[-61:-1].median()) if len(to_raw) > 61 else float(to_raw.median())
    j_ratio = 1.0 if is_flat_to else (eff_to_today / (to_20d_med + 1e-9))

    r300_now = float(as300_r1.iloc[-1])
    rcy_now = float(chinext_r1.iloc[-1])
    r_mkt = 0.5 * r300_now + 0.5 * rcy_now

    eco_eff = eco_raw
    k_shock = 1.0
    if (j_ratio >= 1.25) and (r300_now <= -0.015 or rcy_now <= -0.025):
        k_shock = 0.65
        shock_tag, shock_code = f"🩸 恐慌放量熔断 (J={j_ratio:.2f} · ×0.65)", "PANIC"
    elif (eco_raw > 80.0) and (j_ratio >= 1.45) and (r_mkt < 0.008):
        k_shock = 0.75
        shock_tag, shock_code = f"🔥 高位天量滞涨 (J={j_ratio:.2f} · ×0.75呼气)", "CLIMAX"
    elif (eco_raw < 55.0) and (j_ratio >= 1.35) and (r_mkt >= 0.015):
        eco_eff = min(eco_raw + 20.0, 75.0)
        shock_tag, shock_code = f"🚀 底部真阳起爆 (J={j_ratio:.2f} · Eco+20加速)", "IGNITE"
    elif j_ratio <= 0.72:
        shock_tag, shock_code = f"❄️ 断崖缩量窒息 (J={j_ratio:.2f})", "FREEZE"
    else:
        shock_tag, shock_code = f"⚖️ 量能平稳演化 (J={j_ratio:.2f})", "NORM"

    is_expanding = to_3d_now >= (to_60d_med * 1.03)
    l3_r2_unlocked = (eco_raw >= 70.0) or (eco_eff >= 70.0 and to_3d_now >= 1.85 and is_expanding)

    if eco_eff > 92.0:
        eco_code, eco_label = "OH", "🔴 天量狂热倒勾区 (反向呼气)"
    elif eco_eff >= 70.0 and l3_r2_unlocked:
        eco_code = "L3"
        eco_label = "🟩 L3 增量溢出级 (解锁新Tier1)" if is_expanding else "🟩 L3 高水位但量能收敛"
    elif eco_eff >= 70.0 and not l3_r2_unlocked:
        eco_code = "L2"
        eco_label = "🚀 L2 起爆加速期 (仅加R1 · R2待L3站稳)"
    elif eco_eff >= 30.0:
        eco_code, eco_label = "L2", "🟨 L2 单核真龙级 (仅做唯一Tier1)"
    else:
        eco_code, eco_label = "L1", "🟦 L1 枯水寒冬级 (冻结新开仓)"

    r_l3_eff = max(float(r_l3_pct), float(r_l2_pct) + 1.0)
    r1_l1_lo = round(r_l2_pct * 0.42, 2)
    r1_l2_lo = round(r_l2_pct * 0.80, 2)
    r1_l2_hi = float(r_l2_pct)
    r1_l3_pk = min(round(r_l2_pct * 1.20, 2), round(r_l3_eff * 0.72, 2))
    r2_l3_pk = max(round(r_l3_eff - r1_l3_pk, 2), 0.0)
    r1_oh_lo = round(r_l2_pct * 0.83, 2)
    r2_oh_lo = round(r2_l3_pk * 0.35, 2)

    if eco_eff < 30.0:
        r1 = r1_l1_lo + (r1_l2_lo - r1_l1_lo) * (eco_eff / 30.0)
        r2 = 0.0
    elif eco_eff < 70.0:
        r1 = r1_l2_lo + (r1_l2_hi - r1_l2_lo) * ((eco_eff - 30.0) / 40.0)
        r2 = 0.0
    elif eco_eff <= 92.0:
        prog = (eco_eff - 70.0) / 22.0
        r1 = r1_l2_hi + (r1_l3_pk - r1_l2_hi) * prog
        r2 = (r2_l3_pk * prog) if l3_r2_unlocked else 0.0
    else:
        prog = min((eco_eff - 92.0) / 8.0, 1.0)
        r1 = r1_l3_pk - (r1_l3_pk - r1_oh_lo) * prog
        r2 = r2_l3_pk - (r2_l3_pk - r2_oh_lo) * prog

    k_macro = 0.5 if is_real_shock else 1.0
    r1_final = round(r1 * k_shock * k_macro, 2)
    r2_final = round(r2 * k_shock * k_macro, 2) if (shock_code != "PANIC" and not is_real_shock) else 0.0

    return {
        "to_3d": round(to_3d_now, 2),
        "s_abs": round(s_abs, 1),
        "p_250": round(p_250, 1),
        "is_flat_to": is_flat_to,
        "s_breadth": round(s_breadth, 1),
        "breadth_tag": breadth_tag,
        "eco_raw": round(eco_raw, 1),
        "eco_eff": round(eco_eff, 1),
        "j_ratio": round(j_ratio, 2),
        "k_shock": k_shock,
        "shock_tag": shock_tag,
        "shock_code": shock_code,
        "eco_code": eco_code,
        "eco_label": eco_label,
        "r1_budget": r1_final,
        "r2_budget": r2_final,
        "r_total": round(r1_final + r2_final, 2),
        "is_expanding": is_expanding
    }

def apply_table_style(df_in, color_fn, subset_cols):
    styler = df_in.style
    return styler.map(color_fn, subset=subset_cols) if hasattr(styler, "map") else styler.applymap(color_fn, subset=subset_cols)

def color_xray_cell(val):
    s = str(val)
    if any(k in s for k in ["稳健吸筹", "强势吸筹", "真阳", "水上回踩", "顺风", "量化达标", "存活完好"]):
        return 'color: #00ffcc; font-weight: bold;'
    elif any(k in s for k in ["恐慌安全区", "恐慌回踩", "冷却缩量", "冷却期缩量", "点火", "强反抽", "水下回踩", "抗跌企稳", "低位政策脉冲", "低位脉冲", "脉冲后回调", "脉冲回调", "逼近晋升"]):
        return 'color: #FFD700; font-weight: bold;'
    elif any(k in s for k in ["过热", "砸盘", "急杀", "天花板", "冷却期", "动量衰减", "逆势抗跌", "颈线", "反抽20MA", "同源", "⚠️"]):
        return 'color: #FF8C00; font-weight: bold;'
    elif any(k in s for k in ["失血", "出逃", "派发", "锁定", "转弱警戒", "跌破20MA"]):
        return 'color: #FF3131; font-weight: bold;'
    return 'color: #ccc;'

# ==============================================================================
# 7. 主程序执行 (合并全市场一次性并发扫描，消除口径跳变)
# ==============================================================================
try:
    with st.spinner("⚡ 正在并发同步全球宏观、本土活水与全行业探头 (<5秒)..."):
        df_raw, report, sofr_meta = fetch_and_sync_data(fred_key)
        q_map_live, iopv_map_live = fetch_all_realtime_quotes()

    if df_raw.empty:
        st.error("🚨 核心数据链路断裂，请检查 FRED API Key 或网络连接。")
        st.stop()

    df, cn_score, eff_turnover, cn_details = calculate_dual_scores(df_raw, fms_cash, cn_turnover_manual, cn_10y_bond)
    latest = df.iloc[-1]
    prev_cn_score = float(df['cn_score'].iloc[-2]) if len(df) > 2 and pd.notna(df['cn_score'].iloc[-2]) else cn_score
    cn_score_delta = cn_score - prev_cn_score

    latest_date = df.index[-1].strftime('%Y.%m.%d')
    us_gsmi = float(latest['gsmi_score'])
    sofr_val = sofr_meta["raw_val"]
    sofr_dt_str = sofr_meta["raw_date"].strftime('%m-%d') if sofr_meta["raw_date"] is not None else "未知"
    sofr_me_flag = sofr_meta["is_month_end"]
    sofr_label = f"{sofr_dt_str}{'月末' if sofr_me_flag else ''}"

    vix_val = float(latest.get('vix', 18.0))
    move_val = float(latest.get('move', 95.0))
    spread_val = float(latest.get('spread', 350.0))

    is_real_shock = (
        (vix_val >= 32.0) or
        (sofr_val >= 15.0) or
        (sofr_val >= 8.0 and (vix_val >= 25.0 or move_val >= 110.0 or spread_val >= 480.0)) or
        (sofr_val >= 5.0 and (vix_val >= 28.0 or move_val >= 115.0))
    )
    is_pipe_friction = (not is_real_shock) and (sofr_val >= 5.0)

    base_as300 = df['as300'].ffill().dropna()
    t1_cfg = ACTIVE_TIER1[0]

    # 一次性合并并发拉取：全行业探头 + 现役/候补池
    all_scan_tickers = tuple(dict.fromkeys(
        list(SECTOR_MAP.values()) + [t1_cfg["ticker"]] + [c["ticker"] for c in TIER1_CANDIDATES]
    ))
    core_raw_dict = fetch_tickers_parallel(all_scan_tickers, days=260)

    t1_df_raw, t1_src = core_raw_dict.get(t1_cfg["ticker"], (pd.DataFrame(), "FAIL"))
    t1_res = analyze_etf_from_df(
        t1_cfg["ticker"], t1_df_raw, t1_src, base_as300, q_map_live,
        iopv_map=iopv_map_live, ma_period=200, is_active_t1=True
    )

    cand_pre_map = {}
    for c_item in TIER1_CANDIDATES:
        c_df_r, c_src_r = core_raw_dict.get(c_item["ticker"], (pd.DataFrame(), "FAIL"))
        cr_pre = analyze_etf_from_df(c_item["ticker"], c_df_r, c_src_r, base_as300, q_map_live, iopv_map=iopv_map_live, ma_period=200)
        if cr_pre:
            cand_pre_map[c_item["ticker"]] = cr_pre

    def run_all_probes_scan(base_series_in, preloaded_raw=None):
        raw_map = preloaded_raw if preloaded_raw is not None else fetch_tickers_parallel(tuple(SECTOR_MAP.values()), days=260)
        recs, rows = [], []
        for s_name, ticker in SECTOR_MAP.items():
            df_t, src_t = raw_map.get(ticker, (pd.DataFrame(), "FAIL"))
            r = analyze_etf_from_df(
                ticker, df_t, src_t, base_series_in, q_map_live,
                iopv_map=iopv_map_live, ma_period=200, is_active_t1=(ticker == t1_cfg["ticker"])
            )
            if r is None:
                rows.append({
                    "行业板块": s_name, "代码": ticker, "数据": "❌", "今日涨跌": "-",
                    "二维资金状态": "❌ 数据不足", "微观量价照妖镜": "-",
                    "RS 20日": -999.0, "RS 5日": "-", "10MA / 50MA": "-", "智能VR": "-"
                })
            else:
                r["sector_name"] = s_name
                recs.append(r)
                vr_disp = f"{r['vr']:.2f}*" if r['is_extrap'] else f"{r['vr']:.2f}"
                ret_disp = f"{r['ret_1d']*100:+.2f}% (折溢价⚠️)" if r["is_distorted"] else f"{r['ret_1d']*100:+.2f}%"
                rows.append({
                    "行业板块": s_name, "代码": ticker, "数据": r["fresh_tag"],
                    "今日涨跌": ret_disp,
                    "二维资金状态": r["fund_state"],
                    "微观量价照妖镜": r["micro_mirror"],
                    "RS 20日": r["rs_20d"], "RS 5日": f"{r['rs_5d']*100:+.1f}%",
                    "10MA / 50MA": f"{r['bias_10']*100:+.1f}% / {r['bias_50']*100:+.1f}%",
                    "智能VR": vr_disp
                })
        res_df = pd.DataFrame(rows)
        res_df['sort_key'] = pd.to_numeric(res_df['RS 20日'], errors='coerce').fillna(-999.0)
        res_df = res_df.sort_values(by="sort_key", ascending=False).drop(columns=['sort_key'])
        res_df['RS 20日'] = res_df['RS 20日'].apply(lambda x: f"{x*100:+.1f}%" if isinstance(x, float) and x != -999.0 else "-")
        return recs, res_df

    if "xray_cn_records" not in st.session_state:
        recs_boot, res_df_boot = run_all_probes_scan(base_as300, preloaded_raw=core_raw_dict)
        st.session_state["xray_cn_records"] = recs_boot
        if "xray_records" not in st.session_state:
            st.session_state["xray_records"] = recs_boot
            st.session_state["xray_df"] = res_df_boot

    cn_recs_all = [r for r in st.session_state["xray_cn_records"] if r["ticker"] not in US_BENCHMARK_TICKERS]
    n_cn_probes = max(len(cn_recs_all), 1)
    n_abv_exact = sum(1 for r in cn_recs_all if r["bias_20"] >= 0)
    exact_breadth_pct = (n_abv_exact / n_cn_probes) * 100.0
    exact_breadth_tag = f"{n_abv_exact}/{len(cn_recs_all)}"

    eco = calc_volume_ecosystem_and_budget(
        df, eff_turnover, is_real_shock, r_max_l2, r_max_l3,
        breadth_pct=exact_breadth_pct, breadth_tag=exact_breadth_tag
    )

    t1_atr3 = t1_res["atr3_pct"] if t1_res else 0.115
    t1_dd20 = t1_res["dd_20"] if t1_res else 0.0
    t1_target_w = min((eco["r1_budget"] / 100.0) / t1_atr3 * 100.0, 60.0)
    t2_ref_w = min((eco["r2_budget"] / 100.0) / 0.115 * 100.0, max(80.0 - t1_target_w, 0.0)) if eco["r2_budget"] > 0 else 0.0
    cash_floor_w = max(100.0 - t1_target_w - t2_ref_w, 20.0)

    if t1_res:
        if t1_res["today_dist"]:
            t1_alive_tag = "⚠️ 放量派发警戒 (禁接第一刀/守20MA)"
        elif t1_res["is_panic_pit"]:
            t1_alive_tag = "🎯 恐慌安全区 (验明非证伪→15%左弹)"
        elif t1_res["bias_20"] < -0.025:
            t1_alive_tag = "⚠️ 跌破20MA警戒 (核查逻辑证伪)"
        elif t1_res["bias_50"] >= 0:
            t1_alive_tag = "✅ 存活完好 (站稳50MA)"
        else:
            t1_alive_tag = "🟡 水下修复中"
    else:
        t1_alive_tag = "-"

    if is_real_shock:
        banner_icon, banner_zone, zone_code = "🚨", "海外流动性休克警报 (跨市场共振熔断)", "SHOCK"
        banner_action = f"SOFR({sofr_val:+.1f}bps)与波动率(VIX {vix_val:.1f}/MOVE {move_val:.1f})共振休克！系统基准预算减半，审慎评估右侧风险。"
        border_col = "#FF3131"
    elif is_pipe_friction:
        banner_icon, banner_zone, zone_code = "🟠", f"美元管网高压 ({sofr_label}) · 生态 {eco['eco_code']}", "PIPE"
        banner_action = f"SOFR({sofr_val:+.1f}bps)偏紧但VIX({vix_val:.1f})未恐慌（非系统性休克）。本土水温：{eco['eco_label']}。"
        border_col = "#FF8C00"
    elif eco["eco_code"] == "OH":
        banner_icon, banner_zone, zone_code = "🔴", "天量狂热倒勾区 (反身性主动呼气)", "OVERHEAT"
        banner_action = f"综合生态分突破92极值(Eco={eco['eco_eff']:.0f})，倒勾函数收缩基准预算至 {eco['r_total']:.1f}%，提示逢高分批落袋超配筹码。"
        border_col = "#FF3131"
    elif eco["eco_code"] == "L3":
        banner_icon, banner_zone, zone_code = "🟢", "L3 增量溢出区 (允许双正交 Tier 1 共振)", "L3"
        banner_action = f"三维生态分站稳 L3 (Eco={eco['eco_eff']:.0f})。{t1_cfg['name']} 数学基准 ~{t1_target_w:.0f}%（单核硬顶 60%），解锁新Tier1基准 R2={eco['r2_budget']:.1f}%（须验真产业质变）。"
        border_col = "#00ffcc"
    elif eco["eco_code"] == "L2":
        banner_icon, banner_zone, zone_code = "🟡", "L2 单核真龙区 (唯一现役 Tier 1 + 现金)", "L2"
        banner_action = f"三维生态分处于 L2 单核期 (Eco={eco['eco_eff']:.0f})。唯一正兵 {t1_cfg['name']} 数学基准仓 Base ~{t1_target_w:.0f}%（单核凯利硬顶 60%，个人偏移量由你自主掌控），候补池维持 0%。"
        border_col = "#FFD700"
    else:
        banner_icon, banner_zone, zone_code = "❄️", "L1 枯水寒冬区 (冻结新开仓 · 现金为王)", "L1"
        banner_action = f"三维生态分跌破30(Eco={eco['eco_eff']:.0f})！冻结新开仓，{t1_cfg['name']} 数学基准收缩至 ~{t1_target_w:.0f}%，高度警惕系统性泥沙俱下。"
        border_col = "#ff6b6b"

    status_placeholder.markdown(f"""
    <div style='padding: 12px 18px; border-radius: 6px; border-left: 6px solid {border_col}; border-top: 1px solid #333; border-right: 1px solid #333; border-bottom: 1px solid #333; background-color: #161922; margin-bottom: 12px;'>
        <div style='display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap;'>
            <h4 style='margin:0; color: #fff;'>{banner_icon} {latest_date} 上帝视角：{banner_zone}</h4>
            <span style='color: #00ffcc; font-weight: bold; font-size: 15px;'>
                🌊 活水: {cn_score:.1f} ({cn_score_delta:+.1f}) &nbsp;|&nbsp; 🏛️ 生态分 Eco: {eco['eco_eff']:.0f} (J={eco['j_ratio']:.2f}) &nbsp;|&nbsp; 🌎 GSMI: {us_gsmi:.1f}
            </span>
        </div>
        <p style='margin: 6px 0 0 0; font-size: 14px; color: #ccc;'>📐 <strong>客观水位与数学标尺：</strong>{banner_action}</p>
    </div>
    """, unsafe_allow_html=True)

    # ==============================================================================
    # 8. 辅助函数：两池晋升体检与战报导出 (纯本土21行业排名，不受美股干扰)
    # ==============================================================================
    def evaluate_candidates_pool(rec_map_in, rs_rank_map, eco_obj, t1_w_cur):
        t1_close = t1_res["df"]["Close"] if t1_res else None
        n_total_probes = max(len(rs_rank_map), n_cn_probes)
        cand_rows, cand_compact = [], []
        for c in TIER1_CANDIDATES:
            tkr = c["ticker"]
            r = rec_map_in.get(tkr) or cand_pre_map.get(tkr)
            if not r:
                continue
            corr_t1 = np.nan
            if t1_close is not None:
                c_pair = pd.DataFrame({"T1": t1_close, "C": r["df"]["Close"]}).ffill().dropna()
                if len(c_pair) > 25:
                    corr_t1 = float(c_pair.pct_change().dropna().tail(60).corr().iloc[0, 1])
            rank_s = f"#{rs_rank_map[tkr]}/{n_total_probes}" if tkr in rs_rank_map else "-"
            in_top5 = (tkr in rs_rank_map and rs_rank_map[tkr] <= 5) or (r["rs_20d"] > 0.05)

            is_same_origin = pd.notna(corr_t1) and corr_t1 >= 0.70
            is_event_spec = (c["role"] == "EVENT_SPEC")
            atr3_p = r["atr3_pct"] * 100.0

            if is_event_spec:
                spec_w = min((1.0 / atr3_p) * 100.0, 10.0) if eco_obj["eco_code"] == "L3" else 0.0
                if eco_obj["eco_code"] == "L3" and r["vr"] >= 1.35 and r["ret_1d"] > 0.015:
                    promo_s, p_code = f"⚡ L3奇兵点火 (限≤{spec_w:.0f}%)", "SPEC_ON"
                elif eco_obj["eco_code"] != "L3":
                    promo_s, p_code = "🔒 未达L3水温·奇兵锁定(0%)", "LOCK"
                else:
                    promo_s, p_code = f"⏳ L3待放量点火 (预估≤{spec_w:.0f}%)", "WAIT"
            else:
                pass_50 = r["bias_50"] >= 0
                pass_rs = in_top5 and (r["rs_20d"] > 0.03) and (r["rs_5d"] > 0)
                pass_orth = (not is_same_origin)
                score_cnt = int(pass_50) + int(pass_rs) + int(pass_orth)

                theo_w = min((eco_obj["r2_budget"] / atr3_p) * 100.0, max(80.0 - t1_w_cur, 0.0)) if eco_obj["r2_budget"] > 0 else 0.0
                if eco_obj["eco_code"] in ("L1", "L2"):
                    if pass_50 and pass_rs: promo_s, p_code = "🔒 达标但生态在L1/L2 (0%)", "WAIT_L3"
                    elif score_cnt >= 2: promo_s, p_code = "⏳ 逼近晋升线 (生态锁定0%)", "NEAR"
                    else: promo_s, p_code = "🔒 候补观察锁定 (0%)", "LOCK"
                else:
                    if pass_50 and pass_rs and pass_orth: promo_s, p_code = f"🏆 量化达标·待验产业 (~{theo_w:.0f}%)", "PROMO"
                    elif pass_50 and pass_rs and is_same_origin: promo_s, p_code = "⚠️ 同源高相关·仅可替换不可扩仓", "SAME_ORG"
                    elif score_cnt >= 2: promo_s, p_code = "⏳ 逼近晋升线 (差1项)", "NEAR"
                    else: promo_s, p_code = "🔒 尚未满足晋升考卷 (0%)", "LOCK"

            corr_disp = f"{corr_t1:.2f}" if pd.notna(corr_t1) else "-"
            cand_rows.append({
                "候补标的": f"{c['name']} ({tkr.split('.')[0]})",
                "定位": "⚡纯奇兵" if is_event_spec else "🔭候补T1",
                "场内 / 权重估": f"{r['ret_1d']*100:+.1f}% / {r['basket_short']}",
                "RS20 (排名)": f"{r['rs_20d']*100:+.1f}% ({rank_s})",
                "10MA / 50MA": f"{r['bias_10']*100:+.1f}% / {r['bias_50']*100:+.1f}%",
                "20日回撤": f"{r['dd_20']*100:+.1f}%",
                "3ATR下": f"{atr3_p:.1f}%",
                "与主T1相关": corr_disp,
                "晋升体检状态": promo_s,
                "入选原因与触发/证伪逻辑": c["reason"] + " | " + c["trigger_exit"]
            })
            est_s = f"{r['basket_est_pct']:+.2f}" if r["basket_est_pct"] is not None else "-"
            cand_compact.append(
                f"C,{tkr.split('.')[0]},{r['ret_1d']*100:+.2f},{est_s},{r['rs_20d']*100:+.1f},{r['rs_5d']*100:+.1f},{r['bias_10']*100:+.1f},{r['bias_20']*100:+.1f},{r['bias_50']*100:+.1f},{r['dd_20']*100:+.1f},{r['vr']:.2f},{atr3_p:.1f},{corr_disp},{r['st_code']},{p_code},{r['compact_top4']}"
            )
        return cand_rows, cand_compact

    def build_brief_payload(mode_str):
        recs_cn_all = st.session_state.get("xray_cn_records", [])
        cn_only = [r for r in recs_cn_all if r["ticker"] not in US_BENCHMARK_TICKERS]
        cn_sorted = sorted(cn_only, key=lambda x: x["rs_20d"], reverse=True)
        all_sorted = sorted(recs_cn_all, key=lambda x: x["rs_20d"], reverse=True)

        rs_rank_map = {r["ticker"]: idx + 1 for idx, r in enumerate(cn_sorted)}
        rec_map = {r["ticker"]: r for r in recs_cn_all}

        z_exact = "SHOCK" if is_real_shock else ("PIPE" if is_pipe_friction else eco["eco_code"])
        top5, bot3 = cn_sorted[:5], all_sorted[-3:]
        sweet_spots = [r for r in cn_sorted if any(k in r["micro_mirror"] for k in ["水上回踩", "真阳起跑", "恐慌回踩", "冷却期缩量"])]
        warnings = [r for r in all_sorted if any(k in r["micro_mirror"] for k in ["过热", "脉冲", "派发", "冷却期", "反抽20MA"])]
        cand_rows_ex, cand_compact = evaluate_candidates_pool(rec_map, rs_rank_map, eco, t1_target_w)

        if "AI 极简协议版" in mode_str:
            tips_dir = "<20M" if cn_details["tips_easing"] else ">20M"
            panic_flag = "!PANIC" if cn_details["is_panic_vol"] else ""
            flat_flag = "!FLAT" if eco["is_flat_to"] else ""
            lines = [
                f"#GSMI3.2.3 {bj_now_global.strftime('%y%m%d-%H%M')} [{z_exact}]",
                f"M:CN={cn_score:.1f}({cn_score_delta:+.1f}),TO={eff_turnover:.2f}{panic_flag},TO3={eco['to_3d']:.2f}{flat_flag},CNY={latest.get('cny',0):.4f},ERP={cn_details['erp_bps']:.0f}|US={us_gsmi:.1f},NL={latest['nl']:.2f},TIPS={latest['tips']:.2f}({tips_dir}),DXY={latest['dxy']:.2f},HKD={latest['hkd']:.4f},SOFR={sofr_val:+.1f}({sofr_label}),VIX={vix_val:.1f},MV={move_val:.1f},HY={spread_val:.0f},FMS={fms_cash:.1f}|HK={cn_details['hk_code']}",
                f"ECO:{eco['eco_code']}(Score={eco['eco_eff']:.0f}:Abs={eco['s_abs']:.0f}/P250={eco['p_250']:.0f}/W={exact_breadth_tag},J={eco['j_ratio']:.2f}:{eco['shock_code']})|BUD:R1={eco['r1_budget']:.1f}%,R2={eco['r2_budget']:.1f}%|REF:BaseT1={t1_target_w:.0f}%(Cap60%),T2={t2_ref_w:.0f}%,CASH={cash_floor_w:.0f}%",
                "#POOL:role,tkr,1d,est,r20,r5,b10,b20,b50,dd20,vr,atr3d,corr,st,promo,top4"
            ]
            pool_set = set()
            if t1_res:
                t1_tkr = t1_cfg["ticker"]
                pool_set.add(t1_tkr)
                est_s = f"{t1_res['basket_est_pct']:+.2f}" if t1_res["basket_est_pct"] is not None else "-"
                alive_c = "PIT" if t1_res["is_panic_pit"] else ("ALIVE" if "存活" in t1_alive_tag else "WARN")
                lines.append(
                    f"T1,{t1_tkr.split('.')[0]},{t1_res['ret_1d']*100:+.2f},{est_s},{t1_res['rs_20d']*100:+.1f},{t1_res['rs_5d']*100:+.1f},{t1_res['bias_10']*100:+.1f},{t1_res['bias_20']*100:+.1f},{t1_res['bias_50']*100:+.1f},{t1_res['dd_20']*100:+.1f},{t1_res['vr']:.2f},{t1_res['atr3_pct']*100:.1f},1.00,{t1_res['st_code']},{alive_c},{t1_res['compact_top4']}"
                )
            for c in TIER1_CANDIDATES:
                pool_set.add(c["ticker"])
            lines.extend(cand_compact)

            lines.append("#X:g,tkr,1d,est,r20,r5,b10,b50,vr,st")
            seen_x = set(pool_set)
            for grp_tag, grp_list in [("T", top5), ("S", sweet_spots), ("A", warnings[:6]), ("B", bot3)]:
                for r in grp_list:
                    if r["ticker"] in seen_x:
                        continue
                    seen_x.add(r["ticker"])
                    est_s = f"{r['basket_est_pct']:+.1f}" if r["basket_est_pct"] is not None else "-"
                    lines.append(
                        f"{grp_tag},{r['ticker'].split('.')[0]},{r['ret_1d']*100:+.2f},{est_s},{r['rs_20d']*100:+.1f},{r['rs_5d']*100:+.1f},{r['bias_10']*100:+.1f},{r['bias_50']*100:+.1f},{r['vr']:.2f},{r['st_code']}"
                    )
            return "\n".join(lines), "text"
        else:
            panic_txt = " [⚠️暴跌放量已折损]" if cn_details["is_panic_vol"] else ""
            tips_txt = "🟢破20MA松绑" if cn_details["tips_easing"] else "🔴站20MA高压"
            lines = [
                f"### 🏹 GSMI v3.2.3 尾盘作战简报 ({bj_now_global.strftime('%Y-%m-%d %H:%M')} 北京时间)",
                f"- **上帝视角生态**: `{eco['eco_label']}` | 三维生态分 `Eco={eco['eco_eff']:.0f}` (绝对量`{eco['s_abs']:.0f}`/分位`{eco['p_250']:.0f}`/国内宽度`{exact_breadth_tag}`) | 突变 `{eco['shock_tag']}`",
                f"- **数学标尺参考**: 预算 `R1={eco['r1_budget']:.1f}% / R2={eco['r2_budget']:.1f}%` → **现役T1基准 `Base {t1_target_w:.0f}%` (单核硬顶 60%) / 新T1额度 `{t2_ref_w:.0f}%` / 基准现金 `{cash_floor_w:.0f}%`** *(偏移量由个人自主决策)*",
                f"- **本土双核**: 活水 `{cn_score:.1f}` ({cn_score_delta:+.1f}) | 成交 `{eff_turnover:.2f}万亿` (3日均 `{eco['to_3d']:.2f}T`){panic_txt} | CNY `{latest.get('cny',0):.4f}` | ERP `+{cn_details['erp_bps']:.0f}bps`",
                f"- **全球底盘**: GSMI `{us_gsmi:.1f}` | NL `{latest['nl']:.2f}T` | 10Y TIPS `{latest['tips']:.2f}%` ({tips_txt}) | DXY `{latest['dxy']:.2f}` | HKD `{latest['hkd']:.4f}` | SOFR `{sofr_val:+.1f}bps ({sofr_label})` | VIX `{vix_val:.1f}` | HY `{spread_val:.0f}`",
                f"- **港股阀门**: {cn_details['hk_valve']}",
                "\n**1. 现役正兵 (Active Tier 1)**"
            ]
            if t1_res:
                lines.append(f"- `{t1_cfg['ticker']}` {t1_cfg['name']} ({t1_alive_tag}) | 场内 `{t1_res['ret_1d']*100:+.2f}%` | {t1_res['basket_detail']} | RS20 `{t1_res['rs_20d']*100:+.1f}%` | 10/20/50MA `{t1_res['bias_10']*100:+.1f}% / {t1_res['bias_20']*100:+.1f}% / {t1_res['bias_50']*100:+.1f}%` | 20日回撤 `{t1_res['dd_20']*100:+.1f}%` | {t1_res['micro_mirror']}")
            lines.append("\n**2. 候补观察池 (Tier 1 Candidates · 仅晋升或L3解锁)**")
            for cr in cand_rows_ex:
                lines.append(f"- {cr['候补标的']} [{cr['定位']}] | {cr['场内 / 权重估']} | RS20 `{cr['RS20 (排名)']}` | 10/50MA `{cr['10MA / 50MA']}` | 回撤 `{cr['20日回撤']}` | 相关 `{cr['与主T1相关']}` | **{cr['晋升体检状态']}**")
            lines.append("\n**3. 行业探头领涨 Top 5 & 垫底 Bottom 3**")
            for r in top5:
                lines.append(f"- [Top] `{r['ticker']}` {r['sector_name'].split(' ')[1]} | `{r['ret_1d']*100:+.2f}%` | RS20 `{r['rs_20d']*100:+.1f}%` | 10/50MA `{r['bias_10']*100:+.1f}%/{r['bias_50']*100:+.1f}%` | VR `{r['vr']:.2f}` | {r['micro_mirror']}")
            for r in bot3:
                lines.append(f"- [Bot] `{r['ticker']}` {r['sector_name'].split(' ')[1]} | RS20 `{r['rs_20d']*100:+.1f}%` / RS5 `{r['rs_5d']*100:+.1f}%` | {r['fund_state']}")
            return "\n".join(lines), "markdown"

    # ==============================================================================
    # 9. 顶部全局快捷区：数据源审计 & 战报双模式导出
    # ==============================================================================
    c_top1, c_top2 = st.columns([1.0, 2.0])
    with c_top1:
        with st.expander("🛠️ 底层数据源健康审计", expanded=False):
            cols = st.columns(3)
            for i, (name, status) in enumerate(report.items()):
                cols[i % 3].write(f"{name}: {status}")
    with c_top2:
        with st.expander("📋 一键生成《14:30 尾盘战报》(支持 AI 极简省流版 / 人类版)", expanded=False):
            export_mode = st.radio(
                "选择导出协议：",
                ["⚡ AI 极简协议版 (省75% Token·推荐发AI)", "📖 人类阅读版 (Markdown)"],
                horizontal=True
            )
            if st.button("🚀 生成今日战报", use_container_width=True):
                txt, lang = build_brief_payload(export_mode)
                st.session_state["ai_brief_text"] = txt
                st.session_state["ai_brief_lang"] = lang
            if "ai_brief_text" in st.session_state:
                st.code(st.session_state["ai_brief_text"], language=st.session_state.get("ai_brief_lang", "text"))

    # ==============================================================================
    # 10. 五大作战室
    # ==============================================================================
    tabs = st.tabs([
        "🌊 1. 宏观总闸与上帝视角",
        "🔭 2. 行业 ETF 全息 X光",
        "🎯 3. 猎杀雷达与候补晋升",
        "⚖️ 4. 双雄对决与正交沙盘",
        "📜 5. 投资宪法与AI交接"
    ])

    # ------------------------------------------------------------------------------
    # TAB 1: 宏观总闸与上帝视角 PD 驾驶舱
    # ------------------------------------------------------------------------------
    with tabs[0]:
        st.markdown("##### 🏛️ 上帝视角：三维生态评分与数学标尺驾驶舱 (v3.2.3)")
        ec1, ec2, ec3, ec4 = st.columns(4)
        with ec1:
            flat_note = " ⚠️平直兜底" if eco["is_flat_to"] else ""
            st.markdown(f"<div class='eco-box'><div class='card-title'>📊 三维生态分 Eco={eco['eco_eff']:.0f} (3日均 {eco['to_3d']:.2f}T){flat_note}</div><div class='card-val' style='font-size:17px;'>{eco['eco_label']}</div><div class='card-sub'>绝对量:{eco['s_abs']:.0f} | 250分位:{eco['p_250']:.0f} | 国内宽度:{eco['breadth_tag']}</div></div>", unsafe_allow_html=True)
        with ec2:
            st.markdown(f"<div class='eco-box'><div class='card-title'>⚡ 微分突变监测 (J = 今日/20日中位)</div><div class='card-val' style='font-size:17px;'>{eco['shock_tag']}</div><div class='card-sub'>乘数 K_shock={eco['k_shock']:.2f} | 总预算 R={eco['r_total']:.1f}%</div></div>", unsafe_allow_html=True)
        with ec3:
            st.markdown(f"<div class='eco-box'><div class='card-title'>⚔️ 现役 Tier 1 ({t1_cfg['name']}) 数学标尺</div><div class='card-val' style='color:#00ffcc;'>基准 Base {t1_target_w:.0f}% <span style='font-size:14px;color:#aaa;'>(硬顶 60%)</span></div><div class='card-sub'>3ATR下:{t1_atr3*100:.1f}% · 20日回撤:{t1_dd20*100:+.1f}% | {t1_alive_tag}</div></div>", unsafe_allow_html=True)
        with ec4:
            t2_disp = f"解锁 ~{t2_ref_w:.0f}% (R2={eco['r2_budget']:.1f}%)" if eco["r2_budget"] > 0 else "🔒 候补锁定 0%"
            st.markdown(f"<div class='eco-box'><div class='card-title'>🛡️ 新 Tier 1 扩容权限 & 基准现金</div><div class='card-val' style='font-size:17px;'>{t2_disp}</div><div class='card-sub'>💧 基准现金预留：<b>{cash_floor_w:.0f}%</b> (个人偏移量自主掌控)</div></div>", unsafe_allow_html=True)

        nl_ma_last = float(df['nl'].rolling(20).mean().iloc[-1])
        st.markdown("##### 🌐 第一轨：美元水源、重力与系统血压")
        r1c1, r1c2, r1c3, r1c4 = st.columns(4)
        with r1c1:
            nl_dir = "🟢 扩张 (>20MA)" if latest['nl'] > nl_ma_last else "🔴 收缩 (<20MA)"
            st.markdown(f"<div class='card-box'><div class='card-title'>💧 美联储净流动性 (NL)</div><div class='card-val'>{latest['nl']:.2f} 万亿USD</div><div class='card-sub'>{nl_dir} | 平滑得分: {cn_details['s_nl']}/25</div></div>", unsafe_allow_html=True)
        with r1c2:
            tips_dir_s = "🟢 破20MA松绑" if cn_details["tips_easing"] else "🔴 站20MA高压"
            st.markdown(f"<div class='card-box'><div class='card-title'>🪐 10Y TIPS (20MA: {cn_details['tips_ma20']:.2f}%)</div><div class='card-val'>{latest['tips']:.2f}%</div><div class='card-sub'>{tips_dir_s} | 得分: {cn_details['s_tips']}/20</div></div>", unsafe_allow_html=True)
        with r1c3:
            hkd_status = "🟢 港股吸金" if latest['hkd'] < 7.80 else ("🔴 离岸失血" if latest['hkd'] >= 7.82 else "🟡 偏紧")
            st.markdown(f"<div class='card-box'><div class='card-title'>💵 美元 (DXY) & 港元阀门</div><div class='card-val'>{latest['dxy']:.2f} <span style='font-size:15px;color:#aaa;'>/ HKD {latest['hkd']:.4f}</span></div><div class='card-sub'>{hkd_status} | 信用利差: {spread_val:.0f}bps</div></div>", unsafe_allow_html=True)
        with r1c4:
            if is_real_shock: bp_str = f"🚨 跨市场共振休克 ({sofr_label})"
            elif is_pipe_friction: bp_str = f"🟠 管网高压·未恐慌 ({sofr_label})"
            elif sofr_val > 0: bp_str = f"🟡 温和正压 ({sofr_label})"
            else: bp_str = f"🟢 负压安全 ({sofr_label})"
            st.markdown(f"<div class='card-box'><div class='card-title'>🩸 系统血压 (SOFR-IORB)</div><div class='card-val'>{sofr_val:+.1f} bps</div><div class='card-sub'>{bp_str} | VIX {vix_val:.1f} / MOVE {move_val:.1f}</div></div>", unsafe_allow_html=True)

        st.markdown("##### 🏮 第二轨：本土活水、在岸汇率与港股松绑开关")
        r2c1, r2c2, r2c3, r2c4 = st.columns(4)
        with r2c1:
            if cn_details["is_panic_vol"]: vol_tag = "⚠️ 恐慌暴跌放量(已折损)"
            else: vol_tag = "🔥 L3溢出水位" if eco["eco_code"] in ("L3", "OH") else ("⚖️ L2存量单核" if eco["eco_code"] == "L2" else "❄️ L1枯水")
            cny_val = float(latest.get('cny', 6.70))
            mode_tag = "手动" if cn_turnover_manual > 0 else report.get("CN_Turnover", "U型折算").replace("✅", "").strip("()")
            st.markdown(f"<div class='card-box'><div class='card-title'>🌊 A股成交({mode_tag}) & 在岸CNY</div><div class='card-val'>{eff_turnover:.2f}万亿 <span style='font-size:15px;color:#00ffcc;'>| {cny_val:.4f}</span></div><div class='card-sub'>{vol_tag} | ERP: +{cn_details['erp_bps']:.0f}bps</div></div>", unsafe_allow_html=True)
        with r2c2:
            hsi_val = float(latest.get('hsi', 0))
            st.markdown(f"<div class='card-box'><div class='card-title'>🇭🇰 港股松绑阀门 (恒指 {hsi_val:,.0f})</div><div class='card-val' style='font-size:15px;margin-top:4px;'>{cn_details['hk_valve']}</div><div class='card-sub'>绿灯：TIPS&lt;20MA + HKD&lt;7.82 + 恒指&gt;20MA</div></div>", unsafe_allow_html=True)
        with r2c3:
            cg_ma = float(df['cg_ratio'].rolling(200).mean().iloc[-1])
            cg_str = "🟢 站上200MA (实体复苏)" if latest['cg_ratio'] > cg_ma else "🟡 低于200MA (减速防御)"
            st.markdown(f"<div class='card-box'><div class='card-title'>🪙 铜金比 (实体防线)</div><div class='card-val'>{latest['cg_ratio']:.4f}</div><div class='card-sub'>{cg_str} | 平滑得分: {cn_details['s_cg']}/15</div></div>", unsafe_allow_html=True)
        with r2c4:
            yc_val = float(latest.get('yield_curve', 0))
            fms_str = "🔴 极度拥挤(≤4.0%卖出)" if fms_cash <= 4.0 else ("🟢 现金充裕" if fms_cash >= 4.5 else "⚖️ 中性")
            st.markdown(f"<div class='card-box'><div class='card-title'>🗳️ FMS 现金(26.12) & 美债 2s10s</div><div class='card-val'>{fms_cash:.1f}% <span style='font-size:15px;color:#aaa;'>| 2s10s {yc_val:+.2f}%</span></div><div class='card-sub'>{fms_str}</div></div>", unsafe_allow_html=True)

        with st.expander("🧩 辅助宏观气象 (BTC 28日投机情绪 & TGA 财政日历)", expanded=False):
            t_msg, t_gap, _ = get_tga_forecast(float(latest['tga']) / 1000.0, tga_target)
            st.write(f"⚡ **BTC 28日上涨天数**：`{sofr_meta.get('btc_pos_days', 14)}/28天` | 🏦 **TGA 当前余额**：`${float(latest['tga'])/1000:.0f}B`（距季末目标 `${tga_target}B` 差 `{t_gap:+.0f}B`，周期判断：{t_msg}）")

        st.markdown("---")
        chart_choice = st.radio(
            "📈 深度历史监控视图：",
            [
                "1. 📊 双核历史轨迹：本土活水 vs 全球 GSMI & 沪深300",
                "2. 💧 美联储净流动性 (NL) vs 10Y TIPS (含20MA拐点线)",
                "3. 🩸 系统血压 (SOFR-IORB) 心电图与 90天正压记录",
                "4. 🏛️ 债市熊陡压差 (2s10s) 与 VIX/MOVE 双核波动率",
                "5. 🪙 法币脱钩显影 (黄金 vs TIPS) & 铜金比 200MA"
            ],
            horizontal=True
        )

        if "1." in chart_choice:
            df_v = df.tail(180).dropna(subset=['gsmi_score', 'cn_score', 'as300'])
            fig_v = go.Figure()
            fig_v.add_trace(go.Scatter(x=df_v.index, y=df_v['cn_score'], name="🌊 本土活水总分 (左轴)", line=dict(color='#00ffcc', width=3)))
            fig_v.add_trace(go.Scatter(x=df_v.index, y=df_v['gsmi_score'], name="🌎 全球美元 GSMI (左轴)", line=dict(color='#aaa', width=1.5, dash='dot')))
            fig_v.add_trace(go.Scatter(x=df_v.index, y=(df_v['as300']/df_v['as300'].iloc[0])*100, name="沪深300 (归一化, 右轴)", line=dict(color='#FFD700', width=2.5), yaxis="y2"))
            fig_v.update_layout(height=360, template="plotly_dark", yaxis=dict(title="评分 (0-100)"), yaxis2=dict(overlaying="y", side="right", showgrid=False, title="沪深300归一化"), legend=dict(orientation="h", y=1.08, x=0), margin=dict(l=10, r=10, t=35, b=10))
            st.plotly_chart(fig_v, use_container_width=True)
        elif "2." in chart_choice:
            valid_df = df[df['nl'] > 1.0].copy()
            if not valid_df.empty:
                fig_nl = go.Figure()
                fig_nl.add_trace(go.Scatter(x=valid_df.index, y=valid_df['nl'], name="净流动性 NL (万亿USD)", line=dict(color='#00ffcc', width=3)))
                fig_nl.add_trace(go.Scatter(x=valid_df.index, y=valid_df['tips'], name="10Y TIPS (%)", line=dict(color='#FF3131', width=2), yaxis="y2"))
                fig_nl.add_trace(go.Scatter(x=valid_df.index, y=valid_df['tips'].rolling(20).mean(), name="TIPS 20MA (拐点线)", line=dict(color='orange', dash='dot', width=1.8), yaxis="y2"))
                fig_nl.update_layout(height=360, template="plotly_dark", yaxis=dict(title="NL (万亿USD)", range=[valid_df['nl'].min()-0.1, valid_df['nl'].max()+0.1], gridcolor='#333'), yaxis2=dict(overlaying="y", side="right", showgrid=False, title="TIPS (%)"), legend=dict(orientation="h", y=1.08, x=0), margin=dict(l=10, r=10, t=35, b=10))
                st.plotly_chart(fig_nl, use_container_width=True)
        elif "3." in chart_choice:
            c_ekg, c_log = st.columns([2.2, 1])
            shock_pts = df[df['sofr_spread'] > 0]
            with c_ekg:
                fig_bp = go.Figure()
                fig_bp.add_trace(go.Scatter(x=df.index, y=df['sofr_spread'], name="SOFR-IORB (bps)", line=dict(color='#00ffcc', width=2), fill='tozeroy', fillcolor='rgba(0, 255, 204, 0.1)'))
                fig_bp.add_hline(y=0, line_dash="dash", line_color="orange")
                fig_bp.add_hline(y=5, line_dash="dot", line_color="#FF8C00", annotation_text="+5bps 管网预警线")
                fig_bp.add_hline(y=15, line_dash="dot", line_color="#FF3131", annotation_text="+15bps 极端爆管线")
                if not shock_pts.empty:
                    fig_bp.add_trace(go.Scatter(x=shock_pts.index, y=shock_pts['sofr_spread'], mode='markers', name="正压点", marker=dict(color='#FF3131', size=6, symbol='x')))
                fig_bp.update_layout(height=340, template="plotly_dark", yaxis_title="息差 (bps)", legend=dict(orientation="h", y=1.08, x=0), margin=dict(l=10, r=10, t=35, b=10))
                st.plotly_chart(fig_bp, use_container_width=True)
            with c_log:
                recent_shocks = shock_pts[shock_pts.index > (pd.Timestamp(bj_now_global.date()) - timedelta(days=90))]
                if not recent_shocks.empty:
                    log_df = recent_shocks[['sofr_spread']].copy()
                    log_df['定性'] = [
                        "💥 极端爆管" if val >= 15.0
                        else ("🟠 月末高压" if (is_month_end_window(idx) and val >= 5.0)
                        else ("🟠 管网高压" if val >= 5.0 else "⚠️ 微观正压"))
                        for idx, val in zip(log_df.index, log_df['sofr_spread'])
                    ]
                    log_df.index = log_df.index.strftime('%Y-%m-%d')
                    log_df.columns = ['读数(bps)', '定性']
                    st.dataframe(log_df.sort_index(ascending=False), height=300, use_container_width=True)
                else:
                    st.success("过去 90 天内管网无正压异常。")
        elif "4." in chart_choice:
            fig_bond = go.Figure()
            if 'yield_curve' in df.columns:
                fig_bond.add_trace(go.Scatter(x=df.index[-180:], y=df['yield_curve'].tail(180), name="2s10s 压差 (左轴)", line=dict(color='#FF3131', width=3)))
                fig_bond.add_hline(y=0, line_dash="dash", line_color="white")
            if 'move' in df.columns and 'vix' in df.columns:
                fig_bond.add_trace(go.Scatter(x=df.index[-180:], y=df['move'].tail(180), name="MOVE (右轴)", line=dict(color='#00ffcc', width=2, dash='dot'), yaxis="y2"))
                fig_bond.add_trace(go.Scatter(x=df.index[-180:], y=df['vix'].tail(180), name="VIX (右轴)", line=dict(color='orange', width=2), yaxis="y2"))
            fig_bond.update_layout(height=360, template="plotly_dark", yaxis2=dict(overlaying="y", side="right", showgrid=False), legend=dict(orientation="h", y=1.08, x=0), margin=dict(l=10, r=10, t=35, b=10))
            st.plotly_chart(fig_bond, use_container_width=True)
        elif "5." in chart_choice:
            f1, f2 = st.columns(2)
            with f1:
                fig_fiat = go.Figure()
                fig_fiat.add_trace(go.Scatter(x=df.index[-250:], y=df['gold'].tail(250), name="黄金", line=dict(color='#FFD700', width=3)))
                fig_fiat.add_trace(go.Scatter(x=df.index[-250:], y=df['tips'].tail(250), name="10Y TIPS (右轴)", line=dict(color='#FF3131', width=2, dash='dash'), yaxis="y2"))
                fig_fiat.update_layout(height=340, template="plotly_dark", yaxis2=dict(overlaying="y", side="right", showgrid=False), legend=dict(orientation="h", y=1.08, x=0), margin=dict(l=10, r=10, t=35, b=10))
                st.plotly_chart(fig_fiat, use_container_width=True)
            with f2:
                fig_cg = go.Figure()
                fig_cg.add_trace(go.Scatter(x=df.index[-250:], y=df['cg_ratio'].tail(250), name="铜金比", line=dict(color='#00ffcc', width=3)))
                fig_cg.add_trace(go.Scatter(x=df.index[-250:], y=df['cg_ratio'].rolling(200).mean().tail(250), name="200MA", line=dict(color='orange', width=2, dash='dash')))
                fig_cg.update_layout(height=340, template="plotly_dark", yaxis=dict(tickformat=".4f"), legend=dict(orientation="h", y=1.08, x=0), margin=dict(l=10, r=10, t=35, b=10))
                st.plotly_chart(fig_cg, use_container_width=True)

    # ------------------------------------------------------------------------------
    # TAB 2: 行业 ETF 全息 X光
    # ------------------------------------------------------------------------------
    with tabs[1]:
        st.subheader(f"🔭 {len(SECTOR_MAP)} 大行业 ETF 全息 X光扫描 (含稀土·医疗器械·机器人·影视)")
        c_base1, c_base2 = st.columns([1, 2])
        with c_base1:
            baseline = st.selectbox("对标基准", ["沪深300 (510300.SS)", "纳斯达克 (QQQ)"])
            baseline_ticker = "510300.SS" if "沪深300" in baseline else "QQQ"
        with c_base2:
            st.write("")
            run_xray = st.button(f"📡 按所选基准刷新 {len(SECTOR_MAP)} 大行业 X光 (8线程并发)", use_container_width=True)

        if run_xray:
            with st.spinner(f"正在按 {baseline_ticker} 重算 RS 强弱 (~2秒)..."):
                if baseline_ticker == "510300.SS":
                    recs, res_df = run_all_probes_scan(base_as300, preloaded_raw=core_raw_dict)
                    st.session_state["xray_cn_records"] = recs
                    st.session_state["xray_records"] = recs
                    st.session_state["xray_df"] = res_df
                else:
                    base_raw, _ = get_etf_data_v3(baseline_ticker, days=260)
                    if base_raw.empty:
                        st.error(f"基准 {baseline_ticker} 数据抓取失败。")
                    else:
                        recs, res_df = run_all_probes_scan(base_raw['Close'].ffill().dropna(), preloaded_raw=core_raw_dict)
                        st.session_state["xray_records"] = recs
                        st.session_state["xray_df"] = res_df

        b_label = "🟩 L3宽度(全面溢出)" if exact_breadth_pct > 65 else ("🟨 L2宽度(结构分化)" if exact_breadth_pct >= 35 else "🟦 L1宽度(寒冬收缩)")
        st.info(f"🌐 **A股/港股通全行业生态宽度**：**{exact_breadth_tag} ({exact_breadth_pct:.0f}%)** 板块站上 20MA → **{b_label}** *(已剔除美股 SOXX/QQQ 干扰 · 与三维生态分同步)*")
        st.dataframe(
            apply_table_style(st.session_state["xray_df"], color_xray_cell, ['今日涨跌', '二维资金状态', '微观量价照妖镜']),
            use_container_width=True, height=740
        )
        st.caption("注：仅当场内 ETF 相对官方实时 IOPV 发生≥1.0%真实折溢价时，『今日涨跌』才会亮出 `(折溢价⚠️)`；『🧱无量反抽20MA遇阻』严禁误当回踩支撑。")

    # ------------------------------------------------------------------------------
    # TAB 3: 猎杀雷达与 Tier 1 Candidates 晋升体检表
    # ------------------------------------------------------------------------------
    with tabs[2]:
        st.subheader("🎯 猎杀雷达：场外 15:00 前时机、20日回撤与龙头扳机")
        ma_period = st.radio("🔭 主引力均线焦距", options=[20, 50, 60, 120, 200], index=4, horizontal=True)

        default_snipers = ['159558.SZ', '159992.SZ', '159883.SZ', '516150.SS', '513050.SS', '159530.SZ']
        sniper_cols = st.columns(6)
        sniper_tickers, manual_ma = [], {}
        for i in range(6):
            val = sniper_cols[i].text_input(f"观察槽位 {i+1}", default_snipers[i], key=f"sniper_{i}")
            if val:
                if ":" in val:
                    parts = val.split(":")
                    tkr = parts[0].strip()
                    sniper_tickers.append(tkr)
                    try: manual_ma[tkr] = float(parts[1].strip())
                    except Exception: pass
                else:
                    sniper_tickers.append(val.strip())

        missing_snipers = tuple(t for t in sniper_tickers if t not in core_raw_dict)
        extra_raw = fetch_tickers_parallel(missing_snipers, days=260) if missing_snipers else {}

        sniper_rows, basket_details = [], []
        for t in sniper_tickers:
            d_t, s_t = core_raw_dict.get(t) or extra_raw.get(t, (pd.DataFrame(), "FAIL"))
            res = analyze_etf_from_df(
                t, d_t, s_t, base_as300, q_map_live,
                iopv_map=iopv_map_live, ma_period=ma_period,
                manual_ma_val=manual_ma.get(t), is_active_t1=(t == t1_cfg["ticker"])
            )
            if res is None:
                sniper_rows.append({"标的": t, "数据": "❌", "场内涨跌": "-", "四大权重估": "-", "10MA / 20MA": "-", "50MA": "-", "20日回撤": "-", "智能VR": "-", "🔔 龙头扳机": "-", "场外15:00前时机提示": "❌ 数据不足"})
            else:
                vr_s = f"{res['vr']:.2f}*" if res['is_extrap'] else f"{res['vr']:.2f}"
                sniper_rows.append({
                    "标的": t, "数据": res["fresh_tag"],
                    "场内涨跌": f"{res['ret_1d']*100:+.2f}%",
                    "四大权重估": res["basket_short"],
                    "10MA / 20MA": f"{res['bias_10']*100:+.1f}% / {res['bias_20']*100:+.1f}%",
                    "50MA": f"{res['bias_50']*100:+.1f}%",
                    "20日回撤": f"{res['dd_20']*100:+.1f}%",
                    "智能VR": vr_s, "🔔 龙头扳机": res["leader_str"],
                    "场外15:00前时机提示": res["otc_cmd"]
                })
                if res["basket_detail"] != "-":
                    basket_details.append(f"**{t}**：{res['basket_detail']}")

        if sniper_rows:
            st.dataframe(
                apply_table_style(pd.DataFrame(sniper_rows), color_xray_cell, ['四大权重估', '场外15:00前时机提示']),
                use_container_width=True
            )
            if basket_details:
                with st.expander("🔍 展开查看四大权重股强弱与实时 IOPV 折溢价明细", expanded=False):
                    for bd in basket_details:
                        st.markdown(f"- {bd}")

        st.write("---")
        st.subheader("🔭 Tier 1 Candidates 晋升体检表 (未考过晋升考卷，永远 0% 仓位！)")
        st.caption(f"当前生态：{eco['eco_label']} (Eco={eco['eco_eff']:.0f}) | 老 Tier 1 ({t1_cfg['name']})：{t1_alive_tag} | 晋升硬门槛：L3生态 + 站稳50MA + RS20进前5(国内{len(cn_recs_all)}行业) + 正交(<0.65) + 真实产业质变。")

        cn_recs_for_rank = [r for r in st.session_state.get("xray_cn_records", []) if r["ticker"] not in US_BENCHMARK_TICKERS]
        rs_rank_cached = {r["ticker"]: i + 1 for i, r in enumerate(sorted(cn_recs_for_rank, key=lambda x: x["rs_20d"], reverse=True))}
        rec_map_cached = {r["ticker"]: r for r in cn_recs_for_rank}
        cand_rows_ui, _ = evaluate_candidates_pool(rec_map_cached, rs_rank_cached, eco, t1_target_w)
        if cand_rows_ui:
            cand_df_show = pd.DataFrame(cand_rows_ui).drop(columns=["入选原因与触发/证伪逻辑"])
            st.dataframe(
                apply_table_style(cand_df_show, color_xray_cell, ['晋升体检状态']),
                use_container_width=True
            )
            with st.expander("📝 查看每只 Candidate 入选原因与触发/证伪条件", expanded=False):
                st.markdown(f"- **⚔️ 现役 Tier 1 · {t1_cfg['name']} (`{t1_cfg['ticker']}`)**：{t1_cfg['reason']} **{t1_cfg['trigger_exit']}**")
                for c in TIER1_CANDIDATES:
                    st.markdown(f"- **{c['name']} (`{c['ticker']}`)**：{c['reason']} **{c['trigger_exit']}**")

        st.write("---")
        st.markdown("#### 🔍 单项代理标的均线 (10/20/50/200MA) 与相对沪深300 RS 双轨透视")
        audit_ticker = st.text_input("输入要深度透视的代理 ETF 代码", "159558.SZ", key="single_v323")
        if audit_ticker:
            clean_tkr = audit_ticker.strip()
            d_a, s_a = core_raw_dict.get(clean_tkr) or get_etf_data_v3(clean_tkr, days=260)
            a_res = analyze_etf_from_df(
                clean_tkr, d_a, s_a, base_as300, q_map_live,
                iopv_map=iopv_map_live, ma_period=200, is_active_t1=(clean_tkr == t1_cfg["ticker"])
            )
            if a_res is not None:
                a_close = a_res["df"]['Close'].ffill().dropna()
                vr_tag = f"{a_res['vr']:.2f} (U型折算)" if a_res['is_extrap'] else f"{a_res['vr']:.2f}"
                base_al_s = base_as300.reindex(base_as300.index.union(a_close.index)).sort_index().ffill().reindex(a_close.index).dropna()
                c_idx_s = a_close.index.intersection(base_al_s.index)
                rs_ratio = a_close.loc[c_idx_s] / base_al_s.loc[c_idx_s]

                p_col1, p_col2 = st.columns(2)
                with p_col1:
                    st.markdown(f"##### 📈 {clean_tkr} 价格与均线 (智能VR: {vr_tag} | 20日回撤: {a_res['dd_20']*100:+.1f}% | 3ATR下: {a_res['atr3_pct']*100:.1f}%)")
                    fig_p = go.Figure()
                    fig_p.add_trace(go.Scatter(x=a_close.index[-180:], y=a_close.tail(180), name="收盘/现价", line=dict(color='#00ffcc', width=2.5)))
                    fig_p.add_trace(go.Scatter(x=a_close.index[-180:], y=a_close.rolling(10).mean().tail(180), name="10MA", line=dict(color='#FFD700', width=1.5, dash='dot')))
                    fig_p.add_trace(go.Scatter(x=a_close.index[-180:], y=a_close.rolling(20).mean().tail(180), name="20MA", line=dict(color='white', width=1.5, dash='dash')))
                    if len(a_close) >= 50:
                        fig_p.add_trace(go.Scatter(x=a_close.index[-180:], y=a_close.rolling(50).mean().tail(180), name="50MA", line=dict(color='#ff9f43', width=2)))
                    if len(a_close) >= 200:
                        fig_p.add_trace(go.Scatter(x=a_close.index[-180:], y=a_close.rolling(200).mean().tail(180), name="200MA", line=dict(color='#FF3131', width=2)))
                    fig_p.update_layout(height=350, template="plotly_dark", legend=dict(orientation="h", y=1.12, x=0), margin=dict(l=10, r=10, t=45, b=10))
                    st.plotly_chart(fig_p, use_container_width=True)
                with p_col2:
                    st.markdown(f"##### 🚀 {clean_tkr} 相对沪深300 Alpha 强度 (RS 曲线)")
                    fig_rs = go.Figure()
                    fig_rs.add_trace(go.Scatter(x=rs_ratio.index[-180:], y=rs_ratio.tail(180), name="RS曲线", line=dict(color='#00ffcc', width=2.5)))
                    fig_rs.add_trace(go.Scatter(x=rs_ratio.index[-180:], y=rs_ratio.rolling(20).mean().tail(180), name="RS 20MA", line=dict(color='white', dash='dot')))
                    if len(rs_ratio) >= 200:
                        fig_rs.add_trace(go.Scatter(x=rs_ratio.index[-180:], y=rs_ratio.rolling(200).mean().tail(180), name="RS 200MA", line=dict(color='orange', width=2, dash='dash')))
                    fig_rs.update_layout(height=350, template="plotly_dark", legend=dict(orientation="h", y=1.12, x=0), margin=dict(l=10, r=10, t=45, b=10))
                    st.plotly_chart(fig_rs, use_container_width=True)

    # ------------------------------------------------------------------------------
    # TAB 4: 双雄对决罗盘与跨产业正交沙盘
    # ------------------------------------------------------------------------------
    with tabs[3]:
        st.subheader("⚖️ 【AB 双雄强弱对决罗盘】与【跨产业相关性沙盘】")
        preset_mode = st.radio(
            "⚡ 快捷风格抽血对决：",
            [
                "1. 反制镜像对决：半导体设备 (159558.SZ) vs 纯稀土 (516150.SS)",
                "2. 正兵 vs 候补：半导体设备 (159558.SZ) vs 医疗器械 (159883.SZ)",
                "3. 医药内部二选一：纯创新药 (159992.SZ) vs 医疗器械 (159883.SZ)",
                "4. 硬核 vs 趋势观察：半导体设备 (159558.SZ) vs 机器人 (159530.SZ)",
                "5. 自由定制对决：手动输入任意两个代码"
            ],
            horizontal=False
        )

        preset_dict = {
            "1.": ("159558.SZ", "516150.SS", "现役T1·半导体设备", "候补T1·纯稀土"),
            "2.": ("159558.SZ", "159883.SZ", "现役T1·半导体设备", "候补T1·医疗器械"),
            "3.": ("159992.SZ", "159883.SZ", "纯创新药", "医疗器械(脑机接口)"),
            "4.": ("159558.SZ", "159530.SZ", "现役T1·半导体设备", "趋势观察·机器人")
        }
        def_a, def_b, name_a, name_b = preset_dict.get(preset_mode[:2], ("159558.SZ", "516150.SS", "标的 A", "标的 B"))

        col_ab1, col_ab2 = st.columns(2)
        ticker_a = col_ab1.text_input(f"⚔️ 对决方 A ({name_a})", value=def_a).strip()
        ticker_b = col_ab2.text_input(f"🛡️ 对决方 B ({name_b})", value=def_b).strip()

        if ticker_a and ticker_b:
            df_a, _ = core_raw_dict.get(ticker_a) or get_etf_data_v3(ticker_a, days=220)
            df_b, _ = core_raw_dict.get(ticker_b) or get_etf_data_v3(ticker_b, days=220)
            if not df_a.empty and not df_b.empty:
                ab_df = pd.DataFrame({'A': df_a['Close'], 'B': df_b['Close']}).ffill().dropna()
                if len(ab_df) > 25:
                    ratio_ab = ab_df['A'] / ab_df['B']
                    ratio_ma20 = ratio_ab.rolling(20).mean()
                    r_5d = (float(ratio_ab.iloc[-1]) / float(ratio_ab.iloc[-5]) - 1.0) * 100
                    r_20d = (float(ratio_ab.iloc[-1]) / float(ratio_ab.iloc[-20]) - 1.0) * 100
                    corr_60 = float(ab_df.pct_change().dropna().tail(60).corr().iloc[0, 1])
                    above_ma20 = float(ratio_ab.iloc[-1]) >= float(ratio_ma20.iloc[-1])

                    if above_ma20 and r_5d > 0:
                        verdict, v_col = f"🔥 【{ticker_a}】占优！比值站上20MA (5日{r_5d:+.2f}%) | 近60日相关系数：{corr_60:.2f}", "#00ffcc"
                    elif not above_ma20 and r_5d < 0:
                        verdict, v_col = f"🛡️ 【{ticker_b}】占优！比值跌破20MA (5日{r_5d:+.2f}%) | 近60日相关系数：{corr_60:.2f}", "#FFD700"
                    else:
                        verdict, v_col = f"⚖️ 双雄处于切换临界期 (20日{r_20d:+.2f}% / 5日{r_5d:+.2f}%) | 近60日相关系数：{corr_60:.2f}", "#ccc"

                    st.markdown(f"<div class='quadrant-box' style='border-color:{v_col};'><h4 style='color:{v_col};margin:0;'>{verdict}</h4></div>", unsafe_allow_html=True)
                    fig_ab = go.Figure()
                    fig_ab.add_trace(go.Scatter(x=ratio_ab.index[-180:], y=ratio_ab.tail(180), name=f"{ticker_a} / {ticker_b}", line=dict(color='#00ffcc', width=3)))
                    fig_ab.add_trace(go.Scatter(x=ratio_ma20.index[-180:], y=ratio_ma20.tail(180), name="比值 20MA", line=dict(color='orange', width=2, dash='dash')))
                    fig_ab.update_layout(height=320, template="plotly_dark", legend=dict(orientation="h", y=1.12, x=0), margin=dict(l=10, r=10, t=35, b=10))
                    st.plotly_chart(fig_ab, use_container_width=True)

        st.write("---")
        st.subheader("🕸️ 两池正交体检：相关性防坍塌矩阵 (<0.65 可双核扩仓，≥0.70 共享上限)")
        col_p1, col_p2 = st.columns(2)
        off_input = col_p1.text_input("⚔️ 现役 Tier 1", value="159558.SZ")
        def_input = col_p2.text_input("🔭 Tier 1 Candidates & 机器人对比 (逗号分隔)", value="159992.SZ, 159883.SZ, 516150.SS, 513050.SS, 159530.SZ")

        all_port = list(dict.fromkeys([x.strip() for x in (off_input + "," + def_input).split(",") if x.strip()]))
        if len(all_port) > 1:
            missing_p = tuple(ct for ct in all_port if ct not in core_raw_dict)
            extra_p = fetch_tickers_parallel(missing_p, days=90) if missing_p else {}
            c_dict = {}
            for ct in all_port:
                t_df, _ = core_raw_dict.get(ct) or extra_p.get(ct, (pd.DataFrame(), "FAIL"))
                if not t_df.empty:
                    c_dict[ct] = t_df['Close']
            if len(c_dict) > 1:
                corr_m = pd.DataFrame(c_dict).ffill().dropna().pct_change().dropna().tail(60).corr()
                fig_corr = go.Figure(data=go.Heatmap(
                    z=corr_m.values, x=corr_m.columns, y=corr_m.columns,
                    colorscale='RdBu', zmin=-1, zmax=1,
                    text=np.round(corr_m.values, 2), texttemplate="%{text}"
                ))
                fig_corr.update_layout(height=340, template="plotly_dark", margin=dict(l=10, r=10, t=20, b=10))
                st.plotly_chart(fig_corr, use_container_width=True)

    # ------------------------------------------------------------------------------
    # TAB 5: 📜 投资宪法与 AI 换对话交接中心
    # ------------------------------------------------------------------------------
    with tabs[4]:
        st.subheader("📜 投资宪法与 AI 换对话传承中心 (v3.2.3)")
        st.caption("把代码里看不见的交易哲学、政策打分标准、两池选标原因与外部协作规则固化在此；换新对话时，点下方按钮一键导出首楼交接包，3 秒 100% 恢复默契。")

        if st.button("🚀 一键生成《新对话冷启动交接包》(宪法 + 今日实时快照)", use_container_width=True, type="primary"):
            compact_snap, _ = build_brief_payload("⚡ AI 极简协议版")
            fence = "`" * 3
            pool_md_lines = [
                f"- **现役 Tier 1 · {t1_cfg['name']} (`{t1_cfg['ticker']}`)**：{t1_cfg['reason']} {t1_cfg['trigger_exit']}"
            ]
            for c in TIER1_CANDIDATES:
                pool_md_lines.append(f"- **Tier 1 Candidate (未晋升0%) · {c['name']} (`{c['ticker']}`)**：{c['reason']} {c['trigger_exit']}")

            handover_md = "\n".join([
                "# 🏹 GSMI v3.2.3 投资宪法与新对话交接包 (请严格按此协作)",
                "",
                "## 1. 投资者画像与 AI 协作角色",
                "- **载体与节奏**：仅操作**场外指数/联接基金**（不持场内ETF），每天 **14:30–15:00** 做最终申赎决策；严守 **7个自然日 1.5% 惩罚性赎回费** 约束；专注 **1–3 个月高确定性价值板块**，可忍受较高回撤、追求低频高回报。",
                "- **定位与 AI 协作原则**：AI 担任**客观理性的首席研究与风险参谋**（不带情绪标签、不为了反驳而反驳、严格区分华尔街美股框架与 A 股内循环生态）。工具只提供客观数学标尺（基准仓位 Base 与 60% 单核硬顶），最终带多少“个人偏移量”由投资者自主拍板。",
                "- **系统底线**：绝弃“假防守”与“凑数仓”，只做具备硬核壁垒与价值爆发/重构逻辑的主线；其余资金老实留纯现金。",
                "",
                "## 2. 《政策/事件含金量 10 秒心算表》& 《恐慌加仓三眼直觉法》",
                "- **政策心算表(10分)**：① 看谁掏钱/实质流动性(4.0) + ② 第几次说/边际意外度(3.0，连续多轮重申旧词计0分) + ③ 股价与水位(3.0)。`≥8.0分`（锚：2026.11.27国常会）才足以触发缩量市直接放量不回头的 30% 例外。",
                "- **现役 Tier 1 恐慌加仓“三眼直觉法”（打入 15% 左弹）**：① 够惨（跌破20MA靠近50MA，或20日高点回撤≥10%）；② 够冤（死因在外盘/宏观/情绪/短线交付节奏，非核心需求与订单证伪）；③ 卖干了（绝不接放量第一刀，等暴跌次日/第三日缩量 `vr<0.80` 或探底长下影或核心龙头率先抗跌）。",
                "",
                "## 3. 《上帝视角 · 三维生态分 + 数学标尺 + 两池宪法》",
                f"- **三维生态分 `Eco_Score (0-100)`**：`40% 现代绝对水量锚(1.15T→2.65T)` + `30% 纯净A股250日分位` + `30% 纯国内{len(cn_recs_all)}行业站上20MA宽度`（暴跌日量能×0.6折算）。",
                f"  - `L1 (<30)`：枯水冻结开新仓；`L2 (30~70)`：单核真龙，**仅做唯一现役 Tier 1**（数学基准 R1={r_max_l2:.1f}%）；`L3 (70~92)`：增量溢出，总预算扩至 R_total={r_max_l3:.1f}%；`>92`：天量狂热倒勾反向呼气。",
                "- **PD 突变处理**：底部真阳起爆(`Eco<55, J≥1.35, 涨≥1.5%`)→`Eco+20`加速R1(仅当3日均量≥1.85T且扩张才解锁R2)；恐慌暴跌放量(`J≥1.25, 大跌`)→`×0.65`熔断；高位天量滞涨(`Eco>80, J≥1.45`)→`×0.75`呼气。",
                "- **数学标尺方程**：`Base = min(R(Eco_eff) × K_shock / (3×ATR_down), 60%)`（下行波幅夹逼8%~14%），正交双核(`corr<0.65`)联合硬顶 `80%`，同源(`corr≥0.70`)共享 `60%`。",
                "- **两池晋升铁律**：候补池永远 `0%` 仓位，绝不因大盘到 L3 就买半成品；仅当 Candidate 发生**真实产业/政策/财报质变 + 站稳50MA + RS20进前5**晋升为“新 Tier 1”才扩仓（机器人/商业航天/影视均排除出候补池，但重大新闻时例行做晋级体检）。",
                "",
                "## 4. 当前现役正兵 & 候补池入选逻辑与开关",
                *pool_md_lines,
                "",
                "## 5. AI 必须联网补齐的 4 大场外雷达 (工具抓不到的信息)",
                "1. **政策与 RMB/HKD 范式转移日历**：12月底关税/国补细则 / 1.1双目录与社保新规 / 1.10中美稀土窗 / 1.26香港AFF / 1月底年报预告 / 2.24香港预算案 / 3月两会 / 2027.7.1回归30周年(港股通人民币柜台)。",
                "2. **真实资金流穿透**：交易所 T+1 ETF 份额申赎、盘中个股主力资金流、南向个股明细、中概发债(点心债 vs CB)及中国信贷脉冲/M1-M2剪刀差。",
                "3. **全球宏观周期旁证**：美联储/日央行议息、WTI油价与全球PMI、美国非农/CPI、BofA FMS月报。",
                "4. **AI 产业三把趋势风向标**：杰文斯悖论、云巨头 FCF 拐点、AI for Science 与医疗大模型硬件落地。",
                "",
                "## 6. 今日最新工具快照 (#GSMI3.2.3)",
                f"{fence}text",
                compact_snap,
                fence,
                "",
                "请确认已完全消化以上宪法、标的逻辑与今日快照，准备进入 14:30 尾盘实战讨论。"
            ])
            st.session_state["handover_pkg"] = handover_md

        if "handover_pkg" in st.session_state:
            st.code(st.session_state["handover_pkg"], language="markdown")

        st.markdown("---")
        col_c1, col_c2 = st.columns(2)
        with col_c1:
            st.markdown(f"""
            ### 🧮 一、《政策 10 秒心算表》&《恐慌三眼直觉法》
            * **政策心算 (10分)**：`4.0分` 看谁掏钱/真流动性 + `3.0分` 第几次说/边际意外度 *(多轮旧词记0分)* + `3.0分` 股价与水位；**`≥8.0分`** 方可触发缩量市 30% 不回头例外。
            * **恐慌加仓三眼法 (15% 左弹)**：
              1. **够惨**：砸破 20MA 靠近 50MA，或 `20日回撤 ≥ 10%`；
              2. **够冤**：外盘/宏观/情绪/短期交付节奏错杀，核心需求逻辑未证伪；
              3. **卖干了**：避开第一刀放量长阴，等次日/第三日缩量 (`vr<0.80`) 或长下影或大权重抗跌。

            ---
            ### 🏛️ 二、上帝视角三维生态与数学标尺 (v3.2.3)
            * **三维生态分 `Eco_Score`**：`40% 绝对现代水量(1.15T→2.65T)` + `30% 纯净A股250日分位` + `30% 纯国内{len(cn_recs_all)}行业宽度(站上20MA占比)`。
            * **数学基准方程**：`Base = min( R(Eco_eff) × K_shock / (3×ATR_down), 60% )` *(提供冷酷数学参考，个人偏移量自主掌控)*。
            * **两池铁律**：候补池永远 `0%`，仅在 **L3 + 产业质变 + 站稳50MA + RS20进前5 + 正交(<0.65)** 时晋升扩仓（联合硬顶 `80%`）。
            """)

        with col_c2:
            st.markdown("### 🎯 三、两池标的入选逻辑与证伪/晋升开关")
            st.markdown(f"**⚔️ 现役 Tier 1 · {t1_cfg['name']} (`{t1_cfg['ticker']}`)**")
            st.markdown(f"- **入选原因**：{t1_cfg['reason']}")
            st.markdown(f"- **清仓红线**：{t1_cfg['trigger_exit']}")
            st.markdown("---")
            for c in TIER1_CANDIDATES:
                st.markdown(f"**🔭 候补 Tier 1 · {c['name']} (`{c['ticker']}`)**")
                st.markdown(f"- **入选原因**：{c['reason']}")
                st.markdown(f"- **晋升/风控**：{c['trigger_exit']}")

            st.markdown("---")
            st.markdown("""
            ### 🔭 四、场外 AI 协作雷达（工具之外必查 4 件事）
            1. **国内政策与 RMB/HKD 日历**：`12月底` 关税/国补细则 → `1.1` 双目录/社保新规 → `1.10` 中美稀土窗 → `1.26` 香港AFF → `1月底` 年报预告 → `3月` 两会 → `2027.7.1前` 港股通人民币柜台。
            2. **真资金流与信用穿透**：交易所 T+1 ETF 份额申赎、主力资金净流入、中概发债(点心债 vs CB)及中国信贷脉冲/M1-M2剪刀差。
            3. **全球宏观周期旁证**：美联储/日央行议息、WTI油价与全球PMI、美国非农/CPI、BofA FMS月报。
            4. **AI 产业趋势风向标**：杰文斯悖论、云巨头 FCF 拐点、AI for Science 与医疗大模型硬件落地。
            """)

except Exception as e:
    st.error(f"系统运行中发生错误: {e}")

st.markdown("---")
st.caption("🏹 GSMI Dual-Core v3.2.3 | 纯净21行业宽度 · IOPV精准折溢价 · CD-SW缩量豁免 · dd20恐慌安全区探针")
