"""更新 B3 生产流水线所需的三轨数据（写入 data/）。

1. 7 只核心 ETF 后复权日线（hfq）：159915/510300/510500/513500/518880/511010/511260；
2. 标普500（513500）不复权日线（raw_513500.csv）；
3. 标普500（513500）历史单位净值（nav_513500.csv）。

任意轨道抓取失败均非零退出，避免用残缺数据覆盖已有缓存。
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from data import DATA_DIR, fetch_akshare, fetch_tencent, fetch_unit_nav  # noqa: E402

CODES = ["159915", "510300", "510500", "513500", "518880", "511010", "511260"]
QDII_CODE = "513500"
START_DATE = "2013-10-01"


def _fetch_kline(code: str, adjust: str):
    try:
        df = fetch_tencent(code, start=START_DATE, adjust=adjust)
        if len(df) < 500:
            raise ValueError(f"行数异常 {len(df)}")
        return df, "tencent"
    except Exception as exc:  # noqa: BLE001
        print(f"[tencent fail] {code} ({adjust}): {exc}", flush=True)
        df = fetch_akshare(code, adjust=adjust, start=START_DATE.replace("-", ""))
        if len(df) < 500:
            raise ValueError(f"akshare 行数异常 {len(df)}")
        return df, "akshare"


def main() -> None:
    failed = []
    for code in CODES:
        path = Path(DATA_DIR) / f"{code}.csv"
        try:
            df, src = _fetch_kline(code, adjust="hfq")
        except Exception as exc:  # noqa: BLE001
            print(f"[all fail] {code} (hfq): {exc}", flush=True)
            failed.append(f"{code}:hfq")
            continue
        df.to_csv(path, index=False, encoding="utf-8-sig")
        print(f"[ok] {code} hfq {df.date.min().date()} ~ {df.date.max().date()} n={len(df)} ({src})", flush=True)
        time.sleep(0.25)

    try:
        raw_df, raw_src = _fetch_kline(QDII_CODE, adjust="raw")
        raw_df.to_csv(Path(DATA_DIR) / f"raw_{QDII_CODE}.csv", index=False, encoding="utf-8-sig")
        print(f"[ok] {QDII_CODE} raw {raw_df.date.min().date()} ~ {raw_df.date.max().date()} n={len(raw_df)} ({raw_src})", flush=True)
    except Exception as exc:  # noqa: BLE001
        print(f"[all fail] {QDII_CODE} (raw): {exc}", flush=True)
        failed.append(f"{QDII_CODE}:raw")

    try:
        nav_df = fetch_unit_nav(QDII_CODE, start=START_DATE)
        if len(nav_df) < 500:
            raise ValueError(f"单位净值行数异常 {len(nav_df)}")
        nav_df.to_csv(Path(DATA_DIR) / f"nav_{QDII_CODE}.csv", index=False, encoding="utf-8-sig")
        print(f"[ok] {QDII_CODE} nav {nav_df.date.min().date()} ~ {nav_df.date.max().date()} n={len(nav_df)}", flush=True)
    except Exception as exc:  # noqa: BLE001
        print(f"[all fail] {QDII_CODE} (nav): {exc}", flush=True)
        failed.append(f"{QDII_CODE}:nav")

    if failed:
        raise SystemExit(f"以下轨道更新失败：{failed}")


if __name__ == "__main__":
    main()
