"""更新 C3 多国宽基生产流水线所需的三轨数据（写入 data/）。

1. 16 只核心 ETF 后复权日线（hfq）：6 大宏观分组 14 只风险/黄金标的 + 2 只国债锚（511010/511260）；
2. 14 只风险/黄金标的的不复权日线与成交额（raw_{code}.csv，用于 PIT 2000万均额与溢价率计算）；
3. 9 只跨境/商品 ETF 的历史单位净值（nav_{code}.csv，用于滞后 2 日 NAV 溢价门控）。

任意必要轨道抓取失败均非零退出，避免用残缺数据覆盖已有缓存。
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from data import DATA_DIR, fetch_akshare, fetch_tencent, fetch_unit_nav  # noqa: E402

OFFENSE_CODES = [
    "512890", "510300", "159915", "512100",  # G1_ASHARE
    "159920", "513130",                      # G2_HK
    "513500", "513100",                      # G3_US
    "513030", "513520",                      # G4_DEV_EXUS
    "159985", "159980", "159981",            # G5_COMMODITY
    "518880",                                # G6_GOLD
]
BOND_CODES = ["511010", "511260"]
ALL_CODES = OFFENSE_CODES + BOND_CODES

NAV_CODES = [
    "159920", "513130",
    "513500", "513100",
    "513030", "513520",
    "159985", "159980", "159981",
]
START_DATE = "2013-10-01"


def _fetch_kline(code: str, adjust: str):
    try:
        df = fetch_tencent(code, start=START_DATE, adjust=adjust)
        if len(df) < 300:
            raise ValueError(f"行数异常 {len(df)}")
        return df, "tencent"
    except Exception as exc:  # noqa: BLE001
        print(f"[tencent fail] {code} ({adjust}): {exc}", flush=True)
        df = fetch_akshare(code, adjust=adjust, start=START_DATE.replace("-", ""))
        if len(df) < 300:
            raise ValueError(f"akshare 行数异常 {len(df)}")
        return df, "akshare"


def main() -> None:
    failed = []
    for code in ALL_CODES:
        path = Path(DATA_DIR) / f"{code}.csv"
        try:
            df, src = _fetch_kline(code, adjust="hfq")
        except Exception as exc:  # noqa: BLE001
            print(f"[all fail] {code} (hfq): {exc}", flush=True)
            failed.append(f"{code}:hfq")
            continue
        df.to_csv(path, index=False, encoding="utf-8-sig")
        print(f"[ok] {code} hfq {df.date.min().date()} ~ {df.date.max().date()} n={len(df)} ({src})", flush=True)
        time.sleep(0.15)

    for code in OFFENSE_CODES:
        path = Path(DATA_DIR) / f"raw_{code}.csv"
        try:
            raw_df, raw_src = _fetch_kline(code, adjust="raw")
        except Exception as exc:  # noqa: BLE001
            print(f"[all fail] {code} (raw): {exc}", flush=True)
            failed.append(f"{code}:raw")
            continue
        raw_df.to_csv(path, index=False, encoding="utf-8-sig")
        print(f"[ok] {code} raw {raw_df.date.min().date()} ~ {raw_df.date.max().date()} n={len(raw_df)} ({raw_src})", flush=True)
        time.sleep(0.15)

    for code in NAV_CODES:
        path = Path(DATA_DIR) / f"nav_{code}.csv"
        try:
            nav_df = fetch_unit_nav(code, start=START_DATE)
            if len(nav_df) < 300:
                raise ValueError(f"单位净值行数异常 {len(nav_df)}")
        except Exception as exc:  # noqa: BLE001
            print(f"[all fail] {code} (nav): {exc}", flush=True)
            failed.append(f"{code}:nav")
            continue
        nav_df.to_csv(path, index=False, encoding="utf-8-sig")
        print(f"[ok] {code} nav {nav_df.date.min().date()} ~ {nav_df.date.max().date()} n={len(nav_df)}", flush=True)
        time.sleep(0.15)

    if failed:
        raise SystemExit(f"以下轨道更新失败：{failed}")


if __name__ == "__main__":
    main()
