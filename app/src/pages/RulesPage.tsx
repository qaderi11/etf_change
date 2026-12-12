import { pct } from '../lib/format'
import type { Meta } from '../lib/types'

export function RulesPage({ meta }: { meta: Meta }) {
  const p = meta.params
  return (
    <>
      <section className="card">
        <h2>四步规则</h2>
        <ol className="steps">
          <li>
            <strong>定合格资产</strong>
            <p>
              A 股三只（沪深300、中证500、创业板）要求沪深300 收盘站上 200 日均线；标普500
              要求自己站上 200 日均线。
            </p>
          </li>
          <li>
            <strong>选冠军与溢价门控</strong>
            <p>
              合格资产中，取过去 252 个交易日涨幅最大的一只（须 ≥ {pct(p.min_trend, 0)} 趋势阈值）。标普500
              叠加滞后 2 日单位净值溢价门控：未持仓且溢价 &gt; 3% 禁新买并顺延，已持仓且溢价 &gt; 7% 强制止盈。
            </p>
          </li>
          <li>
            <strong>定股票仓位</strong>
            <p>
              冠军仓位 = min(1, {pct(p.vol_target, 0)} / 63日年化波动) × {(1 - p.gold_sleeve) * 100}%。
              波动越高，仓位越低。
            </p>
          </li>
          <li>
            <strong>分配与执行</strong>
            <p>
              黄金固定 {pct(p.gold_sleeve, 0)}，其余配置十年国债（511260 上市满 20 日后自动由五年国债 511010
              切换）。每周四收盘后生成信号，次一交易日（周五）开盘执行。
            </p>
          </li>
        </ol>
      </section>

      <section className="card">
        <h2>参数</h2>
        <div className="params">
          <div>
            <span>形成期</span>
            <strong>{p.lookback} 日</strong>
          </div>
          <div>
            <span>均线</span>
            <strong>{p.gate_ma} 日</strong>
          </div>
          <div>
            <span>波动窗口</span>
            <strong>{p.vol_window} 日</strong>
          </div>
          <div>
            <span>目标波动</span>
            <strong>{pct(p.vol_target, 0)}</strong>
          </div>
          <div>
            <span>黄金底仓</span>
            <strong>{pct(p.gold_sleeve, 0)}</strong>
          </div>
          <div>
            <span>趋势阈值</span>
            <strong>{pct(p.min_trend, 0)}</strong>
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
            <strong>它不是 alpha 策略。</strong>相对等权的超额在统计上不显著，收益主要来自仓位管理与黄金、国债。
          </li>
          <li>
            <strong>会错过独立行情。</strong>沪深300 破位时 A 股资产全部暂停，2020、2021
            都因此错过过创业板和标普的强势段。
          </li>
          <li>
            <strong>周频成本更高。</strong>年换手约 1.1 倍，累计成本约为月频的两倍；单边成本超过 0.15%
            时优势消失。
          </li>
          <li>
            <strong>QDII 溢价门控。</strong>标普500 采用滞后 2 日单位净值计算参考溢价，未持仓 &gt;3%
            禁止新买，已持仓 &gt;7% 强制溢价止盈（实盘成交仍需关注盘中实时折溢价）。
          </li>
          <li>
            <strong>历史不代表未来。</strong>样本内年化 {pct(meta.expected.cagr, 1)}，实盘请按 8–10% 预期。
          </li>
        </ul>
      </section>

      <section className="card muted-card">
        <h2>数据</h2>
        <p className="hint">
          行情采用腾讯财经/东方财富后复权日线与单位净值，每周四收盘后生成信号。若自动更新失败，页面会保留上一次信号并提示数据过期。
        </p>
      </section>
    </>
  )
}
