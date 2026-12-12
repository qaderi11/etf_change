"""ETF 三轨日线数据与单位净值下载缓存（C3 多国宽基生产版）。

数据源：
- 后复权日线（hfq）：腾讯财经优先，失败回退 akshare/东方财富 -> data/{code}.csv
- 不复权日线与成交额（raw+amount）：腾讯财经优先（amount = volume * 100 * close），
  失败回退 akshare/东方财富或新浪 -> data/raw_{code}.csv
- 历史单位净值（unit_nav）：东方财富 pingzhongdata 优先，失败回退 lsjz -> data/nav_{code}.csv
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import time

import numpy as np
import pandas as pd
import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT, "data")
os.makedirs(DATA_DIR, exist_ok=True)
TZ_CN = dt.timezone(dt.timedelta(hours=8))

# code -> (简称, 类别)
UNIVERSE: dict[str, tuple[str, str]] = {
    "512890": ("红利低波", "A股"),
    "510300": ("沪深300", "A股"),
    "159915": ("创业板", "A股"),
    "512100": ("中证1000", "A股"),
    "159920": ("恒生ETF", "港股"),
    "513130": ("恒生科技", "港股"),
    "513500": ("标普500", "美股"),
    "513100": ("纳指100", "美股"),
    "513030": ("德国DAX", "欧日"),
    "513520": ("日经225", "欧日"),
    "159985": ("豆粕期货", "商品"),
    "159980": ("有色期货", "商品"),
    "159981": ("能化期货", "商品"),
    "518880": ("黄金ETF", "黄金"),
    "511010": ("五年国债", "国债"),
    "511260": ("十年国债", "国债"),
}

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"


def _tencent_symbol(code: str) -> str:
    return ("sh" if code.startswith(("5", "6")) else "sz") + code


def _safe_end_date() -> str:
    """若当前处于交易日盘中(北京时间15:30前)，截断至上一自然日，避免未收盘 K 线。"""
    now = dt.datetime.now(TZ_CN)
    if now.weekday() < 5 and (now.hour, now.minute) < (15, 30):
        return (now.date() - dt.timedelta(days=1)).strftime("%Y-%m-%d")
    return now.date().strftime("%Y-%m-%d")


def fetch_tencent(code: str, start: str = "2013-10-01", adjust: str = "hfq") -> pd.DataFrame:
    """腾讯日线分页抓取，支持 hfq（默认）、qfq 与 raw（不复权，自动附带成交额估算 amount）。"""
    if adjust not in ("hfq", "qfq", "raw"):
        raise ValueError(f"不支持的复权模式: {adjust}")
    sym = _tencent_symbol(code)
    url = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"
    end_limit = _safe_end_date()
    end = end_limit
    rows: list[list] = []
    suffix = "" if adjust == "raw" else adjust

    for _ in range(35):
        payload = None
        last_exc: Exception | None = None
        for attempt in range(3):
            try:
                param = {"param": f"{sym},day,{start},{end},640,{suffix}"}
                r = requests.get(url, params=param, headers={"User-Agent": UA}, timeout=20)
                r.raise_for_status()
                payload = r.json()["data"][sym]
                break
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                time.sleep(0.5 * (attempt + 1))
        if payload is None:
            raise RuntimeError(f"腾讯行情抓取失败 {code} ({adjust}): {last_exc}")

        if adjust == "hfq":
            k = payload.get("hfqday") or payload.get("day") or []
        elif adjust == "qfq":
            k = payload.get("qfqday") or payload.get("day") or []
        else:
            k = payload.get("day") or []
        if not k:
            break
        rows = k + rows
        first = k[0][0]
        if first <= start or len(k) < 10:
            break
        nxt = (pd.Timestamp(first) - pd.Timedelta(days=1)).strftime("%Y-%m-%d")
        if nxt >= end:
            break
        end = nxt
        time.sleep(0.2)

    cleaned = [row[:6] for row in rows if len(row) >= 6]
    if not cleaned:
        raise ValueError(f"腾讯行情无有效数据: {code} ({adjust})")
    df = pd.DataFrame(cleaned, columns=["date", "open", "close", "high", "low", "volume"])
    df["date"] = pd.to_datetime(df["date"])
    for c in ["open", "close", "high", "low", "volume"]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    if adjust == "raw":
        # 腾讯日线 volume 单位为手（100 份），不复权 close × volume × 100 即日成交额（元）
        df["amount"] = df["volume"] * 100.0 * df["close"]
    df = df[(df["date"] >= pd.Timestamp(start)) & (df["date"] <= pd.Timestamp(end_limit))]
    df = df.dropna(subset=["close"]).drop_duplicates("date").sort_values("date")
    return df.reset_index(drop=True)


def fetch_akshare(code: str, adjust: str = "hfq", start: str = "20131001") -> pd.DataFrame:
    """akshare 回退抓取日线，支持 hfq / qfq / raw（含成交额 amount）。"""
    import akshare as ak

    end_iso = _safe_end_date()
    end_str = end_iso.replace("-", "")
    start_str = start.replace("-", "")
    start_iso = f"{start_str[:4]}-{start_str[4:6]}-{start_str[6:8]}"
    adj_arg = "" if adjust == "raw" else adjust

    try:
        df = ak.fund_etf_hist_em(
            symbol=code, period="daily", start_date=start_str, end_date=end_str, adjust=adj_arg
        )
        cols_map = {
            "日期": "date",
            "开盘": "open",
            "收盘": "close",
            "最高": "high",
            "最低": "low",
            "成交量": "volume",
            "成交额": "amount",
        }
        df = df.rename(columns=cols_map)
        keep = ["date", "open", "close", "high", "low", "volume"]
        if adjust == "raw" and "amount" in df.columns:
            keep.append("amount")
        out = df[keep].copy()
    except Exception:
        if adjust != "raw":
            raise
        df = ak.fund_etf_hist_sina(symbol=_tencent_symbol(code))
        keep = ["date", "open", "close", "high", "low", "volume", "amount"]
        out = df[[c for c in keep if c in df.columns]].copy()

    out["date"] = pd.to_datetime(out["date"])
    for c in [col for col in ["open", "close", "high", "low", "volume", "amount"] if col in out.columns]:
        out[c] = pd.to_numeric(out[c], errors="coerce")
    if adjust == "raw" and "amount" not in out.columns:
        out["amount"] = out["volume"] * 100.0 * out["close"]
    out = out[(out["date"] >= pd.Timestamp(start_iso)) & (out["date"] <= pd.Timestamp(end_iso))]
    return out.dropna(subset=["close"]).drop_duplicates("date").sort_values("date").reset_index(drop=True)


def fetch_unit_nav(code: str, start: str = "2013-10-01") -> pd.DataFrame:
    """抓取场内 ETF 历史单位净值（优先 pingzhongdata，失败回退 lsjz 分页 JSON）。"""
    end_iso = _safe_end_date()
    for attempt in range(3):
        try:
            r = requests.get(
                f"https://fund.eastmoney.com/pingzhongdata/{code}.js",
                headers={"User-Agent": UA, "Referer": f"https://fund.eastmoney.com/{code}.html"},
                timeout=20,
            )
            r.raise_for_status()
            m_net = re.search(r"Data_netWorthTrend\s*=\s*(\[.*?\]);", r.text)
            if not m_net:
                raise ValueError("未找到 Data_netWorthTrend")
            arr = json.loads(m_net.group(1))
            if not arr:
                raise ValueError("Data_netWorthTrend 为空")
            records = []
            for item in arr:
                y = item.get("y")
                if y is None:
                    continue
                d = dt.datetime.fromtimestamp(int(item["x"]) / 1000.0, tz=TZ_CN).strftime("%Y-%m-%d")
                records.append({"date": d, "unit_nav": float(y)})
            df = pd.DataFrame(records)
            df["date"] = pd.to_datetime(df["date"])
            df = df[(df["date"] >= pd.Timestamp(start)) & (df["date"] <= pd.Timestamp(end_iso))]
            df = df.dropna(subset=["unit_nav"]).drop_duplicates("date").sort_values("date")
            if not df.empty:
                return df.reset_index(drop=True)
        except Exception:
            time.sleep(0.5 * (attempt + 1))

    url = "https://api.fund.eastmoney.com/f10/lsjz"
    headers = {"User-Agent": UA, "Referer": f"https://fundf10.eastmoney.com/jjjz_{code}.html"}
    records = []
    page = 1
    total_pages = 1
    while page <= total_pages:
        r = requests.get(
            url,
            params={
                "fundCode": code,
                "pageIndex": str(page),
                "pageSize": "20",
                "startDate": start,
                "endDate": end_iso,
            },
            headers=headers,
            timeout=20,
        )
        r.raise_for_status()
        js = r.json()
        if page == 1:
            total = int(js.get("TotalCount", 0))
            total_pages = max(1, (total + 19) // 20)
        items = (js.get("Data") or {}).get("LSJZList") or []
        if not items:
            break
        for it in items:
            records.append({
                "date": it.get("FSRQ"),
                "unit_nav": pd.to_numeric(it.get("DWJZ"), errors="coerce"),
            })
        page += 1
        time.sleep(0.15)

    if not records:
        raise RuntimeError(f"东方财富单位净值抓取失败: {code}")
    df = pd.DataFrame(records)
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df = df[(df["date"] >= pd.Timestamp(start)) & (df["date"] <= pd.Timestamp(end_iso))]
    df = df.dropna(subset=["date", "unit_nav"]).drop_duplicates("date").sort_values("date")
    return df.reset_index(drop=True)


def load_panel(field: str = "close", codes: list[str] | None = None, prefix: str = "") -> pd.DataFrame:
    codes = codes or list(UNIVERSE)
    out = {}
    for code in codes:
        path = os.path.join(DATA_DIR, f"{prefix}{code}.csv")
        if not os.path.exists(path):
            continue
        df = pd.read_csv(path, parse_dates=["date"]).drop_duplicates("date").set_index("date").sort_index()
        if field in df.columns:
            out[code] = pd.to_numeric(df[field], errors="coerce")
    return pd.DataFrame(out).sort_index()


def load_premium_panel(
    calendar: pd.DatetimeIndex,
    codes: list[str],
    lag_days: int = 2,
) -> tuple[pd.DataFrame, dict[str, str | None]]:
    """为跨境/商品 ETF 批量因果计算滞后 lag_days 个交易日参考溢价率: raw_close[T] / unit_nav[T-lag] - 1。"""
    prem_dict: dict[str, pd.Series] = {}
    nav_dates: dict[str, str | None] = {}
    for code in codes:
        raw_path = os.path.join(DATA_DIR, f"raw_{code}.csv")
        nav_path = os.path.join(DATA_DIR, f"nav_{code}.csv")
        if not os.path.exists(raw_path) or not os.path.exists(nav_path):
            prem_dict[code] = pd.Series(np.nan, index=calendar, dtype=float)
            nav_dates[code] = None
            continue
        rdf = pd.read_csv(raw_path, parse_dates=["date"]).drop_duplicates("date").set_index("date").sort_index()
        ndf = pd.read_csv(nav_path, parse_dates=["date"]).drop_duplicates("date").set_index("date").sort_index()
        raw_close = pd.to_numeric(rdf["close"], errors="coerce").reindex(calendar)
        s_nav = pd.to_numeric(ndf["unit_nav"], errors="coerce").dropna()
        if s_nav.empty:
            prem_dict[code] = pd.Series(np.nan, index=calendar, dtype=float)
            nav_dates[code] = None
            continue
        nav_dates[code] = s_nav.index.max().strftime("%Y-%m-%d")
        union_idx = calendar.union(s_nav.index).sort_values()
        nav_causal = s_nav.reindex(union_idx).ffill(limit=5).reindex(calendar)
        nav_lag = nav_causal.shift(lag_days)
        prem_dict[code] = raw_close / nav_lag - 1.0
    return pd.DataFrame(prem_dict, index=calendar), nav_dates


def load_amount_panel(calendar: pd.DatetimeIndex, codes: list[str]) -> pd.DataFrame:
    """加载不复权日成交额（元）面板并对齐交易日历。"""
    amt = load_panel("amount", codes, prefix="raw_")
    return amt.reindex(calendar)
