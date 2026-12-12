"""生产策略（v3.0 / C3_CleanV0_Div_Top2_GoldDual）：多国宽基跨市场动量 + 黄金双角色 + 十年国债锚 + 全跨境溢价门控。

6 大宏观分组（共 14 只风险/黄金标的 + 2 只国债防守锚）：
  - G1_ASHARE (A股)：512890 红利低波、510300 沪深300、159915 创业板、512100 中证1000
  - G2_HK     (港股)：159920 恒生ETF、513130 恒生科技
  - G3_US     (美股)：513500 标普500、513100 纳指100
  - G4_DEV_EXUS(欧日)：513030 德国DAX、513520 日经225
  - G5_COMMODITY(商品)：159985 豆粕期货、159980 有色期货、159981 能化期货
  - G6_GOLD   (黄金)：518880 黄金ETF（固定 20% 底仓 + 参与进攻排序，总上限 45%）
  - 国债防守锚：511010 五年国债，511260 十年国债上市满 20 日后自动切换

规则：
  1. PIT 动态入池：上市满 260 个交易日且近 20 日日均成交额 >= 2,000 万元；
  2. 均线闸门：A 股分组统一看沪深300 站上 200 日均线；其余分组各看自身 200 日均线；
  3. 跨境/商品溢价门控（T-2 单位净值）：未持仓 > 3% 禁新买顺延，已持仓 > 7% 强制溢价止盈；
  4. 绝对趋势与跨组 Top 2：252 日涨幅 > 3%，每宏观分组最多入选 1 只，按 252 日涨幅选前 2；
  5. 波动率定仓：单槽位 = min(1, 12% / 63日年化波动) × 40%，黄金底仓 20%（双角色上限 45%），空余全部停泊国债；
  6. 执行节奏：每周四收盘后生成信号，次一交易日（周五）开盘执行。

用法：
    python src/final_strategy.py --signal
    python src/final_strategy.py --check
"""
from __future__ import annotations

import argparse
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from data import load_amount_panel, load_panel, load_premium_panel  # noqa: E402

# ------------------------------ 配置与参数 ------------------------------ #
MACRO_GROUPS: dict[str, list[str]] = {
    "G1_ASHARE": ["512890", "510300", "159915", "512100"],
    "G2_HK": ["159920", "513130"],
    "G3_US": ["513500", "513100"],
    "G4_DEV_EXUS": ["513030", "513520"],
    "G5_COMMODITY": ["159985", "159980", "159981"],
    "G6_GOLD": ["518880"],
}
GROUP_LABELS: dict[str, str] = {
    "G1_ASHARE": "A股",
    "G2_HK": "港股",
    "G3_US": "美股",
    "G4_DEV_EXUS": "欧日",
    "G5_COMMODITY": "商品",
    "G6_GOLD": "黄金",
}
POOL: list[str] = [code for grp in MACRO_GROUPS.values() for code in grp]
CODE_TO_GROUP: dict[str, str] = {
    code: grp for grp, codes in MACRO_GROUPS.items() for code in codes
}
QDII_GROUPS = {"G2_HK", "G3_US", "G4_DEV_EXUS", "G5_COMMODITY"}
NAV_CODES: list[str] = [c for c in POOL if CODE_TO_GROUP[c] in QDII_GROUPS]

BOND_5Y = "511010"
BOND_10Y = "511260"
BOND = BOND_10Y
BOND_10Y_SWITCH_DAYS = 20
GOLD = "518880"
DIV_INDEP_CODE = "512890"
ALL_CODES: list[str] = POOL + [BOND_5Y, BOND_10Y]

TOP_K = 2
LOOKBACK = 252
GATE_MA = 200
VOL_WINDOW = 63
VOL_TARGET = 0.12
GOLD_SLEEVE = 0.20
GOLD_TOTAL_CAP = 0.45
EQUITY_SLEEVE = 0.80
MIN_TREND = 0.03
BAND = 0.05  # 已有持仓变动 < 5% 保持原仓位不动，差额由国债锚吸收
PIT_MIN_LISTED_DAYS = 260
PIT_AVG_AMOUNT_WINDOW = 20
PIT_MIN_AVG_AMOUNT = 20_000_000.0
PREM_NO_ENTRY = 0.03
PREM_FORCE_EXIT = 0.07
NAV_LAG_DAYS = 2
TARGET_WEEKDAY = 3  # 周四（0=周一..4=周五）

NAMES: dict[str, str] = {
    "512890": "红利低波",
    "510300": "沪深300",
    "159915": "创业板",
    "512100": "中证1000",
    "159920": "恒生ETF",
    "513130": "恒生科技",
    "513500": "标普500",
    "513100": "纳指100",
    "513030": "德国DAX",
    "513520": "日经225",
    "159985": "豆粕期货",
    "159980": "有色期货",
    "159981": "能化期货",
    "518880": "黄金ETF",
    "511010": "五年国债",
    "511260": "十年国债",
}


class FastC3Market:
    """预切片高速市场视图，加速多起点与多频率回测，数学口径与逐日切片完全一致。"""

    def __init__(
        self,
        close: pd.DataFrame,
        amount: pd.DataFrame,
        est_premium: pd.DataFrame,
        nav_dates: dict[str, str | None] | None = None,
    ) -> None:
        self.close = close.sort_index()
        self.amount = amount.reindex(self.close.index)
        self.est_premium = est_premium.reindex(self.close.index)
        self.nav_dates = nav_dates or {}
        self.series: dict[str, pd.Series] = {}
        self.dates_ns: dict[str, np.ndarray] = {}
        self.amt_roll: dict[str, pd.Series] = {}
        self.amt_ns: dict[str, np.ndarray] = {}

        for c in self.close.columns:
            s = self.close[c].dropna()
            self.series[c] = s
            self.dates_ns[c] = s.index.asi8
            if c in self.amount.columns:
                sa = self.amount[c].dropna()
                ra = sa.rolling(PIT_AVG_AMOUNT_WINDOW, min_periods=PIT_AVG_AMOUNT_WINDOW).mean()
                self.amt_roll[c] = ra
                self.amt_ns[c] = ra.index.asi8

    def slice_close(self, code: str, asof: pd.Timestamp) -> pd.Series:
        if code not in self.series:
            return pd.Series(dtype=float)
        idx = int(np.searchsorted(self.dates_ns[code], asof.value, side="right"))
        return self.series[code].iloc[:idx]

    def avg_amount_20(self, code: str, asof: pd.Timestamp) -> float:
        if code not in self.amt_roll:
            return np.nan
        idx = int(np.searchsorted(self.amt_ns[code], asof.value, side="right")) - 1
        if idx < 0:
            return np.nan
        val = self.amt_roll[code].iloc[idx]
        return float(val) if pd.notna(val) else np.nan

    def resolve_bond(self, asof: pd.Timestamp) -> str:
        s10 = self.slice_close(BOND_10Y, asof)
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


def _ann_vol(s: pd.Series, window: int = VOL_WINDOW) -> float:
    if len(s) < window + 1:
        return np.nan
    ret = s.iloc[-(window + 1):].pct_change().dropna()
    if len(ret) < 2:
        return np.nan
    return float(ret.std() * np.sqrt(252))


def compute_signal(
    market: FastC3Market,
    asof: pd.Timestamp | None = None,
    *,
    prev_held_offense: set[str] | None = None,
) -> dict:
    """计算指定信号日的 C3 目标仓位与全市场 14 只资产诊断。"""
    sig_d = pd.Timestamp(asof) if asof is not None else pd.Timestamp(market.close.index[-1])
    prev_held = set(prev_held_offense or set())
    bond_code = market.resolve_bond(sig_d)
    bond_name = NAMES.get(bond_code, bond_code)

    s300 = market.slice_close("510300", sig_d)
    if len(s300) < GATE_MA:
        raise ValueError("沪深300 历史不足 200 日")
    p300 = float(s300.iloc[-1])
    ma300 = float(s300.iloc[-GATE_MA:].mean())
    a_share_on = bool(p300 > ma300)

    min_len = max(LOOKBACK + 1, PIT_MIN_LISTED_DAYS)
    stats: dict[str, dict] = {}
    candidates: dict[str, dict] = {}
    qdii_alerts: list[dict] = []
    qdii_list: list[dict] = []

    for c in POOL:
        grp = CODE_TO_GROUP[c]
        grp_label = GROUP_LABELS[grp]
        s = market.slice_close(c, sig_d)
        avg_amt = market.avg_amount_20(c, sig_d)
        listed_days = len(s)
        pit_ok = bool(listed_days >= PIT_MIN_LISTED_DAYS and np.isfinite(avg_amt) and avg_amt >= PIT_MIN_AVG_AMOUNT)

        prem = (
            float(market.est_premium.at[sig_d, c])
            if (grp in QDII_GROUPS and c in market.est_premium.columns and sig_d in market.est_premium.index)
            else np.nan
        )
        is_held = c in prev_held
        if grp not in QDII_GROUPS:
            prem_status = "not_applicable"
            qdii_blocked = False
        elif not np.isfinite(prem):
            prem_status = "unavailable"
            qdii_blocked = False
        elif not is_held and prem > PREM_NO_ENTRY:
            prem_status = "blocked_entry"
            qdii_blocked = True
        elif is_held and prem > PREM_FORCE_EXIT:
            prem_status = "forced_exit"
            qdii_blocked = True
        elif is_held and prem > PREM_NO_ENTRY:
            prem_status = "holding_high_prem"
            qdii_blocked = False
        else:
            prem_status = "normal"
            qdii_blocked = False

        if grp in QDII_GROUPS:
            q_item = {
                "code": c,
                "name": NAMES[c],
                "group": grp,
                "group_label": grp_label,
                "premium": round(float(prem), 4) if np.isfinite(prem) else None,
                "status": prem_status,
                "prev_held": is_held,
                "nav_date": market.nav_dates.get(c),
            }
            qdii_list.append(q_item)
            if prem_status in ("blocked_entry", "forced_exit", "holding_high_prem"):
                qdii_alerts.append(q_item)

        if listed_days < min_len:
            stats[c] = {
                "code": c,
                "name": NAMES[c],
                "group": grp,
                "group_label": grp_label,
                "close": float(s.iloc[-1]) if listed_days > 0 else np.nan,
                "ret12": np.nan,
                "vol63": np.nan,
                "ma200": np.nan,
                "dist_ma": np.nan,
                "avg_amt_20": avg_amt,
                "pit_ok": False,
                "ma_ok": False,
                "premium": prem if np.isfinite(prem) else None,
                "prem_status": prem_status,
                "eligible": False,
                "selected": False,
            }
            continue

        latest = float(s.iloc[-1])
        ma200 = float(s.iloc[-GATE_MA:].mean())
        ret12 = float(latest / float(s.iloc[-LOOKBACK - 1]) - 1.0)
        vol63 = _ann_vol(s, VOL_WINDOW)
        ma_ok = a_share_on if (grp == "G1_ASHARE" and c != DIV_INDEP_CODE) else bool(latest > ma200)
        trend_ok = bool(np.isfinite(ret12) and ret12 > MIN_TREND)
        eligible = bool(pit_ok and ma_ok and (not qdii_blocked) and trend_ok)

        stats[c] = {
            "code": c,
            "name": NAMES[c],
            "group": grp,
            "group_label": grp_label,
            "close": latest,
            "ret12": ret12,
            "vol63": vol63,
            "ma200": ma200,
            "dist_ma": float(latest / ma200 - 1.0) if ma200 > 0 else np.nan,
            "avg_amt_20": avg_amt,
            "pit_ok": pit_ok,
            "ma_ok": ma_ok,
            "premium": prem if np.isfinite(prem) else None,
            "prem_status": prem_status,
            "eligible": eligible,
            "selected": False,
        }
        if eligible:
            candidates[c] = {"ret12": ret12, "vol63": vol63, "group": grp}

    # 每宏观分组最多入选 1 只，按 252 日涨幅降序取 Top K=2
    group_best: dict[str, str] = {}
    for c, info in candidates.items():
        g = info["group"]
        if g not in group_best or info["ret12"] > candidates[group_best[g]]["ret12"]:
            group_best[g] = c
    ranked = sorted(group_best.values(), key=lambda c: candidates[c]["ret12"], reverse=True)
    selected = ranked[:TOP_K]
    for c in selected:
        stats[c]["selected"] = True

    offense_weights: dict[str, float] = {}
    for c in selected:
        v63 = candidates[c]["vol63"]
        lev = min(1.0, VOL_TARGET / v63) if (np.isfinite(v63) and v63 > 0) else 1.0
        offense_weights[c] = lev * (EQUITY_SLEEVE / TOP_K)

    weights: dict[str, float] = {}
    gold_off = offense_weights.pop(GOLD, 0.0)
    weights[GOLD] = min(GOLD_TOTAL_CAP, GOLD_SLEEVE + gold_off)
    for c, wt in offense_weights.items():
        if wt > 1e-8:
            weights[c] = wt
    used = sum(weights.values())
    bond_w = max(0.0, 1.0 - used)
    if bond_w > 1e-8:
        weights[bond_code] = bond_w

    offense_total = sum(v for k, v in weights.items() if k not in (GOLD, bond_code)) + max(0.0, weights[GOLD] - GOLD_SLEEVE)
    blocked_names = [
        f"{NAMES[c]}({stats[c]['premium']:+.1%})"
        for c in POOL
        if stats[c]["pit_ok"] and stats[c]["ma_ok"] and stats[c]["prem_status"] in ("blocked_entry", "forced_exit")
        and stats[c]["premium"] is not None
    ]
    blocked_suffix = f"；溢价拦截：{'、'.join(blocked_names)}" if blocked_names else ""

    if not selected:
        reason = f"6 大宏观分组均无满足均线、3% 趋势与溢价门控的标的，保留 20% 黄金底仓与 80% {bond_name}{blocked_suffix}"
    else:
        parts = []
        for c in selected:
            s_c = stats[c]
            if c == GOLD:
                parts.append(f"黄金ETF(双角色，总仓位 {weights[GOLD]:.0%})")
            else:
                parts.append(f"{NAMES[c]}({GROUP_LABELS[CODE_TO_GROUP[c]]}，12M {s_c['ret12']:+.1%}，波动 {s_c['vol63']:.1%} → {weights[c]:.0%})")
        reason = f"跨组精选 Top {len(selected)}：{' + '.join(parts)}；余仓配{bond_name} {bond_w:.0%}{blocked_suffix}"

    return {
        "asof": sig_d,
        "stats": stats,
        "a_share_on": a_share_on,
        "gate_close": p300,
        "gate_ma200": ma300,
        "leaders": selected,
        "leader": selected[0] if selected else None,
        "leader_name": " + ".join(NAMES[c] for c in selected) if selected else None,
        "equity": float(offense_total),
        "weights": weights,
        "bond_code": bond_code,
        "offense_picks": set(selected),
        "qdii_alerts": qdii_alerts,
        "qdii_list": qdii_list,
        "reason": reason,
    }


def apply_no_trade_band(
    target_weights: dict[str, float],
    prev_weights: dict[str, float],
    bond_code: str,
    band: float = BAND,
) -> tuple[dict[str, float], list[dict]]:
    """对非新开仓、非清仓的已有非国债持仓施加交易带死区，并输出逐笔调仓指令。"""
    bond_set = {BOND_5Y, BOND_10Y}
    raw_t = {c: float(v) for c, v in target_weights.items() if v > 1e-8}
    prev_w = {c: float(v) for c, v in prev_weights.items() if v > 1e-8}

    eff_w: dict[str, float] = {}
    band_held: set[str] = set()
    for c in set(raw_t) | set(prev_w):
        if c in bond_set:
            continue
        cw = prev_w.get(c, 0.0)
        tw = raw_t.get(c, 0.0)
        if band > 0 and cw > 1e-6 and tw > 1e-6 and abs(tw - cw) < band:
            eff_w[c] = cw
            band_held.add(c)
        elif tw > 1e-8:
            eff_w[c] = tw

    non_bond_sum = sum(eff_w.values())
    if non_bond_sum > 1.0:
        eff_w = {k: v / non_bond_sum for k, v in eff_w.items()}
        non_bond_sum = 1.0
    bond_rem = max(0.0, 1.0 - non_bond_sum)
    if bond_rem > 1e-8:
        eff_w[bond_code] = bond_rem

    actions: list[dict] = []
    order_rank = {"sell_all": 0, "sell": 1, "buy_new": 2, "buy": 3, "hold_band": 4, "hold": 5}
    for c in sorted(set(eff_w) | set(prev_w) | set(raw_t)):
        cw = prev_w.get(c, 0.0)
        tw = eff_w.get(c, 0.0)
        rt = raw_t.get(c, 0.0)
        delta = tw - cw
        if cw <= 1e-6 and tw <= 1e-6:
            continue
        if c in band_held:
            act, label = "hold_band", "带内不动"
        elif cw > 1e-6 and tw <= 1e-6:
            act, label = "sell_all", "清仓卖出"
        elif cw <= 1e-6 and tw > 1e-6:
            act, label = "buy_new", "新建买入"
        elif delta >= 0.005:
            act, label = "buy", "加仓"
        elif delta <= -0.005:
            act, label = "sell", "减仓"
        else:
            act, label = "hold", "保持不变"

        actions.append({
            "code": c,
            "name": NAMES.get(c, c),
            "prev_weight": round(cw, 4),
            "raw_target": round(rt, 4),
            "target_weight": round(tw, 4),
            "delta": round(delta, 4),
            "action": act,
            "label": label,
        })

    actions.sort(key=lambda x: (order_rank.get(x["action"], 9), -abs(x["delta"]), -x["target_weight"]))
    return eff_w, actions


def make_c3_weight_fn(market: FastC3Market):
    """构造带持仓状态追踪的 C3 权重回调（每次回测需创建新实例）。"""
    state: dict[str, set[str]] = {"held": set()}

    def fn(sig_d: pd.Timestamp, _close_upto_sig: pd.DataFrame) -> dict[str, float]:
        sig = compute_signal(market, asof=sig_d, prev_held_offense=state["held"])
        state["held"] = set(sig["offense_picks"])
        return sig["weights"]

    return fn


def load_c3_market() -> tuple[FastC3Market, pd.DataFrame]:
    close = load_panel("close", ALL_CODES)
    open_ = load_panel("open", ALL_CODES).reindex_like(close)
    amount = load_amount_panel(close.index, POOL)
    est_premium, nav_dates = load_premium_panel(close.index, NAV_CODES, lag_days=NAV_LAG_DAYS)
    market = FastC3Market(close=close, amount=amount, est_premium=est_premium, nav_dates=nav_dates)
    return market, open_


def print_signal(
    sig: dict,
    eff_weights: dict[str, float] | None = None,
    actions: list[dict] | None = None,
) -> None:
    print(f"\nC3 多国宽基信号日：{pd.Timestamp(sig['asof']).date()}")
    print("-" * 100)
    print(f"{'分组':<6}{'代码':<8}{'名称':<8}{'收盘':>8}{'12M':>8}{'63日波':>8}{'距200线':>9}{'溢价(T-2)':>10}{'状态':>10}")
    for c in POOL:
        s = sig["stats"][c]
        prem_str = f"{s['premium']:+.2%}" if s["premium"] is not None else "-"
        if s["selected"]:
            st_str = "★入选"
        elif not s["pit_ok"]:
            st_str = "未入池"
        elif s["prem_status"] == "blocked_entry":
            st_str = "溢价禁买"
        elif s["prem_status"] == "forced_exit":
            st_str = "溢价止盈"
        elif s["eligible"]:
            st_str = "合格"
        else:
            st_str = "不合格"
        r12 = f"{s['ret12']:+.1%}" if pd.notna(s["ret12"]) else "-"
        v63 = f"{s['vol63']:.1%}" if pd.notna(s["vol63"]) else "-"
        dma = f"{s['dist_ma']:+.1%}" if pd.notna(s["dist_ma"]) else "-"
        cl = f"{s['close']:.3f}" if pd.notna(s["close"]) else "-"
        print(f"{s['group_label']:<6}{c:<8}{s['name']:<8}{cl:>8}{r12:>8}{v63:>8}{dma:>9}{prem_str:>10}{st_str:>10}")
    print("-" * 100)
    print(f"沪深300 > 200日线：{'是' if sig['a_share_on'] else '否'}（红利低波看自身200日线）　防守锚：{NAMES[sig['bond_code']]}({sig['bond_code']})")
    print(f"结论：{sig['reason']}")
    show_w = eff_weights if eff_weights is not None else sig["weights"]
    print("\n目标仓位（经 5% 死区过滤）：")
    for c, w in sorted(show_w.items(), key=lambda kv: -kv[1]):
        if w > 0.001:
            print(f"  {NAMES.get(c, c):<8}({c})  {w:>6.1%}")
    if actions is not None:
        print(f"\n本周调仓指令（相对上周仓位，死区 {BAND:.0%}）：")
        for a in actions:
            print(f"  [{a['label']}] {a['name']}({a['code']}): {a['delta']:+.1%} ({a['prev_weight']:.1%} -> {a['target_weight']:.1%}, 模型原目标 {a['raw_target']:.1%})")


def check() -> None:
    from backtest import Backtester

    market, open_ = load_c3_market()
    weekly = weekly_signal_dates(market.close.index, target_weekday=TARGET_WEEKDAY)
    bt = Backtester(market.close, open_, cost=0.0005, min_history=20)
    res = bt.run(make_c3_weight_fn(market), start="2015-01-12", signal_dates=weekly, band=BAND)
    s = res.stats()
    print(
        f"C3 v3.1 周四周频 2015-01 ~ {res.nav.index[-1].date()}  年化 {s['年化收益']:.2%}  "
        f"波动 {s['年化波动']:.2%}  夏普 {s['夏普']:.2f}  最大回撤 {s['最大回撤']:.2%}  "
        f"卡玛 {s['卡玛']:.2f}（单边 0.05%，交易带 {BAND:.0%}）"
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--signal", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--asof", default=None)
    args = ap.parse_args()

    if args.check:
        check()
        return
    if args.signal:
        market, open_ = load_c3_market()
        from backtest import Backtester

        weekly = weekly_signal_dates(market.close.index, target_weekday=TARGET_WEEKDAY)
        bt = Backtester(market.close, open_, cost=0.0005, min_history=20)
        res = bt.run(make_c3_weight_fn(market), start="2015-01-12", signal_dates=weekly, band=BAND)
        prev_weights = (
            {c: float(v) for c, v in res.weights.iloc[-1].items() if pd.notna(v) and float(v) > 1e-6}
            if not res.weights.empty
            else {}
        )
        prev_held = {c for c in POOL if prev_weights.get(c, 0.0) > 1e-6}
        if GOLD in prev_held and prev_weights.get(GOLD, 0.0) <= GOLD_SLEEVE + 0.005:
            prev_held.discard(GOLD)
        sig = compute_signal(
            market,
            pd.Timestamp(args.asof) if args.asof else None,
            prev_held_offense=prev_held,
        )
        eff_w, actions = apply_no_trade_band(sig["weights"], prev_weights, sig["bond_code"], band=BAND)
        print_signal(sig, eff_w, actions)
        return
    ap.print_help()


if __name__ == "__main__":
    main()
