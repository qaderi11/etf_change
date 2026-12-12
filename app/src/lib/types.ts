export interface AssetStat {
  code: string
  name: string
  group?: string
  group_label?: string
  close: number
  ret12: number
  vol63: number
  ma200: number
  dist_ma: number
  pit_ok?: boolean
  premium?: number | null
  prem_status?: string
  eligible: boolean
  selected?: boolean
}

export interface Gate {
  open: boolean
  index: string
  close: number
  ma200: number
}

export interface QdiiItem {
  code: string
  name?: string
  group?: string
  group_label?: string
  premium: number | null
  status: string
  prev_held: boolean
  nav_date?: string | null
}

export interface RebalanceAction {
  code: string
  name: string
  prev_weight: number
  raw_target: number
  target_weight: number
  delta: number
  action: string
  label: string
}

export interface RebalanceInfo {
  band: number
  has_trades: boolean
  actions: RebalanceAction[]
}

export interface Latest {
  asof: string
  generated_at: string
  gate: Gate
  assets: AssetStat[]
  leaders?: string[]
  leader: string | null
  leader_name: string | null
  equity: number
  bond?: string
  qdii_alerts?: QdiiItem[]
  qdii_list?: QdiiItem[]
  weights: Record<string, number>
  raw_weights?: Record<string, number>
  prev_weights?: Record<string, number>
  rebalance?: RebalanceInfo
  reason: string
}

export interface NavPoint {
  date: string
  nav: number
  sp500: number | null
  hs300: number | null
}

export interface SignalRow {
  date: string
  leader: string | null
  leaders?: string[]
  leader_name: string
  weights: Record<string, number>
  gate: boolean
}

export interface StartRow {
  start: number
  cagr: number
  sharpe: number
  mdd: number
}

export interface FreqRow {
  freq: string
  cagr: number
  sharpe: number
  mdd: number
  cost: number
}

export interface Meta {
  version: string
  freq: string
  band: number
  params: {
    pool: string[]
    top_k?: number
    lookback: number
    gate_ma: number
    div_indep_ma?: boolean
    vol_window: number
    vol_target: number
    gold_sleeve: number
    gold_total_cap?: number
    min_trend: number
    cost: number
    bond?: string
    bond_early?: string
    pit_min_days?: number
    pit_min_amount?: number
    prem_no_entry?: number
    prem_force_exit?: number
    nav_lag_days?: number
    signal_weekday?: string
  }
  expected: {
    cagr: number
    vol: number
    sharpe: number
    mdd: number
    calmar: number
    start: string
    end: string
  }
  yearly: { year: number; ret: number }[]
  validation: {
    start_sensitivity: StartRow[]
    frequency: FreqRow[]
    t_stat_vs_ew: number
    excess_vs_ew: number
    note: string
  }
  generated_at: string
}

export interface AppData {
  latest: Latest
  nav: NavPoint[]
  history: SignalRow[]
  meta: Meta
}
