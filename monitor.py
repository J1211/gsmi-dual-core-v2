import streamlit as st
import yfinance as yf
import pandas as pd
import numpy as np
import plotly.graph_objects as go
from datetime import datetime, timedelta, timezone
from fredapi import Fred
import akshare as ak
import requests

# ==============================================================================
# 0. 【核心观察池配置】—— 每次生成战报强制追踪，绝不隐身
# ==============================================================================
MY_WATCHLIST = [
    ("半导体设备", "159558.SZ"),
    ("储能电池",   "159566.SZ"),
    ("电网设备",   "159326.SZ"),
    ("纯创新药",   "159992.SZ"),
    ("有色金属",   "512400.SS"),
    ("细分化工",   "159870.SZ"),
    ("中概互联",   "513050.SS"),
]

# ==============================================================================
# 1. 界面配置与视觉主题
# ==============================================================================
st.set_page_config(page_title="GSMI v2.6 | 全球宏观与本土行业双核雷达", layout="wide")

st.markdown("""
    <style>
    .main { background-color: #0e1117; }
    div[data-testid="stMetricValue"] { font-size: 24px; font-weight: bold; color: #00ffcc; }
    .quadrant-box { padding: 12px; border-radius: 6px; border: 1px solid #333; background-color: #1a1c24; text-align: center; min-height: 60px; }
    .card-box { padding: 12px 15px; border-radius: 6px; border: 1px solid #2d313e; background-color: #151820; margin-bottom: 10px; }
    .card-title { color: #9aa0a6; font-size: 13px; font-weight: 600; margin-bottom: 4px; }
    .card-val { color: #ffffff; font-size: 21px; font-weight: bold; }
    .card-sub { font-size: 12px; margin-top: 4px; color: #bbb; }
    </style>
    """, unsafe_allow_html=True)

def get_beijing_now():
    """获取当前精确北京时间 (UTC+8)"""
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

st.title("🏹 GSMI Dual-Core v2.6 | 全球宏观与本土行业双核雷达")
st.caption(cutoff_str)

status_placeholder = st.empty()

# ==============================================================================
# 2. 侧边栏参数配置与 14:30 强制刷新控制台
# ==============================================================================
st.sidebar.header("⚡ 14:30 尾盘实盘控制")
if st.sidebar.button("🔄 强制拉取最新实时行情 (清缓存)", use_container_width=True, type="primary"):
    st.cache_data.clear()
    for k in ['xray_df', 'xray_records', 'ai_brief_text', 'ai_brief_lang']:
        if k in st.session_state:
            del st.session_state[k]
    st.rerun()

st.sidebar.caption(f"上次渲染：{bj_now_global.strftime('%Y-%m-%d %H:%M:%S')} (北京时间)")
st.sidebar.markdown("---")

st.sidebar.header("🛠️ 本土与全球双核参数")
cn_turnover_manual = st.sidebar.number_input(
    "🌊 A股两市成交额 (万亿¥, 0为全自动U型折算)",
    min_value=0.0, max_value=5.0, value=0.0, step=0.05,
    help="保持 0.00 即可！系统直连腾讯/新浪实时成交额，并锚定两市真实历史成交序列与 U型日内曲线精准折算。"
)
cn_10y_bond = st.sidebar.number_input(
    "🏛️ 中国 10Y 国债收益率 (%)",
    min_value=0.5, max_value=4.0, value=1.65, step=0.02,
    help="本土无风险重力标尺，用于与动态红利股息率对比计算本土股债利差（ERP）。"
)

st.sidebar.markdown("---")
st.sidebar.header("🗳️ BofA FMS 与 TGA 配置")
DEFAULT_FMS_CASH = 3.2
fms_cash = st.sidebar.slider("FMS 机构现金水平 (%)", 2.5, 6.5, DEFAULT_FMS_CASH, 0.1)
tga_target = st.sidebar.number_input("本季末 TGA 余额目标 (十亿USD)", value=850, step=50)

if "fred_api_key" in st.secrets:
    fred_key = st.secrets["fred_api_key"]
else:
    fred_key = st.sidebar.text_input("FRED API Key", type="password")

if not fred_key:
    st.warning("⚠️ 请在 Streamlit Secrets 或左侧边栏配置 FRED API Key 以启动系统。")
    st.stop()

fred = Fred(api_key=fred_key)

# ==============================================================================
# 3. 核心映射字典：20 探头 / 龙头扳机 / 四大权重股净值估价篮子
# ==============================================================================
SECTOR_MAP = {
    "🔋 储能电池 (提价+AIDC配储)": "159566.SZ",
    "🔬 半导体设备 (国产扩产)": "159558.SZ",
    "⚡ 电网设备 (十五五+出海)": "159326.SZ",
    "🧪 细分化工 (反内卷+材料)": "159870.SZ",
    "🏠 家电出海 (出口现金流)": "159996.SZ",
    "🎮 传媒文娱 (分众+游戏AI)": "512980.SS",
    "⚔️ 纯证券公司 (量能温度计)": "512880.SS",
    "🏦 银行低费率 (指数恒温器)": "516310.SS",
    "⚓ 红利低波 (实物垄断底座)": "512890.SS",
    "🧬 纯创新药 (双目录+BD出海)": "159992.SZ",
    "💊 全体医药白马 (中药+CXO)": "512010.SS",
    "🍶 消费白酒 (内需探头)": "512690.SS",
    "⛏️ 有色金属 (铜铝原子源头)": "512400.SS",
    "🔥 能源/煤炭 (高息基载)": "515220.SS",
    "🪙 黄金 ETF (主权信用脱钩)": "518880.SS",
    "📡 通信/光模块 (北美算力)": "515880.SS",
    "🌐 中概互联 (离岸港股科技)": "513050.SS",
    "🤖 机器人 (人形产业趋势)": "159530.SZ",
    "🇺🇸 费城半导体 (芯片风向标)": "SOXX",
    "🌎 纳斯达克 100 (全球科技)": "QQQ"
}

LEADER_MAP = {
    "159566.SZ": ("300274.SZ", "阳光电源"),
    "159796.SZ": ("300750.SZ", "宁德时代"),
    "159326.SZ": ("002028.SZ", "思源电气"),
    "159558.SZ": ("002371.SZ", "北方华创"),
    "159516.SZ": ("002371.SZ", "北方华创"),
    "515880.SS": ("300308.SZ", "中际旭创"),
    "516620.SS": ("002739.SZ", "儒意电影"),
    "159855.SZ": ("002739.SZ", "儒意电影"),
    "512980.SS": ("002027.SZ", "分众传媒"),
    "159996.SZ": ("000333.SZ", "美的集团"),
    "159870.SZ": ("600309.SS", "万华化学"),
    "512880.SS": ("600030.SS", "中信证券"),
    "516310.SS": ("601288.SS", "农业银行"),
    "512890.SS": ("601009.SS", "南京银行"),
    "512010.SS": ("603259.SS", "药明康德"),
    "159992.SZ": ("600276.SS", "恒瑞医药"),
    "512690.SS": ("600519.SS", "贵州茅台"),
    "512400.SS": ("601899.SS", "紫金矿业"),
    "515220.SS": ("601088.SS", "中国神华"),
    "518880.SS": ("600547.SS", "山东黄金"),
    "513050.SS": ("0700.HK",   "腾讯控股"),
    "159530.SZ": ("300124.SZ", "汇川技术"),
    "510300.SS": ("600519.SS", "贵州茅台"),
    "159915.SZ": ("300750.SZ", "宁德时代"),
    "588000.SS": ("688981.SS", "中芯国际"),
    "SOXX":      ("NVDA",      "英伟达"),
    "QQQ":       ("MSFT",      "微软")
}

# 四大权重股实时加权估价篮子 (防场内 10% 涨停折溢价误导场外净值)
BASKET_MAP = {
    "159558.SZ": [("sz002371", "华创", 0.35), ("sh688012", "中微", 0.28), ("sh688072", "拓荆", 0.19), ("sz300604", "长川", 0.18)],
    "159566.SZ": [("sz300750", "宁德", 0.35), ("sz300274", "阳光", 0.30), ("sz300014", "亿纬", 0.20), ("sz002074", "国轩", 0.15)],
    "159326.SZ": [("sh600089", "特变", 0.30), ("sz002028", "思源", 0.28), ("sh600406", "南瑞", 0.27), ("sh688676", "金盘", 0.15)],
    "159992.SZ": [("sh600276", "恒瑞", 0.32), ("sh603259", "药明", 0.28), ("sh688235", "百济", 0.22), ("sz002422", "科伦", 0.18)],
    "159996.SZ": [("sz000333", "美的", 0.35), ("sz000651", "格力", 0.25), ("sh600690", "海尔", 0.22), ("sz002050", "三花", 0.18)],
    "515880.SS": [("sz300308", "旭创", 0.35), ("sz300502", "新易盛", 0.30), ("sz300394", "天孚", 0.20), ("sh600498", "烽火", 0.15)],
    "159530.SZ": [("sz300124", "汇川", 0.32), ("sz002050", "三花", 0.26), ("sh601689", "拓普", 0.22), ("sh688017", "绿的", 0.20)],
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
            if cur_mins <= lunch_start:
                elapsed = cur_mins - open_mins
            elif cur_mins <= lunch_end:
                elapsed = 120.0
            else:
                elapsed = 120.0 + (cur_mins - lunch_end)
            u_mins =   [0.0,  15.0, 30.0, 60.0, 90.0, 120.0, 150.0, 180.0, 210.0, 240.0]
            u_shares = [0.01, 0.17, 0.28, 0.42, 0.51, 0.60,  0.70,  0.78,  0.88,  1.00]
            cum_share = float(np.interp(max(float(elapsed), 15.0), u_mins, u_shares))
            return 1.0 / cum_share, True
    return 1.0, False

# ==============================================================================
# 4. Cloud-Proof 数据引擎 + 批量权重股实时净值估价器
# ==============================================================================
@st.cache_data(ttl=300)
def fetch_all_basket_quotes():
    all_syms = sorted(list({sym for items in BASKET_MAP.values() for sym, _, _ in items}))
    res = {}
    if not all_syms:
        return res
    try:
        r = requests.get("https://qt.gtimg.cn/q=" + ",".join(all_syms), headers=TX_HEADERS, timeout=5)
        if r.status_code != 200:
            return res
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
    except Exception:
        pass
    return res

def calc_basket_nav_estimate(ticker, etf_ret_1d_pct, recent_max_ret_pct):
    """返回: (est_pct, short_tag, full_detail, compact_top4, is_distorted)"""
    if ticker not in BASKET_MAP:
        return None, "-", "-", "-", False
    q_map = fetch_all_basket_quotes()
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
    is_distorted = (gap >= 1.8) or (recent_max_ret_pct >= 9.5 and gap >= 1.0)
    short_tag = f"{est_pct:+.1f}% ⚠️" if is_distorted else f"{est_pct:+.1f}%"
    compact_top4 = "/".join(parts_str)
    full_detail = f"{'⚠️失真·' if is_distorted else ''}权重估 {est_pct:+.2f}% ({'/'.join([p + '%' for p in parts_str])})"
    return est_pct, short_tag, full_detail, compact_top4, is_distorted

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

def fetch_tx_kline(tx_sym, count=260, adjust="qfq"):
    try:
        url = f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={tx_sym},day,,,{count},{adjust}"
        r = requests.get(url, headers=TX_HEADERS, timeout=6)
        if r.status_code != 200:
            return pd.DataFrame()
        node = r.json().get("data", {}).get(tx_sym, {})
        if not isinstance(node, dict):
            return pd.DataFrame()
        rows = node.get("qfqday") or node.get("day") or []
        clean_rows = [row[:6] for row in rows if isinstance(row, list) and len(row) >= 6]
        if not clean_rows:
            return pd.DataFrame()
        df = pd.DataFrame(clean_rows, columns=["Date", "Open", "Close", "High", "Low", "Volume"])
        df["Date"] = pd.to_datetime(df["Date"], errors="coerce")
        df = df.dropna(subset=["Date"]).set_index("Date").sort_index()
        for col in ["Open", "High", "Low", "Close", "Volume"]:
            df[col] = pd.to_numeric(df[col], errors="coerce").astype(float)
        return df[["Open", "High", "Low", "Close", "Volume"]].loc[lambda x: ~x.index.duplicated(keep="last")]
    except Exception:
        return pd.DataFrame()

@st.cache_data(ttl=600)
def get_etf_data_v3(ticker, days=260):
    tkr_clean = ticker.strip()
    bj_now = get_beijing_now()
    end_dt = bj_now.date()
    start_dt = end_dt - timedelta(days=int(days * 1.6))

    tx_sym = to_tx_symbol(tkr_clean)
    if tx_sym:
        df_tx = fetch_tx_kline(tx_sym, count=days, adjust="qfq")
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
                    if v_aligned > 50 * med_v:
                        v_aligned /= 100.0
                    elif 0 < v_aligned < 0.005 * med_v:
                        v_aligned *= 100.0
                    new_row = pd.DataFrame(
                        [[qt["open"], qt["high"], qt["low"], qt["close"], v_aligned]],
                        index=[q_dt], columns=["Open", "High", "Low", "Close", "Volume"]
                    )
                    df_tx = pd.concat([df_tx, new_row]).sort_index()
                    src_tag = "TX_Live" if q_dt.date() == bj_now.date() else "TX_Close"
            df_tx["Volume"] = df_tx["Volume"].replace(0.0, np.nan).ffill()
            return df_tx, src_tag

        try:
            symbol = tkr_clean.split('.')[0]
            s_str, e_str = start_dt.strftime('%Y%m%d'), end_dt.strftime('%Y%m%d')
            df_ak = pd.DataFrame()
            try:
                df_ak = ak.fund_etf_hist_em(symbol=symbol, period="daily", start_date=s_str, end_date=e_str, adjust="qfq")
            except Exception:
                pass
            if df_ak is None or df_ak.empty:
                try:
                    df_ak = ak.stock_zh_a_hist(symbol=symbol, period="daily", start_date=s_str, end_date=e_str, adjust="qfq")
                except Exception:
                    pass
            if df_ak is not None and not df_ak.empty:
                df_ak = df_ak.rename(columns={'日期': 'Date', '收盘': 'Close', '成交量': 'Volume', '最高': 'High', '最低': 'Low', '开盘': 'Open'})
                if 'Date' in df_ak.columns and 'Close' in df_ak.columns:
                    df_ak['Date'] = pd.to_datetime(df_ak['Date'])
                    df_ak.set_index('Date', inplace=True)
                    for col in ['Open', 'High', 'Low', 'Close', 'Volume']:
                        df_ak[col] = pd.to_numeric(df_ak[col], errors='coerce').astype(float)
                    df_ak['Volume'] = df_ak['Volume'].replace(0.0, np.nan).ffill()
                    return df_ak[['Open', 'High', 'Low', 'Close', 'Volume']].sort_index(), "AK"
        except Exception:
            pass

    yf_ticker = tkr_clean.replace(".SH", ".SS")
    try:
        df_yf = yf.Ticker(yf_ticker).history(start=start_dt.strftime('%Y-%m-%d'), end=(end_dt + timedelta(days=2)).strftime('%Y-%m-%d'))
        if df_yf is not None and not df_yf.empty:
            df_yf.index = pd.to_datetime(df_yf.index).tz_localize(None).normalize()
            for col in ['Open', 'High', 'Low', 'Close', 'Volume']:
                df_yf[col] = pd.to_numeric(df_yf[col], errors='coerce').astype(float)
            df_yf['Volume'] = df_yf['Volume'].replace(0.0, np.nan).ffill()
            return df_yf[['Open', 'High', 'Low', 'Close', 'Volume']].sort_index(), "YF"
    except Exception:
        pass

    return pd.DataFrame(), "FAIL"

def get_cn_turnover_live_split():
    sh_qt = fetch_tx_live_quote("sh000001")
    sz_qt = fetch_tx_live_quote("sz399001")
    if sh_qt and sz_qt and (sh_qt["amt_wan"] + sz_qt["amt_wan"]) > 1e7:
        return sh_qt, sz_qt, "TX"
    try:
        r = requests.get("https://hq.sinajs.cn/list=s_sh000001,s_sz399001", headers={"Referer": "https://finance.sina.com.cn"}, timeout=5)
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

def build_real_cn_turnover_series(index_dates):
    sh_qt, sz_qt, live_src = get_cn_turnover_live_split()
    sh_df = fetch_tx_kline("sh000001", count=350, adjust="")
    sz_df = fetch_tx_kline("sz399001", count=350, adjust="")

    if sh_qt and sz_qt and not sh_df.empty and not sz_df.empty:
        common = sh_df.index.intersection(sz_df.index)
        if len(common) > 30:
            sh_p = (sh_df.loc[common, "Close"] * sh_df.loc[common, "Volume"]).replace(0, np.nan).ffill()
            sz_p = (sz_df.loc[common, "Close"] * sz_df.loc[common, "Volume"]).replace(0, np.nan).ffill()
            sh_amt_live, sz_amt_live = sh_qt["amt_wan"] / 1e8, sz_qt["amt_wan"] / 1e8
            q_dt = sh_qt["date"]

            if common[-1] == q_dt:
                s_total = sh_p * (sh_amt_live / (float(sh_p.iloc[-1]) + 1e-12)) + sz_p * (sz_amt_live / (float(sz_p.iloc[-1]) + 1e-12))
            else:
                mult_tmp, is_ext_tmp = get_intraday_multiplier(q_dt, is_cn_market=True)
                sh_est = sh_amt_live * mult_tmp if is_ext_tmp else sh_amt_live
                sz_est = sz_amt_live * mult_tmp if is_ext_tmp else sz_amt_live
                s_total = sh_p * (sh_est / (float(sh_p.iloc[-1]) + 1e-12)) + sz_p * (sz_est / (float(sz_p.iloc[-1]) + 1e-12))
                s_total.loc[q_dt] = sh_amt_live + sz_amt_live

            mult_live, is_ext_live = get_intraday_multiplier(s_total.index[-1], is_cn_market=True)
            if is_ext_live:
                s_total.iloc[-1] = float(s_total.iloc[-1]) * mult_live
                tag = f"✅({live_src}_Real_U)"
            else:
                tag = f"✅({live_src}_Real_Close)"
            return s_total.reindex(index_dates).ffill().bfill().round(2), tag

    if sh_qt and sz_qt:
        live_raw = (sh_qt["amt_wan"] + sz_qt["amt_wan"]) / 1e8
        mult_live, is_ext_live = get_intraday_multiplier(sh_qt["date"], is_cn_market=True)
        est_amt = round(live_raw * mult_live, 2) if is_ext_live else round(live_raw, 2)
        return pd.Series(est_amt, index=index_dates), f"⚠️({live_src}_LiveOnly)"

    return pd.Series(np.nan, index=index_dates), "❌(Fallback_4ETF)"

# ==============================================================================
# 5. 统一微观量价与时机信号引擎 (v2.6 严格区分 20MA 上方回踩 vs 下方反抽遇阻)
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

def analyze_etf_unified(ticker, base_close_series, ma_period=200, manual_ma_val=None, fetch_leader=False):
    raw_df, src_tag = get_etf_data_v3(ticker, days=260)
    if raw_df.empty or len(raw_df) < 55:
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

    df_merge = pd.DataFrame({'Target': s_close, 'Base': base_close_series}).ffill().dropna()
    if len(df_merge) >= 25:
        rs_curve = df_merge['Target'] / df_merge['Base']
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

    basket_est_pct, basket_short, basket_detail, compact_top4, is_distorted = calc_basket_nav_estimate(
        ticker, ret_1d * 100.0, recent_max_ret_pct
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

    # 1. 二维资金状态
    if rs_20d > 0.03:
        if rs_5d <= -0.03:
            fund_state = "⚠️ 高位急杀/退潮"
        elif abs_ret_20d <= 0:
            fund_state = "🛡️ 逆势抗跌"
        elif rs_5d > 0.05:
            fund_state = "🔥 强势吸筹 & 逼空"
        elif rs_20d > 0.04 and rs_5d < 0.008 and (rs_5d < rs_20d * 0.15):
            fund_state = "⏳ 动量衰减 (防抽血)"
        else:
            fund_state = "🌊 稳健吸筹 (真涨)"
    elif rs_20d < -0.03:
        if rs_5d >= 0.04:
            fund_state = "🌱 深坑强反抽"
        elif rs_5d >= -0.015 and bias_10 > -0.025 and vr >= 1.0:
            fund_state = "🛡️ 深坑抗跌企稳"
        elif rs_5d < -0.05:
            fund_state = "🩸 持续失血抛售"
        else:
            fund_state = "📉 阴跌失血"
    else:
        if rs_5d > 0.05:
            fund_state = "🚀 短期暴力点火"
        elif rs_5d < -0.05:
            fund_state = "⚠️ 短期砸盘"
        else:
            fund_state = "⚖️ 随波逐流"

    # 2. 微观照妖镜 & 场外时机指令 (v2.6: 区分“上方回踩支撑” vs “下方无量反抽 20MA 遇阻”)
    is_overextended = (bias_10 > 0.08) or (ret_3d > 0.145)
    # 判断是否属于“从 20MA 下方无量反抽撞向 20MA 压力线”
    is_under_rebound_20 = (
        (bias_50 < 0) and (-0.025 <= bias_20 <= 0.005) and
        (not was_above_20) and (ret_1d > 0.0) and (vr < 1.15)
    )
    # 判断是否属于真正的“回踩支撑”（上方回落或小幅贴线整理）
    is_true_pullback = (
        ((-0.025 <= bias_10 <= 0.025) and (was_above_10 or ret_1d <= 0.008)) or
        ((-0.010 <= bias_20 <= 0.022) and was_above_20 and (ret_1d <= 0.008))
    )

    if today_dist:
        micro_mirror, otc_cmd, st_code = "🩸 放量长上影/阴线 (派发)", "🩸 5.放量派发警戒 (禁申购/守20MA)", "DS"
    elif is_overextended and ret_1d < -0.015:
        micro_mirror, otc_cmd, st_code = "🌊 脉冲后回调消化 (等贴10MA)", "🌊 脉冲回调消化 (暂缓申购/等贴10MA)", "PB"
    elif is_overextended:
        if bias_50 > 0.05:
            micro_mirror, otc_cmd, st_code = "🚨 高位乖离过热 (禁追/呼气)", "🚨 4A.高位过热 (禁追/可分批呼气)", "OB"
        else:
            micro_mirror, otc_cmd, st_code = "⚡ 低位政策脉冲 (禁追/莫轻卖)", "⚡ 4B.低位脉冲 (禁追/持仓稳拿)", "LI"
    elif in_cooldown:
        micro_mirror, otc_cmd, st_code = "⚠️ 分歧冷却期 (前3日未反包)", "⚠️ 分歧冷却期 (禁接飞刀)", "CD"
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
        if above_main and bias_50 >= 0 and rs_10d > 0:
            otc_cmd = "🌊 中线多头趋势 (持有/等贴10MA)"
        elif bias_50 >= 0:
            otc_cmd = "⚖️ 水上震荡消化 (等贴10MA)"
        else:
            otc_cmd = "❄️ 水下重力压制 (观望蛰伏)"

    if is_distorted:
        st_code = st_code + "!"

    leader_str = "-"
    if fetch_leader:
        if ticker in LEADER_MAP:
            l_code, l_name = LEADER_MAP[ticker]
            try:
                l_df, _ = get_etf_data_v3(l_code, days=45)
                if not l_df.empty and len(l_df) >= 12:
                    l_c = l_df['Close'].ffill().dropna()
                    l_ret = (float(l_c.iloc[-1]) / float(l_c.iloc[-2]) - 1.0) * 100
                    l_ma10 = float(l_c.rolling(10).mean().iloc[-1])
                    l_tag = "✅领涨" if l_ret >= 0.5 else ("✅企稳" if (l_ret >= -0.6 and float(l_c.iloc[-1]) >= l_ma10 * 0.99) else "⏳消化")
                    leader_str = f"{l_name} {l_ret:+.1f}% {l_tag}"
                else:
                    leader_str = f"{l_name} (-)"
            except Exception:
                leader_str = f"{l_name} (异常)"
        else:
            leader_str = "自选"

    return {
        "ticker": ticker, "df": raw_df, "fresh_tag": fresh_tag,
        "curr_p": curr_p, "ret_1d": ret_1d, "ret_3d": ret_3d,
        "basket_est_pct": basket_est_pct, "basket_short": basket_short,
        "basket_detail": basket_detail, "compact_top4": compact_top4, "is_distorted": is_distorted,
        "bias_10": bias_10, "bias_20": bias_20, "bias_50": bias_50,
        "rs_20d": rs_20d, "rs_10d": rs_10d, "rs_5d": rs_5d,
        "vr": vr, "is_extrap": is_extrap,
        "fund_state": fund_state, "micro_mirror": micro_mirror, "otc_cmd": otc_cmd,
        "st_code": st_code, "leader_str": leader_str
    }

# ==============================================================================
# 6. 宏观数据抓取与双核评分引擎 (v2.6 全链路校准 + 平滑 + 暴跌量能折损)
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
def fetch_and_sync_data():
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

    data_dict = {}
    for key, fid in fred_map.items():
        try:
            s = fred.get_series(fid, start - timedelta(days=30), end)
            if s is not None and not s.empty:
                s.index = pd.to_datetime(s.index).tz_localize(None).normalize()
                data_dict[key] = s
                status_report[f"FRED:{key}"] = "✅"
            else:
                status_report[f"FRED:{key}"] = "❌"
        except Exception:
            if key == 'term_premium':
                try:
                    s_fb = fred.get_series('ACMTP10', start - timedelta(days=30), end)
                    if s_fb is not None and not s_fb.empty:
                        s_fb.index = pd.to_datetime(s_fb.index).tz_localize(None).normalize()
                        data_dict[key] = s_fb
                        status_report[f"FRED:{key}"] = "✅(ACM)"
                        continue
                except Exception:
                    pass
            status_report[f"FRED:{key}"] = "❌"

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

    def safe_get_yf(ticker, name):
        try:
            df_y = yf.download(ticker, start=start - timedelta(days=15), end=end + timedelta(days=2), progress=False)
            if df_y is None or df_y.empty:
                status_report[name] = "❌"
                return pd.Series(dtype='float64')
            close_s = df_y['Close'].iloc[:, 0] if isinstance(df_y.columns, pd.MultiIndex) else df_y['Close']
            close_s = pd.to_numeric(close_s, errors='coerce').astype(float)
            close_s.index = pd.to_datetime(close_s.index).tz_localize(None).normalize()
            status_report[name] = "✅"
            return close_s
        except Exception:
            status_report[name] = "❌"
            return pd.Series(dtype='float64')

    def safe_get_cn_proxy(ticker, name):
        df_c, src = get_etf_data_v3(ticker, days=320)
        if df_c.empty:
            status_report[name] = "❌"
            return pd.Series(dtype='float64'), pd.Series(dtype='float64')
        status_report[name] = f"✅({src})"
        v_s = df_c['Volume'].copy()
        mult_v, is_ext_v = get_intraday_multiplier(v_s.index[-1], is_cn_market=True)
        if is_ext_v and pd.notna(v_s.iloc[-1]) and v_s.iloc[-1] > 0:
            v_s.iloc[-1] = float(v_s.iloc[-1]) * mult_v
        return df_c['Close'], v_s

    as300_c, as300_v = safe_get_cn_proxy("510300.SS", "AS300")
    chinext_c, chinext_v = safe_get_cn_proxy("159915.SZ", "ChiNext")
    div_low_c, _ = safe_get_cn_proxy("512890.SS", "DivLowVol")

    yf_dict = {
        'dxy': safe_get_yf("DX-Y.NYB", "DXY"),
        'copper': safe_get_yf("HG=F", "Copper"),
        'gold': safe_get_yf("GC=F", "Gold"),
        'hkd': safe_get_yf("HKD=X", "HKD"),
        'cny': safe_get_yf("CNY=X", "CNY"),
        'hsi': safe_get_yf("^HSI", "HSI"),
        'as300': as300_c, 'as300_vol': as300_v,
        'chinext': chinext_c, 'chinext_vol': chinext_v,
        'div_low': div_low_c,
        'btc': safe_get_yf("BTC-USD", "BTC"),
        'qqq': safe_get_yf("QQQ", "QQQ"),
        'move': safe_get_yf("^MOVE", "MOVE"),
        'vix': safe_get_yf("^VIX", "VIX")
    }

    df = pd.DataFrame({**data_dict, **yf_dict})
    df.index = pd.to_datetime(df.index).tz_localize(None).normalize()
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

        real_to_s, to_tag = build_real_cn_turnover_series(df.index)
        if real_to_s.notna().sum() > 20:
            df['cn_turnover_series'] = real_to_s
            status_report["CN_Turnover"] = to_tag
        else:
            amt_300 = df['as300'] * df['as300_vol']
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

        # --- 1. 全球美元 GSMI (v2.6 平滑化 + TIPS 扩宽与20MA拐点) ---
        # NL (25分)：平滑线性偏离20MA (15) + 5日平滑动量 (10)
        nl_b20 = (df['nl'].iloc[i] / (nl_ma20.iloc[i] + 1e-9)) - 1.0 if pd.notna(nl_ma20.iloc[i]) else 0.0
        nl_c5 = (df['nl'].iloc[i] / (df['nl'].iloc[i-5] + 1e-9)) - 1.0
        s_nl = score_linear(nl_b20, -0.02, 0.02, 15, reverse=False) + score_linear(nl_c5, -0.015, 0.015, 10, reverse=False)

        # 10Y TIPS (20分)：绝对水平 0.8%~3.2% (14) + 偏离20MA方向拐点 -0.2%~+0.2% (6)
        tips_cur = df['tips'].iloc[i]
        tips_diff20 = (tips_cur - tips_ma20.iloc[i]) if pd.notna(tips_ma20.iloc[i]) else 0.0
        s_tips = score_linear(tips_cur, 0.8, 3.2, 14, reverse=True) + score_linear(tips_diff20, -0.20, 0.20, 6, reverse=True)

        # DXY (15分) & FMS (15分)
        s_dxy = score_linear(df['dxy'].iloc[i], 98, 108, 15, reverse=True)
        s_fms = score_linear(fms_val, 3.5, 6.0, 15, reverse=False)

        # 铜金比 (15分)：平滑偏离200MA -8%~+8% (10) + 短线动量 -3%~+3% (5)
        cg_b200 = (df['cg_ratio'].iloc[i] / (cg_ma200.iloc[i] + 1e-9)) - 1.0 if pd.notna(cg_ma200.iloc[i]) else 0.0
        cg_prev = df['cg_ratio'].iloc[i-10:i-5].mean()
        cg_mom = (df['cg_ratio'].iloc[i] / (cg_prev + 1e-9)) - 1.0 if pd.notna(cg_prev) else 0.0
        s_cg = score_linear(cg_b200, -0.08, 0.08, 10, reverse=False) + score_linear(cg_mom, -0.03, 0.03, 5, reverse=False)

        # HY 信用利差 (10分)
        s_spread = score_linear(df['spread'].iloc[i], 300, 600, 10, reverse=True)
        gsmi_history.append(round(s_nl + s_tips + s_dxy + s_fms + s_cg + s_spread, 1))

        # --- 2. 中国本土活水总分 (v2.6 暴跌放量折损 + 对称20MA平滑 + 1.2~2.2万亿标尺) ---
        day_to = cn_turnover_input if (i == len(df) - 1 and cn_turnover_input > 0) else df['cn_turnover_series'].iloc[i]
        s_vol_abs = score_linear(day_to, 1.2, 2.2, 25, reverse=False)
        v_ratio_5d = df['cn_turnover_series'].iloc[i-4:i+1].mean() / (df['cn_turnover_series'].iloc[i-19:i+1].median() + 1e-9)
        s_vol_mom = score_linear(v_ratio_5d, 0.7, 1.35, 10, reverse=False)

        # 暴跌放量过滤：大盘恐慌暴跌日，量能绝不给正向加分并按跌幅折损
        as300_r1 = (df['as300'].iloc[i] / (df['as300'].iloc[i-1] + 1e-9)) - 1.0
        chinext_r1 = (df['chinext'].iloc[i] / (df['chinext'].iloc[i-1] + 1e-9)) - 1.0
        is_panic_day = (as300_r1 < -0.012) or (chinext_r1 < -0.022)
        if is_panic_day:
            worst_drop = min(as300_r1, chinext_r1 * 0.65)
            vol_pen = float(np.clip(1.0 + worst_drop * 18.0, 0.35, 0.85))
            s_vol_abs = s_vol_abs * vol_pen
            if v_ratio_5d > 1.05:
                s_vol_mom = 0.0
            else:
                s_vol_mom = s_vol_mom * vol_pen

        # 对称趋势动量 (30分)：沪深300 偏离20MA (15) + 创业板 偏离20MA (15)
        as300_bias20 = (df['as300'].iloc[i] / (as300_ma20.iloc[i] + 1e-9)) - 1.0 if pd.notna(as300_ma20.iloc[i]) else 0.0
        chinext_bias20 = (df['chinext'].iloc[i] / (chinext_ma20.iloc[i] + 1e-9)) - 1.0 if pd.notna(chinext_ma20.iloc[i]) else 0.0
        s_cn_trend = score_linear(as300_bias20, -0.05, 0.05, 15, reverse=False) + score_linear(chinext_bias20, -0.07, 0.07, 15, reverse=False)

        # 动态红利 ERP (20分) & 汇率阀门 (15分)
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

    # v2.6 港股阀门：边际松绑触发 (TIPS 跌破 20MA + HKD < 7.82 + 恒指 > 20MA)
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
        hk_valve, hk_code = "🟡 离岸紧箍下的反弹 (仅限观察仓低吸·莫追高)", "YLW"
    else:
        hk_valve, hk_code = "⚖️ 港股磨底观望 (盯TIPS破20MA与HKD<7.82)", "NEU"

    cn_details = {
        "erp_bps": latest_erp_bps, "hk_valve": hk_valve, "hk_code": hk_code,
        "is_panic_vol": latest_panic_vol, "tips_easing": tips_easing, "tips_ma20": tips_ma20_last,
        "s_nl": latest_s_nl, "s_tips": latest_s_tips, "s_cg": latest_s_cg
    }
    return df, latest_cn_score, round(effective_turnover, 2), cn_details

def apply_table_style(df_in, color_fn, subset_cols):
    styler = df_in.style
    return styler.map(color_fn, subset=subset_cols) if hasattr(styler, "map") else styler.applymap(color_fn, subset=subset_cols)

def color_xray_cell(val):
    s = str(val)
    if any(k in s for k in ["稳健吸筹", "强势吸筹", "真阳", "水上回踩", "顺风"]):
        return 'color: #00ffcc; font-weight: bold;'
    elif any(k in s for k in ["点火", "强反抽", "水下回踩", "抗跌企稳", "低位政策脉冲", "低位脉冲", "脉冲后回调", "脉冲回调"]):
        return 'color: #FFD700; font-weight: bold;'
    elif any(k in s for k in ["过热", "砸盘", "急杀", "天花板", "冷却期", "动量衰减", "逆势抗跌", "颈线", "反抽20MA", "⚠️"]):
        return 'color: #FF8C00; font-weight: bold;'
    elif any(k in s for k in ["失血", "出逃", "派发"]):
        return 'color: #FF3131; font-weight: bold;'
    return 'color: #ccc;'

# ==============================================================================
# 7. 主程序执行与顶部双核状态机 (v2.6 共振熔断，恢复红灯权威)
# ==============================================================================
try:
    df_raw, report, sofr_meta = fetch_and_sync_data()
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

    # v2.6 跨市场共振休克熔断 (杜绝单因子狼来了！)
    is_real_shock = (
        (vix_val >= 32.0) or
        (sofr_val >= 15.0) or
        (sofr_val >= 8.0 and (vix_val >= 25.0 or move_val >= 110.0 or spread_val >= 480.0)) or
        (sofr_val >= 5.0 and (vix_val >= 28.0 or move_val >= 115.0))
    )
    is_pipe_friction = (not is_real_shock) and (sofr_val >= 5.0)

    if is_real_shock:
        banner_icon, banner_zone, zone_code = "🚨", "海外流动性休克警报 (跨市场共振熔断)", "SHOCK"
        banner_action = f"SOFR({sofr_val:+.1f}bps, {sofr_label})与波动率(VIX {vix_val:.1f}/MOVE {move_val:.1f})触发真实跨洋休克！暂停场外右侧申购，收缩仓位至现金。"
        border_col = "#FF3131"
    elif is_pipe_friction:
        cn_mood = "扩张" if cn_score >= 65 else ("存量震荡" if cn_score >= 45 else "枯水防御")
        banner_icon, banner_zone, zone_code = "🟠", f"美元管网高压 ({sofr_label}) · 本土{cn_mood}", "PIPE"
        banner_action = f"SOFR({sofr_val:+.1f}bps)偏紧但VIX({vix_val:.1f})/MOVE({move_val:.1f})未恐慌，属非系统性管网高压（无需恐慌清仓主线）。本土活水({cn_score:.1f})，严禁追高、死守30%~40%现金后军。"
        border_col = "#FF8C00"
    elif cn_score >= 65:
        banner_icon, banner_zone, zone_code = "🟢", "本土活水扩张区 (进攻+现金做多窗口)", "BULL"
        banner_action = f"A股量能({eff_turnover:.2f}万亿)与趋势健康，本土总分({cn_score:.1f})走强！正兵围绕『🎯水上回踩10/20MA』在15:00前分批吸气，切忌买在乖离>8%脉冲日。"
        border_col = "#00ffcc"
    elif cn_score >= 45:
        banner_icon, banner_zone, zone_code = "🟡", "结构性存量博弈区 (买阴不买阳 / 严防7天套牢)", "CHOP"
        banner_action = f"本土总分({cn_score:.1f}，较前日{cn_score_delta:+.1f})处于存量轮动，全球GSMI({us_gsmi:.1f})。场外基金有7天锁定期，严禁偏离10MA >5%追申购，坚持回踩缩量低吸。"
        border_col = "#FFD700"
    else:
        banner_icon, banner_zone, zone_code = "❄️", "本土枯水窒息区 (现金为王防御模式)", "BEAR"
        banner_action = f"A股量能萎缩且趋势承压(本土得分{cn_score:.1f})。严控仓位上限，保持高比例现金等待缩量冰点。"
        border_col = "#ff6b6b"

    status_placeholder.markdown(f"""
    <div style='padding: 12px 18px; border-radius: 6px; border-left: 6px solid {border_col}; border-top: 1px solid #333; border-right: 1px solid #333; border-bottom: 1px solid #333; background-color: #161922; margin-bottom: 12px;'>
        <div style='display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap;'>
            <h4 style='margin:0; color: #fff;'>{banner_icon} {latest_date} 双核状态：{banner_zone}</h4>
            <span style='color: #00ffcc; font-weight: bold; font-size: 15px;'>
                🌊 本土活水: {cn_score:.1f}/100 ({cn_score_delta:+.1f}) &nbsp;|&nbsp; 🌎 全球GSMI: {us_gsmi:.1f}/100 &nbsp;|&nbsp; 🩸 SOFR-IORB: {sofr_val:+.1f}bps ({sofr_label})
            </span>
        </div>
        <p style='margin: 6px 0 0 0; font-size: 14px; color: #ccc;'>⚡ <strong>首席风险官执行指令：</strong>{banner_action}</p>
    </div>
    """, unsafe_allow_html=True)

    base_as300 = df['as300'].ffill().dropna()

    # ==============================================================================
    # 8. 顶部全局快捷区：数据源审计 & 战报双模式导出 (AI 极简协议 / 人类阅读版)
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
                with st.spinner("正在极速聚合全市场 20 探头与四大权重估价..."):
                    if "xray_records" not in st.session_state:
                        recs = []
                        for s_name, tkr in SECTOR_MAP.items():
                            r_obj = analyze_etf_unified(tkr, base_as300, ma_period=200, fetch_leader=False)
                            if r_obj:
                                r_obj["sector_name"] = s_name
                                recs.append(r_obj)
                        st.session_state["xray_records"] = recs

                    recs = st.session_state.get("xray_records", [])
                    recs_sorted = sorted(recs, key=lambda x: x["rs_20d"], reverse=True)
                    top5, bot3 = recs_sorted[:5], recs_sorted[-3:]
                    sweet_spots = [r for r in recs_sorted if any(k in r["micro_mirror"] for k in ["水上回踩", "真阳起跑"])]
                    warnings = [r for r in recs_sorted if any(k in r["micro_mirror"] for k in ["过热", "脉冲", "派发", "冷却期", "反抽20MA"])]

                    rec_map = {r["ticker"]: r for r in recs}
                    sg_corr_val, sg_win_short, pair_corr_str = None, "-", ""
                    if "159566.SZ" in rec_map and "159326.SZ" in rec_map:
                        p_df = pd.DataFrame({
                            "储能": rec_map["159566.SZ"]["df"]["Close"],
                            "电网": rec_map["159326.SZ"]["df"]["Close"]
                        }).ffill().dropna()
                        if len(p_df) > 25:
                            sg_corr_val = float(p_df.pct_change().dropna().tail(60).corr().iloc[0, 1])
                            ratio_sg = p_df["储能"] / p_df["电网"]
                            sg_above20 = float(ratio_sg.iloc[-1]) >= float(ratio_sg.rolling(20).mean().iloc[-1])
                            sg_win_short = "STOR" if sg_above20 else "GRID"
                            pair_corr_str = f"储能/电网60日相关性 `{sg_corr_val:.2f}` | 抽血方向 `{'储能占优(>20MA)' if sg_above20 else '电网占优(<20MA)'}`"

                    if "AI 极简协议版" in export_mode:
                        # v2.6 AI 原生极简 KV + 去重 CSV 协议 (零信息损失，省 ~75% Token)
                        tips_dir = "<20M" if cn_details["tips_easing"] else ">20M"
                        panic_flag = "!PANIC" if cn_details["is_panic_vol"] else ""
                        sg_tag = f"|SG={sg_corr_val:.2f}:{sg_win_short}" if sg_corr_val is not None else ""
                        lines = [
                            f"#GSMI2.6 {bj_now_global.strftime('%y%m%d-%H%M')} [{zone_code}]",
                            f"M:CN={cn_score:.1f}({cn_score_delta:+.1f}),TO={eff_turnover:.2f}{panic_flag},CNY={latest.get('cny',0):.4f},ERP={cn_details['erp_bps']:.0f}|US={us_gsmi:.1f},NL={latest['nl']:.2f},TIPS={latest['tips']:.2f}({tips_dir}),DXY={latest['dxy']:.2f},HKD={latest['hkd']:.4f},SOFR={sofr_val:+.1f}({sofr_label}),VIX={vix_val:.1f},MV={move_val:.1f},HY={spread_val:.0f},FMS={fms_cash:.1f}|HK={cn_details['hk_code']}{sg_tag}",
                            "#W:tkr,1d,est,r20,r5,b10,b20,b50,vr,st,top4"
                        ]
                        w_set = set()
                        for _, w_tkr in MY_WATCHLIST:
                            w_set.add(w_tkr)
                            r = rec_map.get(w_tkr) or analyze_etf_unified(w_tkr, base_as300, ma_period=200, fetch_leader=False)
                            if r:
                                t_short = w_tkr.split(".")[0]
                                est_s = f"{r['basket_est_pct']:+.2f}" if r["basket_est_pct"] is not None else "-"
                                lines.append(
                                    f"{t_short},{r['ret_1d']*100:+.2f},{est_s},{r['rs_20d']*100:+.1f},{r['rs_5d']*100:+.1f},{r['bias_10']*100:+.1f},{r['bias_20']*100:+.1f},{r['bias_50']*100:+.1f},{r['vr']:.2f},{r['st_code']},{r['compact_top4']}"
                                )

                        lines.append("#X:g,tkr,1d,est,r20,r5,b10,b50,vr,st")
                        seen_x = set(w_set)
                        for grp_tag, grp_list in [("T", top5), ("S", sweet_spots), ("A", warnings[:7]), ("B", bot3)]:
                            for r in grp_list:
                                if r["ticker"] in seen_x:
                                    continue
                                seen_x.add(r["ticker"])
                                t_short = r["ticker"].split(".")[0]
                                est_s = f"{r['basket_est_pct']:+.1f}" if r["basket_est_pct"] is not None else "-"
                                lines.append(
                                    f"{grp_tag},{t_short},{r['ret_1d']*100:+.2f},{est_s},{r['rs_20d']*100:+.1f},{r['rs_5d']*100:+.1f},{r['bias_10']*100:+.1f},{r['bias_50']*100:+.1f},{r['vr']:.2f},{r['st_code']}"
                                )
                        st.session_state["ai_brief_text"] = "\n".join(lines)
                        st.session_state["ai_brief_lang"] = "text"
                    else:
                        # 人类阅读版 Markdown
                        panic_txt = " [⚠️暴跌放量已折损]" if cn_details["is_panic_vol"] else ""
                        tips_txt = "🟢破20MA松绑" if cn_details["tips_easing"] else "🔴站20MA高压"
                        lines = [
                            f"### 🏹 GSMI v2.6 尾盘作战简报 ({bj_now_global.strftime('%Y-%m-%d %H:%M')} 北京时间)",
                            f"- **战时状态**: {banner_zone}",
                            f"- **本土双核**: 活水 `{cn_score:.1f}` ({cn_score_delta:+.1f}) | 预计成交 `{eff_turnover:.2f}万亿`{panic_txt} | CNY `{latest.get('cny',0):.4f}` | ERP `+{cn_details['erp_bps']:.0f}bps`",
                            f"- **全球底盘**: GSMI `{us_gsmi:.1f}` | NL `{latest['nl']:.2f}T` | 10Y TIPS `{latest['tips']:.2f}%` ({tips_txt}) | DXY `{latest['dxy']:.2f}` | HKD `{latest['hkd']:.4f}` | SOFR-IORB `{sofr_val:+.1f}bps ({sofr_label})` | VIX `{vix_val:.1f}` / MOVE `{move_val:.1f}` | FMS `{fms_cash}%`",
                            f"- **港股阀门**: {cn_details['hk_valve']}",
                        ]
                        if pair_corr_str:
                            lines.append(f"- **算电内战**: {pair_corr_str}")

                        lines.append("\n**1. 核心观察池 (强制追踪 · 含四大权重净值校验)**")
                        for w_name, w_tkr in MY_WATCHLIST:
                            r = rec_map.get(w_tkr) or analyze_etf_unified(w_tkr, base_as300, ma_period=200, fetch_leader=False)
                            if r:
                                b_txt = f" | {r['basket_detail']}" if r['basket_detail'] != "-" else ""
                                lines.append(f"- `{w_tkr}` {w_name} | 场内 `{r['ret_1d']*100:+.2f}%`{b_txt} | RS20 `{r['rs_20d']*100:+.1f}%` / RS5 `{r['rs_5d']*100:+.1f}%` | 10MA `{r['bias_10']*100:+.1f}%` / 20MA `{r['bias_20']*100:+.1f}%` / 50MA `{r['bias_50']*100:+.1f}%` | VR `{r['vr']:.2f}` | {r['micro_mirror']}")

                        lines.append("\n**2. 20大行业 X光·领涨 Top 5 (按20日RS)**")
                        for r in top5:
                            dist_tag = f" (估{r['basket_est_pct']:+.1f}%⚠️)" if r["is_distorted"] else ""
                            lines.append(f"- `{r['ticker']}` {r['sector_name'].split(' ')[1]} | 今日 `{r['ret_1d']*100:+.2f}%`{dist_tag} | RS20 `{r['rs_20d']*100:+.1f}%` / RS5 `{r['rs_5d']*100:+.1f}%` | 10MA `{r['bias_10']*100:+.1f}%` / 50MA `{r['bias_50']*100:+.1f}%` | VR `{r['vr']:.2f}` | {r['micro_mirror']}")

                        lines.append("\n**3. 甜点/起跑候选**")
                        if sweet_spots:
                            for r in sweet_spots:
                                lines.append(f"- `{r['ticker']}` {r['sector_name'].split(' ')[1]} | 今日 `{r['ret_1d']*100:+.2f}%` | 10MA `{r['bias_10']*100:+.1f}%` | VR `{r['vr']:.2f}` | {r['micro_mirror']}")
                        else:
                            lines.append("- 今日暂无标准水上回踩/真阳起跑标的")

                        lines.append("\n**4. 警报异动 & 失血垫底 Bottom 3**")
                        for r in warnings[:7]:
                            lines.append(f"- [警报] `{r['ticker']}` {r['sector_name'].split(' ')[1]} | 今日 `{r['ret_1d']*100:+.2f}%` | 10MA `{r['bias_10']*100:+.1f}%` | VR `{r['vr']:.2f}` | {r['micro_mirror']}")
                        for r in bot3:
                            lines.append(f"- [垫底] `{r['ticker']}` {r['sector_name'].split(' ')[1]} | RS20 `{r['rs_20d']*100:+.1f}%` / RS5 `{r['rs_5d']*100:+.1f}%` | {r['fund_state']}")

                        st.session_state["ai_brief_text"] = "\n".join(lines)
                        st.session_state["ai_brief_lang"] = "markdown"

            if "ai_brief_text" in st.session_state:
                st.code(st.session_state["ai_brief_text"], language=st.session_state.get("ai_brief_lang", "text"))

    # ==============================================================================
    # 9. 四大核心作战室 (极简清爽版)
    # ==============================================================================
    tabs = st.tabs([
        "🌊 1. 全球与本土宏观总闸",
        "🔭 2. 行业 ETF 全息 X光",
        "🎯 3. 猎杀雷达与场外时机",
        "⚖️ 4. 双雄对决与正交沙盘"
    ])

    # ------------------------------------------------------------------------------
    # TAB 1: 全球与本土宏观总闸
    # ------------------------------------------------------------------------------
    with tabs[0]:
        nl_ma_last = float(df['nl'].rolling(20).mean().iloc[-1])

        st.markdown("##### 🌐 第一轨：美元水源、重力与系统血压 (v2.6 平滑校准版)")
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
            if is_real_shock:
                bp_str = f"🚨 跨市场共振休克 ({sofr_label})"
            elif is_pipe_friction:
                bp_str = f"🟠 管网高压·未恐慌 ({sofr_label})"
            elif sofr_val > 0:
                bp_str = f"🟡 温和正压 ({sofr_label})"
            else:
                bp_str = f"🟢 负压安全 ({sofr_label})"
            st.markdown(f"<div class='card-box'><div class='card-title'>🩸 系统血压 (SOFR-IORB)</div><div class='card-val'>{sofr_val:+.1f} bps</div><div class='card-sub'>{bp_str} | VIX {vix_val:.1f} / MOVE {move_val:.1f}</div></div>", unsafe_allow_html=True)

        st.markdown("##### 🏮 第二轨：本土活水、在岸汇率与港股松绑开关")
        r2c1, r2c2, r2c3, r2c4 = st.columns(4)
        with r2c1:
            if cn_details["is_panic_vol"]:
                vol_tag = "⚠️ 恐慌暴跌放量(已折损)"
            else:
                vol_tag = "🔥 投机起风区" if eff_turnover >= 1.85 else ("⚖️ 存量温饱区" if eff_turnover >= 1.45 else "❄️ 枯水窒息")
            cny_val = float(latest.get('cny', 6.70))
            mode_tag = "手动" if cn_turnover_manual > 0 else report.get("CN_Turnover", "U型折算").replace("✅", "").strip("()")
            st.markdown(f"<div class='card-box'><div class='card-title'>🌊 A股成交({mode_tag}) & 在岸CNY</div><div class='card-val'>{eff_turnover:.2f}万亿 <span style='font-size:15px;color:#00ffcc;'>| {cny_val:.4f}</span></div><div class='card-sub'>{vol_tag} | ERP: +{cn_details['erp_bps']:.0f}bps</div></div>", unsafe_allow_html=True)
        with r2c2:
            hsi_val = float(latest.get('hsi', 0))
            st.markdown(f"<div class='card-box'><div class='card-title'>🇭🇰 港股松绑阀门 (恒指 {hsi_val:,.0f})</div><div class='card-val' style='font-size:15px;margin-top:4px;'>{cn_details['hk_valve']}</div><div class='card-sub'>绿灯条件：TIPS&lt;20MA + HKD&lt;7.82 + 恒指&gt;20MA</div></div>", unsafe_allow_html=True)
        with r2c3:
            cg_ma = float(df['cg_ratio'].rolling(200).mean().iloc[-1])
            cg_str = "🟢 站上200MA (实体复苏)" if latest['cg_ratio'] > cg_ma else "🟡 低于200MA (减速防御)"
            st.markdown(f"<div class='card-box'><div class='card-title'>🪙 铜金比 (实体防线)</div><div class='card-val'>{latest['cg_ratio']:.4f}</div><div class='card-sub'>{cg_str} | 平滑得分: {cn_details['s_cg']}/15</div></div>", unsafe_allow_html=True)
        with r2c4:
            yc_val = float(latest.get('yield_curve', 0))
            fms_str = "🔴 极度拥挤(<3.5%)" if fms_cash < 3.5 else ("🟢 现金充裕" if fms_cash >= 4.5 else "⚖️ 中性")
            st.markdown(f"<div class='card-box'><div class='card-title'>🗳️ FMS 现金 & 美债 2s10s</div><div class='card-val'>{fms_cash:.1f}% <span style='font-size:15px;color:#aaa;'>| 2s10s {yc_val:+.2f}%</span></div><div class='card-sub'>{fms_str}</div></div>", unsafe_allow_html=True)

        with st.expander("🧩 辅助宏观气象 (BTC 28日投机情绪 & TGA 财政日历)", expanded=False):
            t_msg, t_gap, _ = get_tga_forecast(float(latest['tga']) / 1000.0, tga_target)
            btc_ret = df['btc'].pct_change().dropna() * 100
            pos_days = len(btc_ret.tail(28)[btc_ret.tail(28) > 0])
            st.write(f"⚡ **BTC 28日上涨天数**：`{pos_days}/28天` | 🏦 **TGA 当前余额**：`${float(latest['tga'])/1000:.0f}B`（距季末目标 `${tga_target}B` 差 `{t_gap:+.0f}B`，周期判断：{t_msg}）")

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
        st.subheader("🔭 20 大行业 ETF 全息 X光扫描")
        c_base1, c_base2 = st.columns([1, 2])
        with c_base1:
            baseline = st.selectbox("对标基准", ["沪深300 (510300.SS)", "纳斯达克 (QQQ)"])
            baseline_ticker = "510300.SS" if "沪深300" in baseline else "QQQ"
        with c_base2:
            st.write("")
            run_xray = st.button("📡 启动 20 大行业实时全息扫描", use_container_width=True)

        if run_xray:
            with st.spinner("正在通过腾讯直连极速扫描 20 大行业探头..."):
                base_raw, _ = get_etf_data_v3(baseline_ticker, days=260)
                if base_raw.empty:
                    st.error(f"基准 {baseline_ticker} 数据抓取失败。")
                else:
                    base_data = base_raw['Close'].ffill().dropna()
                    recs, rows = [], []
                    for s_name, ticker in SECTOR_MAP.items():
                        r = analyze_etf_unified(ticker, base_data, ma_period=200, fetch_leader=False)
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
                            ret_disp = f"{r['ret_1d']*100:+.2f}% (估{r['basket_est_pct']:+.1f}%⚠️)" if r["is_distorted"] else f"{r['ret_1d']*100:+.2f}%"
                            rows.append({
                                "行业板块": s_name, "代码": ticker, "数据": r["fresh_tag"],
                                "今日涨跌": ret_disp,
                                "二维资金状态": r["fund_state"],
                                "微观量价照妖镜": r["micro_mirror"],
                                "RS 20日": r["rs_20d"], "RS 5日": f"{r['rs_5d']*100:+.1f}%",
                                "10MA / 50MA": f"{r['bias_10']*100:+.1f}% / {r['bias_50']*100:+.1f}%",
                                "智能VR": vr_disp
                            })
                    st.session_state["xray_records"] = recs
                    res_df = pd.DataFrame(rows)
                    res_df['sort_key'] = pd.to_numeric(res_df['RS 20日'], errors='coerce').fillna(-999.0)
                    res_df = res_df.sort_values(by="sort_key", ascending=False).drop(columns=['sort_key'])
                    res_df['RS 20日'] = res_df['RS 20日'].apply(lambda x: f"{x*100:+.1f}%" if isinstance(x, float) and x != -999.0 else "-")
                    st.session_state["xray_df"] = res_df

        if "xray_df" in st.session_state:
            st.dataframe(
                apply_table_style(st.session_state["xray_df"], color_xray_cell, ['今日涨跌', '二维资金状态', '微观量价照妖镜']),
                use_container_width=True, height=720
            )
            st.caption("注：仅当场内 ETF 发生涨停/折溢价失真时，『今日涨跌』才会亮出 `(估X%⚠️)`；『🧱无量反抽20MA遇阻』代表下方缩量反弹撞压，严禁当成回踩支撑误买。")
        else:
            st.info("👆 点击上方按钮执行扫描（腾讯直连，通常 3~5 秒完成）。")

    # ------------------------------------------------------------------------------
    # TAB 3: 猎杀雷达与场外时机
    # ------------------------------------------------------------------------------
    with tabs[2]:
        st.subheader("🎯 猎杀雷达：场外 15:00 前时机与龙头扳机")
        ma_period = st.radio("🔭 主引力均线焦距", options=[20, 50, 60, 120, 200], index=4, horizontal=True)

        default_snipers = ['159558.SZ', '513050.SS', '516620.SS', '159992.SZ', '512400.SS', '159870.SZ']
        sniper_cols = st.columns(6)
        sniper_tickers, manual_ma = [], {}
        for i in range(6):
            val = sniper_cols[i].text_input(f"观察槽位 {i+1}", default_snipers[i], key=f"sniper_{i}")
            if val:
                if ":" in val:
                    parts = val.split(":")
                    tkr = parts[0].strip()
                    sniper_tickers.append(tkr)
                    try:
                        manual_ma[tkr] = float(parts[1].strip())
                    except Exception:
                        pass
                else:
                    sniper_tickers.append(val.strip())

        sniper_rows, basket_details = [], []
        for t in sniper_tickers:
            res = analyze_etf_unified(t, base_as300, ma_period=ma_period, manual_ma_val=manual_ma.get(t), fetch_leader=True)
            if res is None:
                sniper_rows.append({"标的": t, "数据": "❌", "场内涨跌": "-", "权重估": "-", "10MA / 20MA": "-", "50MA": "-", "智能VR": "-", "🔔 龙头扳机": "-", "场外15:00前时机指令": "❌ 数据不足"})
            else:
                vr_s = f"{res['vr']:.2f}*" if res['is_extrap'] else f"{res['vr']:.2f}"
                sniper_rows.append({
                    "标的": t, "数据": res["fresh_tag"],
                    "场内涨跌": f"{res['ret_1d']*100:+.2f}%",
                    "权重估": res["basket_short"],
                    "10MA / 20MA": f"{res['bias_10']*100:+.1f}% / {res['bias_20']*100:+.1f}%",
                    "50MA": f"{res['bias_50']*100:+.1f}%",
                    "智能VR": vr_s, "🔔 龙头扳机": res["leader_str"],
                    "场外15:00前时机指令": res["otc_cmd"]
                })
                if res["basket_detail"] != "-":
                    basket_details.append(f"**{t}**：{res['basket_detail']}")

        if sniper_rows:
            st.dataframe(
                apply_table_style(pd.DataFrame(sniper_rows), color_xray_cell, ['权重估', '场外15:00前时机指令']),
                use_container_width=True
            )
            if basket_details:
                with st.expander("🔍 展开查看四大权重股实时明细 (防折溢价失真校验)", expanded=False):
                    for bd in basket_details:
                        st.markdown(f"- {bd}")

        st.write("---")
        st.markdown("#### 🔍 单项代理标的均线 (10/20/50/200MA) 与相对沪深300 RS 双轨透视")
        audit_ticker = st.text_input("输入要深度透视的代理 ETF 代码", "159558.SZ", key="single_v26")
        if audit_ticker:
            clean_tkr = audit_ticker.strip()
            a_res = analyze_etf_unified(clean_tkr, base_as300, ma_period=200, fetch_leader=False)
            if a_res is not None:
                a_close = a_res["df"]['Close'].ffill().dropna()
                vr_tag = f"{a_res['vr']:.2f} (U型折算)" if a_res['is_extrap'] else f"{a_res['vr']:.2f}"
                rs_df_s = pd.DataFrame({'target': a_close, 'base': base_as300}).ffill().dropna()
                rs_ratio = rs_df_s['target'] / rs_df_s['base']

                p_col1, p_col2 = st.columns(2)
                with p_col1:
                    st.markdown(f"##### 📈 {clean_tkr} 价格与均线 (智能VR: {vr_tag} | {a_res['fresh_tag']})")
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
                "1. 奇正核心对决：半导体设备 (159558.SZ) vs 中概互联 (513050.SS)",
                "2. 科技内外循环：半导体设备 (159558.SZ) vs 费城半导体 (SOXX)",
                "3. 算电基建内战：储能电池 (159566.SZ) vs 电网设备 (159326.SZ)",
                "4. 内需与科技对决：消费白酒 (512690.SS) vs 半导体设备 (159558.SZ)",
                "5. 自由定制对决：手动输入任意两个代码"
            ],
            horizontal=False
        )

        preset_dict = {
            "1.": ("159558.SZ", "513050.SS", "现役正兵·半导体设备", "预备正兵·中概互联"),
            "2.": ("159558.SZ", "SOXX", "国产半导体设备", "美股费城半导体"),
            "3.": ("159566.SZ", "159326.SZ", "储能电池", "电网设备"),
            "4.": ("512690.SS", "159558.SZ", "消费白酒", "半导体设备")
        }
        def_a, def_b, name_a, name_b = preset_dict.get(preset_mode[:2], ("159558.SZ", "513050.SS", "标的 A", "标的 B"))

        col_ab1, col_ab2 = st.columns(2)
        ticker_a = col_ab1.text_input(f"⚔️ 对决方 A ({name_a})", value=def_a)
        ticker_b = col_ab2.text_input(f"🛡️ 对决方 B ({name_b})", value=def_b)

        if ticker_a and ticker_b:
            df_a, _ = get_etf_data_v3(ticker_a.strip(), days=220)
            df_b, _ = get_etf_data_v3(ticker_b.strip(), days=220)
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
        st.subheader("🕸️ 跨产业正交沙盘：相关性防坍塌体检")
        col_p1, col_p2 = st.columns(2)
        off_input = col_p1.text_input("⚔️ 正兵与预备正兵 (逗号分隔)", value="159558.SZ, 513050.SS")
        def_input = col_p2.text_input("🔭 备选与奇兵观察池 (逗号分隔)", value="516620.SS, 159992.SZ, 512400.SS, 159870.SZ, 159326.SZ")

        off_list = [x.strip() for x in off_input.split(",") if x.strip()]
        def_list = [x.strip() for x in def_input.split(",") if x.strip()]
        all_port = list(dict.fromkeys(off_list + def_list))

        if len(all_port) > 1:
            c_dict = {}
            for ct in all_port:
                t_df, _ = get_etf_data_v3(ct, days=90)
                if not t_df.empty:
                    c_dict[ct] = t_df['Close']
            if len(c_dict) > 1:
                corr_m = pd.DataFrame(c_dict).ffill().dropna().pct_change().dropna().tail(60).corr()
                fig_corr = go.Figure(data=go.Heatmap(
                    z=corr_m.values, x=corr_m.columns, y=corr_m.columns,
                    colorscale='RdBu', zmin=-1, zmax=1,
                    text=np.round(corr_m.values, 2), texttemplate="%{text}"
                ))
                fig_corr.update_layout(height=360, template="plotly_dark", margin=dict(l=10, r=10, t=20, b=10))
                st.plotly_chart(fig_corr, use_container_width=True)

except Exception as e:
    st.error(f"系统运行中发生错误: {e}")

st.markdown("---")
st.caption("🏹 GSMI Dual-Core v2.6 | 平滑双核 · TIPS20MA拐点 · 暴跌量能折损 · 20MA方向辨识 · AI极简省流协议")
