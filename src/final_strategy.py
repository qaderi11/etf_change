"""生产策略（v2.3 / B3_V0_QDII_Bond10Y）：四资产轮动 + 黄金底仓 + 十年国债锚 + QDII溢价门控。

池子：沪深300、中证500、创业板、标普500
规则：
  1. 每周四收盘后按 252 日涨幅排序，只在"合格"资产中选第一名；
  2. 合格 = 自身站上 200 日均线（A股资产 300/500/创业板 沿用沪深300 的 200 日均线）；
  3. 标普500 滞后 2 日 NAV 溢价门控：未持仓且参考溢价 > 3% 禁新买并顺延，已持仓且 > 7% 强制溢价止盈；
  4. 冠军涨幅须 >= 3%，仓位 = min(1, 12% / 63日年化波动) × 80%，黄金固定 20%，其余买国债（511260 上市满 20 日后自动由 511010 切换）；
  5. 次一交易日（周五）开盘执行。

用法：
    python src/final_strategy.py --signal
    python src/final_strategy.py --signal --hold 511260:0.30,518880:0.20,513500:0.50
    python src/final_strategy.py --check
"""
from __future__ import annotations

import argparse
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from data import latest_nav_date, load_panel, load_sp500_premium  # noqa: E402

# ------------------------------ 参数 ------------------------------ #
POOL = ["159915", "510300", "510500", "513500"]
A_SHARE = {"159915", "510300", "510500"}
BOND_5Y = "511010"
BOND_10Y = "511260"
BOND = BOND_10Y
BOND_10Y_SWITCH_DAYS = 20
GOLD = "518880"
LOOKBACK = 252
GATE_MA = 200
VOL_WINDOW = 63
VOL_TARGET = 0.12
GOLD_SLEEVE = 0.20
MIN_TREND = 0.03      # 冠军 12M 涨幅低于该值时不参与
BAND = 0.0            # 周频，无交易带
QDII_CODE = "513500"
PREM_NO_ENTRY = 0.03
PREM_FORCE_EXIT = 0.07
NAV_LAG_DAYS = 2
TARGET_WEEKDAY = 3    # 周四（0=周一..4=周五）
NAMES = {
    "159915": "创业板",
    "513100": "纳指100",
    "510300": "沪深300",
    "510500": "中证500",
    "513500": "标普500",
    "518880": "黄金",
    "511010": "五年国债",
    "511260": "十年国债",
}


def resolve_bond_anchor(close: pd.DataFrame, asof: pd.Timestamp) -> str:
    """十年国债 511260 上市满 20 个交易日后自动由五年国债 511010 切换。"""
    if BOND_10Y in close.columns:
        s10 = close.loc[:asof, BOND_10Y].dropna()
        if len(s10) >= BOND_10Y_SWITCH_DAYS:
            return BOND_10Y
    return BOND_5Y


def weekly_signal_dates(
    index: pd.DatetimeIndex,
    target_weekday: int = TARGET_WEEKDAY,
) -> pd.DatetimeIndex:
    """生成每周信号日：每个 ISO 周优先取 target_weekday（默认周四），若休市则取该周内最近前置交易日。"""
    iso = index.isocalendar()
    df = pd.DataFrame(
        {"date": index, "year": iso.year.values, "week": iso.week.values, "wd": index.dayofweek}
    )
    picked_list = []
    for _, grp in df.groupby(["year", "week"], sort=True):
        le = grp[grp["wd"] <= target_weekday]
        if not le.empty:
            picked_list.append(le["date"].iloc[-1])
        else:
            picked_list.append(grp["date"].iloc[0])
    return pd.DatetimeIndex(picked_list).sort_values()


def compute_signal(
    close: pd.DataFrame,
    asof: pd.Timestamp | None = None,
    *,
    est_premium: pd.Series | None = None,
    prev_held_offense: set[str] | None = None,
    nav_date: str | None = None,
) -> dict:
    px = close.loc[:asof] if asof is not None else close
    sig_d = pd.Timestamp(px.index[-1])
    bond_code = resolve_bond_anchor(px, sig_d)

    s300 = px["510300"].dropna()
    if len(s300) < GATE_MA:
        raise ValueError("沪深300 历史不足 200 日")
    a_share_on = bool(s300.iloc[-1] > s300.iloc[-GATE_MA:].mean())

    prem = float(est_premium.at[sig_d]) if (est_premium is not None and sig_d in est_premium.index) else np.nan
    prev_held_sp500 = bool(prev_held_offense and QDII_CODE in prev_held_offense)
    if not np.isfinite(prem):
        qdii_status = "unavailable"
        qdii_blocked = False
    elif not prev_held_sp500 and prem > PREM_NO_ENTRY:
        qdii_status = "blocked_entry"
        qdii_blocked = True
    elif prev_held_sp500 and prem > PREM_FORCE_EXIT:
        qdii_status = "forced_exit"
        qdii_blocked = True
    elif prev_held_sp500 and prem > PREM_NO_ENTRY:
        qdii_status = "holding_high_prem"
        qdii_blocked = False
    else:
        qdii_status = "normal"
        qdii_blocked = False

    qdii_info = {
        "code": QDII_CODE,
        "premium": round(float(prem), 4) if np.isfinite(prem) else None,
        "status": qdii_status,
        "prev_held": prev_held_sp500,
        "no_entry": PREM_NO_ENTRY,
        "force_exit": PREM_FORCE_EXIT,
        "nav_date": nav_date,
    }

    min_len = max(LOOKBACK + 1, 260)
    stats = {}
    for c in POOL:
        s = px[c].dropna()
        if len(s) < min_len:
            if asof is None:
                raise ValueError(f"{c} 历史不足 {min_len} 日")
            continue
        latest = float(s.iloc[-1])
        ma200 = float(s.iloc[-GATE_MA:].mean())
        ma_ok = a_share_on if c in A_SHARE else bool(latest > ma200)
        is_qdii_blocked = bool(c == QDII_CODE and qdii_blocked)
        stats[c] = {
            "name": NAMES[c],
            "close": latest,
            "ret12": float(latest / float(s.iloc[-LOOKBACK - 1]) - 1.0),
            "vol63": float(s.iloc[-(VOL_WINDOW + 1):].pct_change().std() * np.sqrt(252)),
            "ma200": ma200,
            "eligible": bool(ma_ok and not is_qdii_blocked),
            "ma_ok": ma_ok,
            "qdii_blocked": is_qdii_blocked,
        }

    eligible = [c for c in POOL if c in stats and stats[c]["eligible"]]
    bond_name = NAMES.get(bond_code, bond_code)
    qdii_note = ""
    if QDII_CODE in stats and stats[QDII_CODE]["ma_ok"] and stats[QDII_CODE]["qdii_blocked"] and np.isfinite(prem):
        if qdii_status == "blocked_entry":
            qdii_note = f"标普500 溢价 {prem:+.1%} 超 {PREM_NO_ENTRY:.0%} 禁新买阈值"
        elif qdii_status == "forced_exit":
            qdii_note = f"标普500 溢价 {prem:+.1%} 超 {PREM_FORCE_EXIT:.0%} 触发高溢价止盈"

    if not eligible:
        weights = {GOLD: GOLD_SLEEVE, bond_code: 1.0 - GOLD_SLEEVE}
        reason = (
            f"{qdii_note}，无合格替代资产，只保留黄金与{bond_name}"
            if qdii_note
            else f"全部资产均在 200 日均线下方，只保留黄金与{bond_name}"
        )
        return {
            "asof": sig_d,
            "stats": stats,
            "a_share_on": a_share_on,
            "leader": None,
            "equity": 0.0,
            "weights": weights,
            "bond_code": bond_code,
            "offense_picks": set(),
            "qdii": qdii_info,
            "reason": reason,
        }

    leader = max(eligible, key=lambda c: stats[c]["ret12"])
    if stats[leader]["ret12"] < MIN_TREND:
        weights = {GOLD: GOLD_SLEEVE, bond_code: 1.0 - GOLD_SLEEVE}
        prefix = f"{qdii_note}，且" if qdii_note else ""
        return {
            "asof": sig_d,
            "stats": stats,
            "a_share_on": a_share_on,
            "leader": None,
            "equity": 0.0,
            "weights": weights,
            "bond_code": bond_code,
            "offense_picks": set(),
            "qdii": qdii_info,
            "reason": f"{prefix}冠军 {NAMES[leader]} 12M 仅 {stats[leader]['ret12']:+.1%}，"
                      f"低于趋势阈值 {MIN_TREND:.0%}，只保留黄金与{bond_name}",
        }

    vol = stats[leader]["vol63"]
    equity = min(1.0, VOL_TARGET / vol) if vol > 0 else 1.0
    equity *= (1.0 - GOLD_SLEEVE)
    weights = {leader: equity, GOLD: GOLD_SLEEVE, bond_code: max(0.0, 1.0 - equity - GOLD_SLEEVE)}
    base_reason = f"{NAMES[leader]} 动量最强，波动 {vol:.1%} → 股票仓位 {equity:.0%}"
    if qdii_note:
        reason = f"{qdii_note}，顺延至 {base_reason}"
    elif qdii_status == "holding_high_prem" and leader == QDII_CODE and np.isfinite(prem):
        reason = f"{base_reason}（当前持仓，参考溢价 {prem:+.1%} 处 3%~7% 观察带）"
    else:
        reason = base_reason

    return {
        "asof": sig_d,
        "stats": stats,
        "a_share_on": a_share_on,
        "leader": leader,
        "equity": equity,
        "weights": weights,
        "bond_code": bond_code,
        "offense_picks": {leader},
        "qdii": qdii_info,
        "reason": reason,
    }


def make_b3_weight_fn(est_premium: pd.Series):
    """构造带持仓状态追踪的 B3 权重回调（每次回测需创建新实例）。"""
    state: dict[str, set[str]] = {"held": set()}

    def fn(sig_d: pd.Timestamp, close_upto_sig: pd.DataFrame) -> dict[str, float]:
        sig = compute_signal(
            close_upto_sig,
            asof=sig_d,
            est_premium=est_premium,
            prev_held_offense=state["held"],
        )
        state["held"] = set(sig["offense_picks"])
        return sig["weights"]

    return fn


def print_signal(sig: dict, hold: dict | None = None) -> None:
    print(f"\n信号日：{pd.Timestamp(sig['asof']).date()}")
    print("-" * 78)
    print(f"{'资产':<8}{'收盘':>9}{'12M':>9}{'63日波动':>10}{'距200日线':>11}{'合格':>6}")
    for c in POOL:
        s = sig["stats"][c]
        print(f"{s['name']:<8}{s['close']:>9.3f}{s['ret12']:>8.1%}{s['vol63']:>10.1%}"
              f"{s['close']/s['ma200']-1:>11.1%}{'是' if s['eligible'] else '否':>6}")
    print("-" * 78)
    qd = sig["qdii"]
    prem_str = f"{qd['premium']:+.2%}" if qd["premium"] is not None else "N/A"
    print(f"沪深300 > 200日线：{'是' if sig['a_share_on'] else '否'}　趋势阈值：{MIN_TREND:.0%}　"
          f"防守锚：{NAMES.get(sig['bond_code'], sig['bond_code'])}({sig['bond_code']})")
    print(f"标普500 参考溢价(T-2净值)：{prem_str}　状态：{qd['status']}　已持标普：{qd['prev_held']}")
    print(f"结论：{sig['reason']}")
    print("\n目标仓位：")
    for c, w in sig["weights"].items():
        if w > 0.001:
            print(f"  {NAMES.get(c, c):<8} {w:>6.1%}")

    if hold:
        print(f"\n调仓指令（无交易带 {BAND:.0%}）：")
        skipped = []
        for c in sorted(set(hold) | set(sig["weights"])):
            delta = sig["weights"].get(c, 0) - hold.get(c, 0)
            if abs(delta) > BAND:
                print(f"  {'买入' if delta > 0 else '卖出'} {NAMES.get(c, c):<8} {abs(delta):>6.1%}")
            elif abs(delta) > 0.005:
                skipped.append(f"{NAMES.get(c, c)} {abs(delta):.1%}")
        if skipped:
            print(f"  忽略（带内）：{'、'.join(skipped)}")


def parse_hold(s: str) -> dict:
    out = {}
    for part in s.split(","):
        if ":" in part:
            k, v = part.split(":")
            out[k.strip()] = float(v)
    return out


def check() -> None:
    from backtest import Backtester

    codes = sorted(set(POOL + [GOLD, BOND_5Y, BOND_10Y]))
    close = load_panel("close", codes)
    open_ = load_panel("open", codes)
    est_premium, _ = load_sp500_premium(close.index)
    weekly = weekly_signal_dates(close.index, target_weekday=TARGET_WEEKDAY)
    bt = Backtester(close, open_, cost=0.0005, min_history=20)
    res = bt.run(make_b3_weight_fn(est_premium), start="2015-01-12", signal_dates=weekly, band=BAND)
    s = res.stats()
    print(
        f"B3 周四周频 2015-01 ~ {res.nav.index[-1].date()}  年化 {s['年化收益']:.2%}  "
        f"波动 {s['年化波动']:.2%}  夏普 {s['夏普']:.2f}  最大回撤 {s['最大回撤']:.2%}  "
        f"卡玛 {s['卡玛']:.2f}（单边 0.05%，无交易带 {BAND:.0%}）"
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--signal", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--hold", default=None)
    ap.add_argument("--asof", default=None)
    args = ap.parse_args()

    if args.check:
        check()
        return
    if args.signal:
        codes = sorted(set(POOL + [GOLD, BOND_5Y, BOND_10Y]))
        close = load_panel("close", codes)
        est_premium, _ = load_sp500_premium(close.index)
        hold = parse_hold(args.hold) if args.hold else None
        prev_held = {c for c, w in hold.items() if w > 0} if hold else set()
        sig = compute_signal(
            close,
            pd.Timestamp(args.asof) if args.asof else None,
            est_premium=est_premium,
            prev_held_offense=prev_held,
            nav_date=latest_nav_date(QDII_CODE),
        )
        print_signal(sig, hold)
        return
    ap.print_help()


if __name__ == "__main__":
    main()
