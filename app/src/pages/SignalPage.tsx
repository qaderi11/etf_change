import { Chip } from '../components/StatCard'
import { assetColor, assetName, cnDate, pct, signedPct } from '../lib/format'
import type { AssetStat, Latest, Meta } from '../lib/types'

const assetStatusChip = (a: AssetStat): { text: string; level: 'good' | 'warn' | 'bad' | 'neutral' } => {
  if (a.selected) return { text: '入选', level: 'good' }
  if (a.pit_ok === false) return { text: '未入池', level: 'neutral' }
  if (a.prem_status === 'blocked_entry') return { text: '溢价禁买', level: 'warn' }
  if (a.prem_status === 'forced_exit') return { text: '溢价止盈', level: 'bad' }
  if (a.eligible) return { text: '合格', level: 'good' }
  return { text: '不合格', level: 'neutral' }
}

export function SignalPage({ latest, meta }: { latest: Latest; meta: Meta }) {
  const entries = Object.entries(latest.weights).sort((a, b) => b[1] - a[1])
  const staleDays = Math.floor((Date.now() - new Date(`${latest.asof}T15:00:00+08:00`).getTime()) / 86400000)
  const leaders = new Set(latest.leaders ?? (latest.leader ? [latest.leader] : []))
  const alerts = latest.qdii_alerts ?? []

  return (
    <>
      <section className="hero">
        <div className="hero-head">
          <span className="eyebrow">本周目标仓位（C3 多国宽基）</span>
          <Chip
            text={latest.gate.open ? 'A股闸门开' : 'A股闸门关'}
            level={latest.gate.open ? 'good' : 'neutral'}
          />
        </div>

        <div className="bar" aria-hidden>
          {entries.map(([code, w]) => (
            <span key={code} style={{ width: `${w * 100}%`, background: assetColor(code) }} />
          ))}
        </div>

        <div className="weight-list">
          {entries.map(([code, w]) => (
            <div className="weight-row" key={code}>
              <span className="dot" style={{ background: assetColor(code) }} />
              <span className="name">{assetName(code)}</span>
              {leaders.has(code) && (
                <span className="tag">{code === '518880' ? '双角色' : 'Top 2'}</span>
              )}
              <strong>{pct(w, 1)}</strong>
            </div>
          ))}
        </div>

        <p className="reason">{latest.reason}</p>
      </section>

      <section className="card">
        <h2>A 股大盘闸门</h2>
        <div className="kv">
          <div>
            <span>沪深300 收盘</span>
            <strong>{latest.gate.close.toFixed(3)}</strong>
          </div>
          <div>
            <span>200 日均线</span>
            <strong>{latest.gate.ma200.toFixed(3)}</strong>
          </div>
          <div>
            <span>偏离</span>
            <strong className={latest.gate.open ? 'up' : 'down'}>
              {pct(latest.gate.close / latest.gate.ma200 - 1, 1)}
            </strong>
          </div>
        </div>
        <p className="hint">
          {latest.gate.open
            ? '沪深300 在 200 日均线上方，A 股分组（红利低波/沪深300/创业板/中证1000）有资格参与轮动。'
            : '沪深300 跌破 200 日均线，A 股分组暂停；港股、美股、欧日、商品与黄金仍独立按各自 200 日线参与跨市场轮动。'}
        </p>
      </section>

      <section className="card">
        <h2>资产体检（6 大宏观分组 · {latest.assets.length} 只标的）</h2>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>分组</th>
                <th>资产</th>
                <th className="r">12M</th>
                <th className="r">63日波</th>
                <th className="r">距200线</th>
                <th className="r">溢价</th>
                <th className="r">状态</th>
              </tr>
            </thead>
            <tbody>
              {latest.assets.map((a) => {
                const chip = assetStatusChip(a)
                return (
                  <tr key={a.code} className={a.eligible || a.selected ? '' : 'dim'}>
                    <td>{a.group_label ?? '-'}</td>
                    <td>
                      <span className="dot" style={{ background: assetColor(a.code) }} />
                      {a.name}
                    </td>
                    <td className={`r ${a.ret12 >= 0 ? 'up' : 'down'}`}>{signedPct(a.ret12, 1)}</td>
                    <td className="r">{pct(a.vol63, 1)}</td>
                    <td className={`r ${a.dist_ma >= 0 ? 'up' : 'down'}`}>{signedPct(a.dist_ma, 1)}</td>
                    <td className="r">
                      {a.premium != null ? signedPct(a.premium, 1) : '-'}
                    </td>
                    <td className="r">
                      <Chip text={chip.text} level={chip.level} />
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
        <p className="hint">
          每宏观分组最多入选 1 只，按 252 日涨幅（需 &gt;{(meta.params.min_trend * 100).toFixed(0)}%）取 Top {meta.params.top_k ?? 2}；
          跨境与商品 ETF 叠加 T-2 单位净值溢价门控（未持仓 &gt;3% 禁新买，已持仓 &gt;7% 止盈）。
        </p>
        {alerts.length > 0 && (
          <p className="hint">
            本期溢价提示：
            {alerts
              .filter((x) => x.premium != null)
              .map((x) => `${x.name ?? x.code} ${signedPct(x.premium as number, 2)}`)
              .join('、')}
          </p>
        )}
      </section>

      <section className="meta-strip">
        <div>
          <span>信号日</span>
          <strong>{cnDate(latest.asof)}</strong>
        </div>
        <div>
          <span>下次更新</span>
          <strong>每周四收盘后</strong>
        </div>
        <div>
          <span>频率</span>
          <strong>每周四 · Top 2</strong>
        </div>
      </section>

      {staleDays > 10 && (
        <div className="alert">数据已 {staleDays} 天未更新，可能抓取失败，请以券商行情为准。</div>
      )}

      <section className="card muted-card">
        <h2>长期基准（C3 多国宽基）</h2>
        <div className="kv">
          <div>
            <span>年化</span>
            <strong>{pct(meta.expected.cagr, 1)}</strong>
          </div>
          <div>
            <span>最大回撤</span>
            <strong>{pct(meta.expected.mdd, 1)}</strong>
          </div>
          <div>
            <span>夏普</span>
            <strong>{meta.expected.sharpe.toFixed(2)}</strong>
          </div>
        </div>
        <p className="hint">
          {meta.expected.start} 起的周四周频回测，含 0.05% 单边成本。样本内结果，实盘预期需打折。
        </p>
      </section>
    </>
  )
}
