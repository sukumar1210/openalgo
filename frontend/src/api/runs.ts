// api/runs.ts
// Runs: strategies trading together in the Sandbox with money of their own,
// from blueprints/runs.py. Every refusal comes back as a 400 whose message is
// written for the trader; errorMessage() reads it.

import { webClient } from './client'
import type { PerformanceSummary } from './strategy-dashboard'

export type RunStatus = 'draft' | 'active' | 'paused' | 'stopped'
export type RunMode = 'isolated' | 'shared'
export type RunPolicy = 'reset' | 'own' | 'pooled'
export type RunLimit = 'capital' | 'fixed'
export type AllocationKind = 'fixed' | 'percent'
export type Sizing = 'platform' | 'self'
/** copy: each strategy runs once and its trades are copied in, scaled. direct: each places its own orders in the Run's account. */
export type RunExecution = 'copy' | 'direct'
/** A direct Run's member, as its Run page shows it (services/run_service._member_states). */
export type MemberState = 'running' | 'not_let_in' | 'error' | 'stopped' | 'waiting'

/** What a runtime last reported about its own health (services/run_status.read). */
export interface RuntimeStatus {
  state: 'healthy' | 'warning' | 'fault' | 'unknown'
  reason: string
  message: string
  as_of: string | null
}

export interface RunMember {
  id: number
  seat: string
  label: string
  script_id: string
  allocation_kind: AllocationKind
  allocation_value: number
  /** In rupees, worked out from the Run's capital. */
  allocated: number
  sizing: Sizing
  capital_dependent: boolean
  settings: {
    exchange: string
    schedule: { start: string; stop: string | null; days: string[] }
    symbols: string[]
    script_name: string
    file_name: string
    code_hash: string
    /** A direct member's own settings (ALGO_*). */
    env?: Record<string, string>
    /** A direct member pinned to a launcher, which writes a ledger and reports Health. */
    launcher?: boolean
  }
  fingerprint: string
  order_name: string
  /** A direct member on the version in force: how it is doing today. */
  state?: MemberState
  state_message?: string
  launcher?: boolean
  env?: Record<string, string>
  runtime_status?: RuntimeStatus | null
}

export interface RunVersion {
  number: number
  effective_from: string
  capital: number
  mode: RunMode
  policy: RunPolicy
  limit: RunLimit
  loss_limit_pct: number | null
  execution: RunExecution
  members: RunMember[]
}

export interface RunDayRow {
  seat: string
  trade_date: string
  opening_capital: number
  transfer: number
  limit: number
  closing_balance: number | null
  gross: number | null
  charges: number | null
  net: number | null
  trades: number | null
  closed: boolean
}

export interface OpenPosition {
  symbol: string
  exchange: string
  quantity: number
  average_price: number
  ltp: number
  pnl: number
}

export interface SeatToday {
  seat: string
  label: string
  opening: number | null
  transfer: number | null
  limit: number | null
  loss_limit: number | null
  stopped: boolean
  net: number | null
  charges: number | null
  trades: number
  exposure: number
  positions: OpenPosition[]
}

export interface RunToday {
  date: string
  /** Whether today's open has happened (09:05 on a trading day). */
  opened: boolean
  seats: SeatToday[]
  members: { seat: string; label: string; capital: number }[]
}

export interface CopyRow {
  time: string | null
  member: string
  seat: string | null
  symbol: string | null
  action: 'BUY' | 'SELL'
  quantity: number
  price: number | null
  status: 'claimed' | 'placed' | 'refused'
  reason: string | null
}

export interface RunSource {
  name: string
  fingerprint: string
  status: string
  running: boolean
  reference_capital: number
  schedule: { start: string; stop: string | null; days: string[] } | null
  /** The Runs that copy it today. */
  runs: string[]
}

export interface RunEvent {
  kind: string
  detail: Record<string, unknown>
  at: string | null
}

export interface Run {
  id: number
  name: string
  status: RunStatus
  version: RunVersion
  /** An edit that applies from a later day, if one is saved. */
  upcoming: RunVersion | null
  accounts: Record<string, string>
  days: RunDayRow[]
  today: RunToday
  copies?: CopyRow[]
  sources?: RunSource[]
  events?: RunEvent[]
  /** After Pause, Kill switch or Stop on a direct Run: the strategies whose process did not stop. */
  did_not_stop?: string[]
  /** Its money over every account it opened (services/run_service._run_money). */
  money?: RunMoney
  /** On /runs: how many positions its accounts hold, and its launchers' worst Health. */
  open_positions?: number
  health?: RuntimeStatus['state'] | null
  /** A Shared direct Run's figures by strategy, and what no strategy's name claims. */
  split?: RunSplit | null
}

export interface MoneyParts {
  gross: number
  charges: number
  net: number
}

export interface RunMoney {
  initial_capital: number
  equity: number
  cash: number
  margin_used: number
  unrealized: number
  today: MoneyParts
  total: MoneyParts
}

export interface SplitPosition {
  symbol: string
  exchange: string
  product: string
  quantity: number
}

export interface RunSplit {
  today: {
    members: (MoneyParts & { label: string; positions: SplitPosition[]; fills: number })[]
    not_attributed: MoneyParts & { positions: SplitPosition[]; fills: number }
    flagged: string[]
  } | null
  days: { date: string; members: (MoneyParts & { label: string })[]; not_attributed: MoneyParts }[]
}

export interface MemberInput {
  script_id: string
  label?: string
  allocation_kind: AllocationKind
  allocation_value: number
  sizing?: Sizing
  capital_dependent?: boolean
  /** A direct member's own schedule. */
  schedule?: { start: string; stop: string; days: string[] }
  /** A direct member's own settings (ALGO_*). */
  env?: Record<string, string>
}

export interface RunDefinition {
  name?: string
  capital: number
  mode: RunMode
  policy: RunPolicy
  limit: RunLimit
  loss_limit_pct: number | null
  members: MemberInput[]
  execution?: RunExecution
}

/** What the Run form offers a direct member: the setting names, and which strategies are launchers. */
export interface FormOptions {
  setting_names: string[]
  launchers: string[]
}

export async function getFormOptions() {
  const response = await webClient.get<{ data: FormOptions }>(`${base}/form-options`)
  return response.data.data
}

/** One day of a P&L series: every figure after charges except ``pnl``. */
export interface PnlDay {
  date: string
  opening: number
  transfer: number
  /** Before charges. */
  pnl: number
  charges: number
  net: number
  trades: number
  cumulative: number
  /** What the account's balance moved by: the net if it paid its charges, else the gross. */
  account?: number
}

export interface PnlSeries {
  key: string
  name: string
  kind: 'run' | 'member' | 'main' | 'python' | 'module' | 'other' | 'combined' | 'backtest'
  daily: PnlDay[]
  summary: PerformanceSummary & {
    /** The capital the window opened with: each account's once. */
    basis?: number
    /** The sum of each day's `account`. */
    account_pnl?: number
    /** The last day's opening plus what that day moved the balance by. */
    capital_now?: number
    /** The net's return; `return_pct`, the drawdown and the days follow the balance. */
    net_return_pct?: number | null
  }
  /** True when the accounts paid the charges, false when they are only modelled, null for a mix. */
  charged?: boolean | null
  /** A strategy outside Runs: names other than its own that its orders in the window carry. */
  other_names?: string[]
}

export interface PnlData {
  series: PnlSeries[]
  combined: PnlSeries
  /** Set when a choice was already part of another and was counted once. */
  note?: string | null
}

export interface PnlQuery {
  runs?: number[]
  members?: [number, string][]
  main?: boolean
  strategies?: string[]
  from?: string
  to?: string
}

export interface Backtest {
  id: number
  run_id: number
  version: number | null
  from: string
  to: string
  status: 'running' | 'done' | 'failed'
  message: string | null
  replays: {
    fingerprint: string
    research_run_id: number
    status: string | null
    progress: number | null
    message: string | null
  }[]
  summary: PerformanceSummary | null
  created_at: string | null
  finished_at: string | null
  result?: {
    run: PnlSeries
    members: PnlSeries[]
    refused: number
    stopped: { date: string; seat: string }[]
  } | null
}

export interface AccountRow {
  token: string
  kind: 'run' | 'member' | 'source' | 'strategy'
  label: string
  status: 'active' | 'closed'
  starting_capital: number
  equity: number | null
  charges_today: number
  daily_loss_limit: number | null
  run: { id: number; name: string | null } | null
  opened: string | null
}

export interface AccountsOverview {
  main: { label: string; starting_capital: number; equity: number | null }
  accounts: AccountRow[]
}

export interface AccountEvent {
  date: string | null
  kind: string
  amount: number
  reason: string | null
  reference: string | null
}

export const runKeys = {
  all: ['runs'] as const,
  list: () => ['runs', 'list'] as const,
  run: (id: number) => ['runs', 'run', id] as const,
  sources: () => ['runs', 'sources'] as const,
  pnl: (query: PnlQuery) => ['runs', 'pnl', JSON.stringify(query)] as const,
  backtests: (id: number) => ['runs', 'backtests', id] as const,
  backtest: (id: number, backtestId: number) => ['runs', 'backtest', id, backtestId] as const,
  accounts: () => ['runs', 'accounts'] as const,
  accountEvents: (token: string) => ['runs', 'account-events', token] as const,
  formOptions: () => ['runs', 'form-options'] as const,
  overview: () => ['runs', 'overview'] as const,
  strategy: (id: string) => ['runs', 'strategy', id] as const,
  strategyTrades: (id: string, page: number) => ['runs', 'strategy', id, 'trades', page] as const,
  strategyDays: (id: string) => ['runs', 'strategy', id, 'days'] as const,
  preferences: () => ['runs', 'preferences'] as const,
}

/** How the Runs pages are set up, kept on the server: a presentation choice only. */
export interface PagePreferences {
  /** Keys of the P&L lines unselected in its filter; a line not listed is shown. */
  pnl_hidden: string[]
  /** The P&L page taken off the Runs tabs. */
  pnl_page_hidden: boolean
}

export async function getPagePreferences() {
  const response = await webClient.get<{ data: PagePreferences }>(`${base}/preferences`)
  return response.data.data
}

export async function setPagePreferences(change: Partial<PagePreferences>) {
  const response = await webClient.put<{ data: PagePreferences }>(`${base}/preferences`, change)
  return response.data.data
}

/** The trader-facing message of a refused request, or ``fallback``. */
export function errorMessage(error: unknown, fallback: string): string {
  const message = (error as { response?: { data?: { message?: string } } })?.response?.data?.message
  return message || fallback
}

const base = '/runs/api'

export async function listRuns() {
  const response = await webClient.get<{ data: Run[] }>(`${base}/runs`)
  return response.data.data
}

export async function getRun(id: number) {
  const response = await webClient.get<{ data: Run }>(`${base}/runs/${id}`)
  return response.data.data
}

export async function createRun(definition: RunDefinition) {
  const response = await webClient.post<{ data: Run }>(`${base}/runs`, definition)
  return response.data.data
}

export async function editRun(id: number, definition: RunDefinition) {
  const response = await webClient.put<{ data: Run }>(`${base}/runs/${id}`, definition)
  return response.data.data
}

export type RunAction = 'start' | 'pause' | 'kill' | 'stop'

export async function actOnRun(id: number, action: RunAction) {
  const response = await webClient.post<{ data: Run }>(`${base}/runs/${id}/${action}`)
  return response.data.data
}

export async function deleteRun(id: number) {
  await webClient.delete(`${base}/runs/${id}`)
}

export async function getSources() {
  const response = await webClient.get<{ data: RunSource[] }>(`${base}/sources`)
  return response.data.data
}

export function pnlParams(query: PnlQuery): URLSearchParams {
  const params = new URLSearchParams()
  if (query.runs?.length) params.set('runs', query.runs.join(','))
  if (query.members?.length)
    params.set('members', query.members.map(([run, seat]) => `${run}:${seat}`).join(','))
  if (query.main) params.set('main', '1')
  if (query.strategies?.length) params.set('strategies', query.strategies.join(','))
  if (query.from) params.set('from', query.from)
  if (query.to) params.set('to', query.to)
  return params
}

export async function getPnl(query: PnlQuery) {
  const response = await webClient.get<{ data: PnlData }>(`${base}/pnl?${pnlParams(query)}`)
  return response.data.data
}

export async function listBacktests(id: number) {
  const response = await webClient.get<{ data: Backtest[] }>(`${base}/runs/${id}/backtests`)
  return response.data.data
}

export async function startBacktest(id: number, from: string, to: string) {
  const response = await webClient.post<{ data: Backtest }>(`${base}/runs/${id}/backtests`, {
    from,
    to,
  })
  return response.data.data
}

export async function getBacktest(id: number, backtestId: number) {
  const response = await webClient.get<{ data: Backtest }>(
    `${base}/runs/${id}/backtests/${backtestId}`
  )
  return response.data.data
}

export async function getAccounts() {
  const response = await webClient.get<{ data: AccountsOverview }>(`${base}/accounts`)
  return response.data.data
}

export async function getAccountEvents(token: string) {
  const response = await webClient.get<{ data: AccountEvent[] }>(
    `${base}/accounts/${encodeURIComponent(token)}/events`
  )
  return response.data.data
}

export const MODE_LABEL: Record<RunMode, string> = { isolated: 'Isolated', shared: 'Shared' }
export const POLICY_LABEL: Record<RunPolicy, string> = {
  reset: 'Reset daily',
  own: 'Own result',
  pooled: 'Pooled',
}
export const STATUS_LABEL: Record<RunStatus, string> = {
  draft: 'Draft',
  active: 'Active',
  paused: 'Paused',
  stopped: 'Stopped',
}

// --------------------------------------------------------------------------- //
// Runs of strategies trading a Sandbox account of their own
// (services/strategy_runs_service.py). Read-only; no answer carries a key.
// --------------------------------------------------------------------------- //

/** Gross is what the trades made; charges what the account paid on its fills; net is gross less charges. */
export interface Money3 {
  gross: number
  charges: number
  net: number
}

export type SessionEnd =
  | 'running'
  | 'error'
  | 'failed'
  | 'ended'
  | 'by_hand'
  | 'on_schedule'
  | 'never'
export type TodayState = 'ran' | 'not_yet' | 'no_session' | 'not_scheduled'

export interface LastSession extends Money3 {
  date: string | null
  ended: SessionEnd
  error: string | null
  exit_code: number | null
  traded: boolean
  today: TodayState
}

export interface StrategyRunIdentity {
  id: string
  name: string
  order_tag: string
  file_name: string
  exchange: string | null
  mode: string
  status: string
  status_message: string
  is_running: boolean
  schedule: { start: string | null; stop: string | null; days: string[]; on: boolean }
}

export interface StrategyRunRow extends StrategyRunIdentity {
  account: {
    label: string
    starting_capital: number
    charges: boolean
    opened: string | null
    status: string
  }
  money: {
    capital: number
    equity: number
    cash: number
    margin_used: number
    unrealized: number
    today: Money3
    total: Money3
  }
  open_positions: number
  trades_today: number
  last_session: LastSession
  curve: { date: string; net: number; gross: number }[]
}

export interface RunsOverview {
  runs: StrategyRunRow[]
  totals: {
    capital: number
    equity: number
    open_positions: number
    trades_today: number
    today: Money3
    total: Money3
  }
  main_book: {
    capital: number
    equity: number
    today: number
    total: number
    trades_today: number
  } | null
  unavailable: { id: string; name: string; message?: string }[]
  closed_accounts: {
    label: string
    opened: string | null
    closed: string | null
    starting_capital: number
    net: number | null
  }[]
}

export interface RunSetting {
  name: string
  value: string | null
  source: 'own' | 'inherited' | 'unset'
}

export interface StrategyRunDay extends Money3 {
  date: string
  trades: number
  flat_at_close: boolean
  cumulative_gross: number
  cumulative_net: number
}

export interface BookPosition {
  symbol: string
  exchange: string
  product: string
  quantity: number
  average_price: number
  ltp: number
  pnl: number
  unrealized_pnl: number
}

export interface BookOrder {
  orderid: string
  symbol: string
  exchange: string
  action: string
  quantity: number
  price: number
  pricetype: string
  product: string
  order_status: string
  average_price?: number
  timestamp: string
}

export interface BookTrade {
  orderid: string
  symbol: string
  exchange: string
  action: string
  quantity: number
  average_price: number
  product: string
  timestamp: string
}

export interface MoneyEvent {
  date: string | null
  kind: string
  amount: number
  reason: string | null
  reference: string | null
}

interface StrategyRunBase extends StrategyRunIdentity {
  settings: RunSetting[]
  ledger_run_name: string | null
}

export type StrategyRunPage =
  | (StrategyRunBase & { account_state: 'unavailable'; message: string })
  | (StrategyRunBase & { account_state: 'none' })
  | (StrategyRunRow &
      StrategyRunBase & {
        account_state: 'open'
        positions: BookPosition[]
        /** Today's orders and fills: the Sandbox books, current session only. */
        orderbook: BookOrder[]
        tradebook: BookTrade[]
        events: MoneyEvent[]
      })

export interface HistoryTrade {
  symbol: string
  exchange: string
  product: string
  action: string
  quantity: number
  price: number
  strategy: string
  timestamp: string
}

export async function getRunsOverview() {
  const response = await webClient.get<{ data: RunsOverview }>(`${base}/overview`)
  return response.data.data
}

export async function getStrategyRun(id: string) {
  const response = await webClient.get<{ data: StrategyRunPage }>(
    `${base}/strategy/${encodeURIComponent(id)}`
  )
  return response.data.data
}

export async function getStrategyRunTrades(id: string, page: number) {
  const response = await webClient.get<{
    data: { trades: HistoryTrade[]; page: number; pages: number; total: number }
  }>(`${base}/strategy/${encodeURIComponent(id)}/trades?page=${page}`)
  return response.data.data
}

export async function getStrategyRunDays(id: string) {
  const response = await webClient.get<{ data: StrategyRunDay[] }>(
    `${base}/strategy/${encodeURIComponent(id)}/days`
  )
  return response.data.data
}
