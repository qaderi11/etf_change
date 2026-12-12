export const pct = (v: number, digits = 1) =>
  `${v >= 0 ? '' : '-'}${Math.abs(v * 100).toFixed(digits)}%`

export const signedPct = (v: number, digits = 1) =>
  `${v >= 0 ? '+' : '-'}${Math.abs(v * 100).toFixed(digits)}%`

export const num = (v: number, digits = 2) => v.toFixed(digits)

export const cnDate = (iso: string) => {
  const [y, m, d] = iso.split('-')
  return `${y}年${Number(m)}月${Number(d)}日`
}

export const shortDate = (iso: string) => {
  const [, m, d] = iso.split('-')
  return `${Number(m)}/${Number(d)}`
}

export const weekday = (iso: string) =>
  ['周日', '周一', '周二', '周三', '周四', '周五', '周六'][new Date(`${iso}T00:00:00`).getDay()]

export const assetName = (code: string): string =>
  ({
    '512890': '红利低波',
    '510300': '沪深300',
    '159915': '创业板',
    '512100': '中证1000',
    '510500': '中证500',
    '159920': '恒生ETF',
    '513130': '恒生科技',
    '513500': '标普500',
    '513100': '纳指100',
    '513030': '德国DAX',
    '513520': '日经225',
    '159985': '豆粕期货',
    '159980': '有色期货',
    '159981': '能化期货',
    '518880': '黄金ETF',
    '511010': '五年国债',
    '511260': '十年国债',
  })[code] ?? code

export const assetColor = (code: string): string =>
  ({
    '512890': '#3b6e8c',
    '510300': '#2c5282',
    '159915': '#b23a2f',
    '512100': '#c05621',
    '510500': '#6b7f99',
    '159920': '#6b46c1',
    '513130': '#805ad5',
    '513500': '#1f7a5c',
    '513100': '#2f855a',
    '513030': '#2b6cb0',
    '513520': '#319795',
    '159985': '#9c6644',
    '159980': '#b76e22',
    '159981': '#7f5539',
    '518880': '#b7791f',
    '511010': '#8a8578',
    '511260': '#8a8578',
  })[code] ?? '#8a8578'
