import { pct } from '../lib/format'
import type { Meta } from '../lib/types'

export function RulesPage({ meta }: { meta: Meta }) {
  const p = meta.params
  return (
    <>
      <section className="card">
        <h2>C3 多国宽基四步规则</h2>
        <ol className="steps">
          <li>
            <strong>PIT 动态入池与均线闸门</strong>
            <p>
              覆盖 6 大正交宏观分组（A股 4 只、港股 2 只、美股 2 只、德/日 2 只、大宗商品 3 只、黄金 1 只），
              须满足上市满 {p.pit_min_days ?? 260} 个交易日且近 20 日日均成交额 ≥ 2,000 万元；A 股进攻宽基
              （沪深300/创业板/中证1000）看沪深300 站上 200 日线，红利低波（512890）与其余 5 大分组均独立看自身 200 日线。
            </p>
          </li>
          <li>
            <strong>跨境溢价门控与跨组 Top {p.top_k ?? 2}</strong>
            <p>
              对港股、美股、欧日与商品 ETF 采用滞后 2 日单位净值计算参考溢价（未持仓 &gt;3% 禁新买并顺延，已持仓
              &gt;7% 强制止盈）。合格标的须满足 252 日涨幅 &gt; {pct(p.min_trend, 0)}，每宏观分组最多入选 1 只，
              按 252 日涨幅取前 {p.top_k ?? 2} 名。
            </p>
          </li>
          <li>
            <strong>波动率定仓与黄金双角色</strong>
            <p>
              每个进攻槽位仓位 = min(1, {pct(p.vol_target, 0)} / 63日年化波动) × {((1 - p.gold_sleeve) / (p.top_k ?? 2) * 100).toFixed(0)}%。
              黄金固定保留 {pct(p.gold_sleeve, 0)} 底仓，同时参与进攻排名；若入选 Top {p.top_k ?? 2}，黄金总仓位上限为{' '}
              {pct(p.gold_total_cap ?? 0.45, 0)}。
            </p>
          </li>
          <li>
            <strong>5% 调仓死区与周四执行</strong>
            <p>
              对已有持仓的非新开仓、非清仓腿，若目标仓位与当前仓位之差 &lt; {pct(meta.band ?? 0.05, 0)}，保持原仓位不动，
              差额自动由十年国债（511260）吸收以降低无效换手。每周四收盘后生成信号，次一交易日（周五）开盘执行。
            </p>
          </li>
        </ol>
      </section>

      <section className="card">
        <h2>参数</h2>
        <div className="params">
          <div>
            <span>标的池</span>
            <strong>{p.pool.length} 只 / 6 组</strong>
          </div>
          <div>
            <span>进攻槽位</span>
            <strong>Top {p.top_k ?? 2}</strong>
          </div>
          <div>
            <span>形成期</span>
            <strong>{p.lookback} 日</strong>
          </div>
          <div>
            <span>均线</span>
            <strong>{p.gate_ma} 日</strong>
          </div>
          <div>
            <span>目标波动</span>
            <strong>{pct(p.vol_target, 0)}</strong>
          </div>
          <div>
            <span>黄金双角色</span>
            <strong>{pct(p.gold_sleeve, 0)} / 上限 {pct(p.gold_total_cap ?? 0.45, 0)}</strong>
          </div>
          <div>
            <span>趋势阈值</span>
            <strong>&gt; {pct(p.min_trend, 0)}</strong>
          </div>
          <div>
            <span>溢价门控</span>
            <strong>&gt;3% 禁买 / &gt;7% 止盈</strong>
          </div>
          <div>
            <span>调仓死区</span>
            <strong>{pct(meta.band ?? 0.05, 0)}</strong>
          </div>
          <div>
            <span>成本假设</span>
            <strong>{pct(p.cost, 2)} 单边</strong>
          </div>
        </div>
      </section>

      <section className="card">
        <h2>要知道的风险</h2>
        <ul className="list">
          <li>
            <strong>跨市场分散的取舍。</strong>相比只集中 A 股 + 标普500 的 4 标的版，C3 主动放弃了部分单一美股顺风期收益，换取 2022 股债双杀及去美股情景下的抗跌韧性。
          </li>
          <li>
            <strong>换手与滑点敏感。</strong>多国轮动周频单边年化换手约 4.5 倍，实盘若冲击成本偏高（如 0.15% 单边），收益会回落约 1%。
          </li>
          <li>
            <strong>QDII 折溢价与限购。</strong>虽然已内置滞后 2 日 NAV 溢价门控，但极端行情下盘中实时溢价仍可能剧烈波动，下单前需复核场内 IOPV。
          </li>
          <li>
            <strong>历史不代表未来。</strong>样本内年化 {pct(meta.expected.cagr, 1)}，实盘请按 7–9% 理性预期。
          </li>
        </ul>
      </section>

      <section className="card muted-card">
        <h2>数据</h2>
        <p className="hint">
          行情采用腾讯财经/东方财富后复权日线、不复权日线与单位净值，每周四 16:35（北京时间）自动更新并发送周报邮件。若自动更新失败，页面会保留上一次信号并提示数据过期。
        </p>
      </section>
    </>
  )
}
