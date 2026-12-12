"""Email the freshly generated weekly C3 multi-country signal using QQ Mail SMTP over TLS."""
import html
import io
import json
import math
import os
import smtplib
import ssl
import statistics
import sys
from datetime import date
from email.message import EmailMessage
from pathlib import Path

NAMES = {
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

QDII_STATUS_LABELS = {
    "normal": "正常",
    "blocked_entry": "超3%禁新买",
    "holding_high_prem": "持仓观察(3%~7%)",
    "forced_exit": "超7%触发止盈",
    "unavailable": "净值暂缺",
}


def evaluate(nav, expected):
    """Match the PWA's 52-week sample and evaluation thresholds."""
    if len(nav) < 53:
        return None
    rows = nav[-53:]
    values = [row["nav"] for row in rows]
    if any(not math.isfinite(v) or v <= 0 for v in values):
        raise ValueError("净值数据无效，无法生成评估")
    cagr = values[-1] / values[0] - 1
    changes = [b / a - 1 for a, b in zip(values, values[1:])]
    vol = statistics.stdev(changes) * math.sqrt(52)
    peak = values[0]
    mdd = 0.0
    for value in values:
        peak = max(peak, value)
        mdd = min(mdd, value / peak - 1)
    levels = [
        2 if cagr < 0 else 1 if cagr < expected["cagr"] * .75 else 0,
        2 if vol > expected["vol"] * 1.6 else 1 if vol > expected["vol"] * 1.3 else 0,
        2 if mdd < expected["mdd"] * 1.5 else 1 if mdd < expected["mdd"] * 1.15 else 0,
    ]
    return {"cagr": cagr, "vol": vol, "mdd": mdd, "level": max(levels), "rows": rows}


def make_chart(rows):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(8, 3.6), layout="constrained")
    dates = [date.fromisoformat(row["date"]) for row in rows]
    for key, label, color in [("nav", "C3 Strategy", "#b23a2f"), ("sp500", "S&P 500 ETF", "#1f7a5c"), ("hs300", "CSI 300 ETF", "#2c5282")]:
        base = rows[0].get(key)
        if base is None or base <= 0:
            continue
        values = [(row[key] / base - 1) * 100 if row.get(key) is not None else float("nan") for row in rows]
        ax.plot(dates, values, label=label, color=color, linewidth=1.8)
    ax.axhline(0, color="#aaa", linewidth=.7)
    ax.set_title("52-week cumulative return (C3 v3.1 Multi-Country)")
    ax.set_ylabel("Return (%)")
    ax.grid(alpha=.2)
    ax.legend(loc="best", fontsize=8)
    fig.autofmt_xdate()
    output = io.BytesIO()
    fig.savefig(output, format="png", dpi=150)
    plt.close(fig)
    return output.getvalue()


def _format_rebalance_block(signal: dict) -> str:
    reb = signal.get("rebalance")
    if not isinstance(reb, dict):
        return ""
    band = reb.get("band", 0.05)
    actions = reb.get("actions") or []
    trade_lines = []
    band_lines = []
    for a in actions:
        act = a.get("action")
        code = a.get("code", "")
        name = a.get("name") or NAMES.get(code, code)
        prev_w = float(a.get("prev_weight", 0.0))
        tgt_w = float(a.get("target_weight", 0.0))
        raw_t = float(a.get("raw_target", tgt_w))
        delta = float(a.get("delta", tgt_w - prev_w))
        if act in ("sell_all", "sell", "buy_new", "buy"):
            trade_lines.append(
                f"  【{a.get('label', act)}】{name}（{code}）：{delta:+.1%}（{prev_w:.1%} → {tgt_w:.1%}）"
            )
        elif act == "hold_band":
            band_lines.append(
                f"  【带内不动】{name}（{code}）：维持 {tgt_w:.1%}（模型目标 {raw_t:.1%}，变动 < {band:.0%}）"
            )
    lines = [f"本周调仓指令（相对上周策略仓位，{band:.0%} 调仓死区）："]
    if trade_lines:
        lines.extend(trade_lines)
        lines.extend(band_lines)
    else:
        lines.append("  本周无需调仓（所有持仓变动均在 5% 死区内或与上周一致）。")
        lines.extend(band_lines)
    lines.append("  注：以上基于上周策略持仓测算；若实际账户持仓略有偏差，按「目标仓位 − 账户当前持仓」执行。")
    return "\n\n" + "\n".join(lines)


def format_email_content(signal: dict, nav: list, meta: dict) -> tuple[str, str, dict | None]:
    """Render email subject, plain-text body, and trailing 52-week evaluation."""
    result = evaluate(nav, meta["expected"])
    allocations = "\n".join(
        f"  {NAMES.get(code, code)}（{code}）：{weight:.1%}"
        for code, weight in sorted(signal["weights"].items(), key=lambda kv: -kv[1])
        if weight > 0
    )
    rebalance_block = _format_rebalance_block(signal)

    qdii_block = ""
    alerts = signal.get("qdii_alerts") or []
    if alerts:
        alert_lines = [
            f"  - {a['name']}({a['code']}，{a.get('group_label', '')})：参考溢价 {a['premium']:+.2%}（{QDII_STATUS_LABELS.get(a['status'], a['status'])}）"
            for a in alerts if a.get("premium") is not None
        ]
        if alert_lines:
            qdii_block = "\n跨境/商品溢价门控提示（T-2净值，>3%禁新买 / >7%持仓止盈）：\n" + "\n".join(alert_lines)
    elif signal.get("qdii_list"):
        qdii_block = "\n跨境/商品溢价门控（T-2净值）：本期 9 只跨境及商品 ETF 均未触发溢价拦截或止盈。"

    if result is None:
        assessment = "近 52 周表现评估：数据不足 53 个周度净值点，无法评估或绘制一年曲线。"
    else:
        status = ["正常", "关注", "异常"][result["level"]]
        assessment = (
            f"近 52 周表现评估：{status}（按应用内历史指标阈值）\n"
            f"  年化收益：{result['cagr']:.1%}（长期 {meta['expected']['cagr']:.1%}）\n"
            f"  年化波动率：{result['vol']:.1%}（长期 {meta['expected']['vol']:.1%}）\n"
            f"  最大回撤：{result['mdd']:.1%}（历史最大 {meta['expected']['mdd']:.1%}）\n"
            f"  周度区间：{result['rows'][0]['date']} 至 {result['rows'][-1]['date']}（周四标签）\n"
            "该状态仅表示指标相对历史阈值，不保证策略正确或未来表现。"
        )

    subject = f"ETF 轮动周报 (C3多国宽基) | 信号日期 {signal['asof']}"
    body = (
        f"ETF 轮动每周信号（C3 v3.1 多国宽基 Top 2 + 黄金双角色 + 5%死区）\n\n"
        f"行情截止：{signal['asof']}\n"
        f"信号生成：{signal['generated_at']}\n"
        f"执行节奏：每周四收盘后生成信号，次一交易日（周五）开盘执行。\n\n"
        f"目标仓位（经 5% 死区过滤）：\n{allocations}"
        f"{rebalance_block}\n\n"
        f"信号说明：{signal['reason']}{qdii_block}\n\n"
        f"{assessment}\n\n"
        "查看应用：https://qaderi11.github.io/etf_change/\n\n"
        "请核对行情截止日期；历史回测不代表未来收益。"
    )
    return subject, body, result


def main() -> None:
    sender = os.environ.get("QQ_MAIL_USER", "").strip()
    password = os.environ.get("QQ_MAIL_AUTH_CODE", "").strip()
    recipient = os.environ.get("EMAIL_TO", "").strip()
    if not all((sender, password, recipient)):
        raise SystemExit("请在 GitHub Actions Secrets 中设置 QQ_MAIL_USER、QQ_MAIL_AUTH_CODE 和 EMAIL_TO。")
    path = Path(sys.argv[1] if len(sys.argv) > 1 else "app/public/data/latest.json")
    signal = json.loads(path.read_text(encoding="utf-8"))
    nav = json.loads((path.parent / "nav.json").read_text(encoding="utf-8"))
    meta = json.loads((path.parent / "meta.json").read_text(encoding="utf-8"))
    subject, body, result = format_email_content(signal, nav, meta)

    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = sender
    message["To"] = recipient
    message.set_content(body)
    if result is not None:
        chart = make_chart(result["rows"])
        message.add_alternative(
            f"<html><body><pre style='font: 14px sans-serif; white-space: pre-wrap'>{html.escape(body)}</pre>"
            "<p>近 52 周累计收益曲线（以区间起点归零）</p>"
            "<img src='cid:nav-chart' alt='52-week cumulative return chart'></body></html>",
            subtype="html",
        )
        message.get_payload()[-1].add_related(chart, maintype="image", subtype="png", cid="<nav-chart>", filename="52-week-return.png", disposition="inline")
    with smtplib.SMTP_SSL("smtp.qq.com", 465, timeout=30, context=ssl.create_default_context()) as smtp:
        smtp.login(sender, password)
        smtp.send_message(message)
    print("信号邮件已交给邮件服务器。")


if __name__ == "__main__":
    main()
