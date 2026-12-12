"""生成 PWA 所需的数据文件：latest / nav / history / meta。

周四周频 v3.1 (C3_CleanV0_Div_Top2_GoldDual + 红利低波独立200线 + 5%调仓死区)：
6 大宏观分组多国宽基 Top 2 + 黄金双角色（20% 底仓 / 45% 上限）+ 十年国债锚 + 全跨境/商品 T-2 NAV 溢价门控。
输出到 app/public/data/。
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from backtest import Backtester, month_end_trading_days  # noqa: E402
from final_strategy import (  # noqa: E402
    ALL_CODES,
    BAND,
    BOND_5Y,
    BOND_10Y,
    GATE_MA,
    GOLD,
    GOLD_SLEEVE,
    GOLD_TOTAL_CAP,
    LOOKBACK,
    MIN_TREND,
    NAMES,
    NAV_LAG_DAYS,
    PIT_MIN_AVG_AMOUNT,
    PIT_MIN_LISTED_DAYS,
    POOL,
    PREM_FORCE_EXIT,
    PREM_NO_ENTRY,
    TARGET_WEEKDAY,
    TOP_K,
    VOL_TARGET,
    VOL_WINDOW,
    apply_no_trade_band,
    compute_signal,
    load_c3_market,
    make_c3_weight_fn,
    weekly_signal_dates,
)
from validate import nw_t  # noqa: E402

OUT = ROOT / "app" / "public" / "data"
OUT.mkdir(parents=True, exist_ok=True)
TZ = timezone(timedelta(hours=8))


def _clean_float(val, digits: int = 4) -> float | None:
    if val is None or pd.isna(val):
        return None
    return round(float(val), digits)


def main() -> None:
    market, open_ = load_c3_market()
    close = market.close

    weekly = weekly_signal_dates(close.index, target_weekday=TARGET_WEEKDAY)
    month_ends = month_end_trading_days(close.index)
    quarterly = month_ends[month_ends.month.isin([3, 6, 9, 12])]
    semiannual = month_ends[month_ends.month.isin([6, 12])]

    def run(dates, start="2015-01-12"):
        return Backtester(close, open_, cost=0.0005, min_history=20).run(
            make_c3_weight_fn(market), start=start, signal_dates=dates, band=BAND
        )

    res = run(weekly)
    stats = res.stats()
    asof_cap = pd.Timestamp(close.index[-1])

    nav = res.nav
    nav_w = nav.resample("W-THU").last().dropna()
    nav_w = nav_w / nav_w.iloc[0]

    # ---------- nav.json ----------
    benchmarks = close[["513500", "510300"]].resample("W-THU").last().ffill().reindex(nav_w.index)
    nav_points = []
    for d, v in nav_w.items():
        lbl_d = min(d, asof_cap)
        point = {"date": lbl_d.strftime("%Y-%m-%d"), "nav": round(float(v), 4)}
        for code, key in [("513500", "sp500"), ("510300", "hs300")]:
            price = benchmarks.at[d, code]
            point[key] = round(float(price), 6) if pd.notna(price) else None
        nav_points.append(point)
    (OUT / "nav.json").write_text(json.dumps(nav_points, ensure_ascii=False), encoding="utf-8")

    # ---------- latest.json ----------
    prev_weights = (
        {c: float(v) for c, v in res.weights.iloc[-1].items() if pd.notna(v) and float(v) > 1e-6}
        if not res.weights.empty
        else {}
    )
    prev_held_offense = {c for c in POOL if prev_weights.get(c, 0.0) > 1e-6}
    if GOLD in prev_held_offense and prev_weights.get(GOLD, 0.0) <= GOLD_SLEEVE + 0.005:
        prev_held_offense.discard(GOLD)

    sig = compute_signal(market, prev_held_offense=prev_held_offense)
    eff_weights, actions = apply_no_trade_band(sig["weights"], prev_weights, sig["bond_code"], band=BAND)
    has_trades = any(a["action"] in ("sell_all", "sell", "buy_new", "buy") for a in actions)

    asof = pd.Timestamp(sig["asof"])
    assets = []
    for c in POOL:
        s = sig["stats"][c]
        assets.append({
            "code": c,
            "name": s["name"],
            "group": s["group"],
            "group_label": s["group_label"],
            "close": _clean_float(s["close"], 4) or 0.0,
            "ret12": _clean_float(s["ret12"], 4) or 0.0,
            "vol63": _clean_float(s["vol63"], 4) or 0.0,
            "ma200": _clean_float(s["ma200"], 4) or 0.0,
            "dist_ma": _clean_float(s["dist_ma"], 4) or 0.0,
            "pit_ok": bool(s["pit_ok"]),
            "premium": _clean_float(s["premium"], 4),
            "prem_status": s["prem_status"],
            "eligible": bool(s["eligible"]),
            "selected": bool(s["selected"]),
        })
    latest = {
        "asof": asof.strftime("%Y-%m-%d"),
        "generated_at": datetime.now(TZ).isoformat(timespec="seconds"),
        "gate": {
            "open": bool(sig["a_share_on"]),
            "index": "沪深300",
            "close": round(float(sig["gate_close"]), 4),
            "ma200": round(float(sig["gate_ma200"]), 4),
        },
        "assets": assets,
        "leaders": sig["leaders"],
        "leader": sig["leader"],
        "leader_name": sig["leader_name"],
        "equity": round(float(sig["equity"]), 4),
        "bond": sig["bond_code"],
        "qdii_alerts": sig["qdii_alerts"],
        "qdii_list": sig["qdii_list"],
        "weights": {k: round(float(v), 4) for k, v in eff_weights.items()},
        "raw_weights": {k: round(float(v), 4) for k, v in sig["weights"].items()},
        "prev_weights": {k: round(float(v), 4) for k, v in prev_weights.items()},
        "rebalance": {
            "band": BAND,
            "has_trades": has_trades,
            "actions": actions,
        },
        "reason": sig["reason"],
    }
    (OUT / "latest.json").write_text(json.dumps(latest, ensure_ascii=False, indent=2), encoding="utf-8")

    # ---------- history.json ----------
    w = res.weights.fillna(0.0)
    w = w.resample("W-THU").last().dropna(how="all")
    s300 = close["510300"].dropna()

    def gate_on(d: pd.Timestamp) -> bool:
        sub = s300.loc[:d]
        return bool(len(sub) >= GATE_MA and sub.iloc[-1] > sub.iloc[-GATE_MA:].mean())

    hist = []
    for d, row in w.tail(60).iterrows():
        lbl_d = min(d, asof_cap)
        offense_picks: dict[str, float] = {}
        for c in POOL:
            wt = float(row.get(c, 0.0))
            if c == GOLD:
                if wt > GOLD_SLEEVE + 0.015:
                    offense_picks[c] = wt - GOLD_SLEEVE
            elif wt > 1e-6:
                offense_picks[c] = wt
        ranked_picks = [c for c, _ in sorted(offense_picks.items(), key=lambda kv: -kv[1])]
        lead = ranked_picks[0] if ranked_picks else None
        if ranked_picks:
            lead_name = " + ".join(NAMES.get(c, c) for c in ranked_picks)
        else:
            b_code = BOND_10Y if row.get(BOND_10Y, 0.0) >= row.get(BOND_5Y, 0.0) else BOND_5Y
            lead_name = NAMES.get(b_code, "十年国债")
        hist.append({
            "date": lbl_d.strftime("%Y-%m-%d"),
            "leader": lead,
            "leaders": ranked_picks,
            "leader_name": lead_name,
            "weights": {c: round(float(row.get(c, 0.0)), 3) for c in ALL_CODES if row.get(c, 0.0) > 1e-6},
            "gate": gate_on(lbl_d),
        })
    (OUT / "history.json").write_text(json.dumps(hist, ensure_ascii=False), encoding="utf-8")

    # ---------- meta.json ----------
    yearly = nav.resample("YE").last().pct_change().dropna()
    yearly_rows = [{"year": int(i.year), "ret": round(float(v), 4)} for i, v in yearly.items()]

    r = nav.resample("ME").last().pct_change().dropna()
    ew = close[POOL].resample("ME").last().pct_change().mean(axis=1)
    ex = (r - ew).dropna()

    start_rows = []
    for y in range(2015, 2023):
        st = run(weekly, start=f"{y}-01-01").stats()
        start_rows.append({"start": y, "cagr": round(float(st["年化收益"]), 4),
                           "sharpe": round(float(st["夏普"]), 2),
                           "mdd": round(float(st["最大回撤"]), 4)})

    freq_rows = []
    for name, dates in [("周(周四)", weekly), ("月", None), ("季", quarterly), ("半年", semiannual)]:
        rr = run(dates)
        st = rr.stats()
        freq_rows.append({"freq": name, "cagr": round(float(st["年化收益"]), 4),
                          "sharpe": round(float(st["夏普"]), 2),
                          "mdd": round(float(st["最大回撤"]), 4),
                          "cost": round(float(rr.cost_paid), 4)})
    meta = {
        "version": "v3.1-c3-thu-band5",
        "freq": "weekly-thu",
        "band": BAND,
        "params": {
            "pool": POOL,
            "top_k": TOP_K,
            "lookback": LOOKBACK,
            "gate_ma": GATE_MA,
            "div_indep_ma": True,
            "vol_window": VOL_WINDOW,
            "vol_target": VOL_TARGET,
            "gold_sleeve": GOLD_SLEEVE,
            "gold_total_cap": GOLD_TOTAL_CAP,
            "min_trend": MIN_TREND,
            "cost": 0.0005,
            "bond": BOND_10Y,
            "bond_early": BOND_5Y,
            "pit_min_days": PIT_MIN_LISTED_DAYS,
            "pit_min_amount": PIT_MIN_AVG_AMOUNT,
            "prem_no_entry": PREM_NO_ENTRY,
            "prem_force_exit": PREM_FORCE_EXIT,
            "nav_lag_days": NAV_LAG_DAYS,
            "signal_weekday": "THU",
        },
        "expected": {
            "cagr": round(float(stats["年化收益"]), 4),
            "vol": round(float(stats["年化波动"]), 4),
            "sharpe": round(float(stats["夏普"]), 3),
            "mdd": round(float(stats["最大回撤"]), 4),
            "calmar": round(float(stats["卡玛"]), 3),
            "start": nav.index[0].strftime("%Y-%m-%d"),
            "end": nav.index[-1].strftime("%Y-%m-%d"),
        },
        "yearly": yearly_rows,
        "validation": {
            "start_sensitivity": start_rows,
            "frequency": freq_rows,
            "t_stat_vs_ew": round(float(nw_t(ex)), 2),
            "excess_vs_ew": round(float(ex.mean()), 4),
            "note": "C3 v3.1 多国宽基（6组Top2 + 黄金双角色 + 红利低波512890独立200日线 + 5%调仓死区 + 跨境T-2溢价门控 + 十年国债511260），每周四收盘出信号。",
        },
        "generated_at": datetime.now(TZ).isoformat(timespec="seconds"),
    }
    (OUT / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"asof {latest['asof']}  leaders {latest['leaders']}  weights {latest['weights']}")
    print(f"rebalance has_trades={has_trades} actions={len(actions)}  qdii_alerts={len(latest['qdii_alerts'])}")
    print(f"nav points {len(nav_points)}  history {len(hist)}  cagr {meta['expected']['cagr']:.2%} "
          f"sharpe {meta['expected']['sharpe']:.2f}  mdd {meta['expected']['mdd']:.2%}  t={meta['validation']['t_stat_vs_ew']}")
    print(f"written to {OUT}")


if __name__ == "__main__":
    main()
