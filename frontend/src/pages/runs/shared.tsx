// pages/runs/shared.tsx
// What the Runs pages share: their tabs, how a figure is coloured, a Run's
// status, its totals for today, and its history told in sentences.

import { useQuery } from '@tanstack/react-query'
import { type ReactNode, useMemo } from 'react'
import { Link, useLocation } from 'react-router'
import type {
  LastSession,
  MemberState,
  Money3,
  Run,
  RunEvent,
  RunStatus,
  RuntimeStatus,
} from '@/api/runs'
import { getPagePreferences, runKeys, STATUS_LABEL } from '@/api/runs'
import { Badge } from '@/components/ui/badge'
import { cn, makeFormatCurrency } from '@/lib/utils'
import { useAuthStore } from '@/stores/authStore'

const TABS = [
  { href: '/runs', label: 'Runs' },
  { href: '/runs/pnl', label: 'P&L calendar' },
  { href: '/runs/compare', label: 'Compare runs' },
  { href: '/runs/accounts', label: 'Accounts' },
]

/** A Run's own pages (/runs/12, /runs/new, /runs/12/edit) sit under the Runs tab. */
const RUN_PAGE = /^\/runs\/(\d+|new)(\/|$)/

/** The Runs tabs: every Run, the P&L calendar, comparing Runs, and the accounts. */
export function RunsNav() {
  const { pathname } = useLocation()
  // The P&L page can be taken off the tabs; it says how to bring it back.
  const preferences = useQuery({ queryKey: runKeys.preferences(), queryFn: getPagePreferences })
  const tabs = preferences.data?.pnl_page_hidden ? TABS.filter((t) => t.href !== '/runs/pnl') : TABS
  // Matched against every tab, shown or not, so the hidden P&L page marks no tab
  // as current rather than falling back to Runs.
  const current = RUN_PAGE.test(pathname)
    ? '/runs'
    : TABS.filter((t) => pathname === t.href || pathname.startsWith(`${t.href}/`)).sort(
        (a, b) => b.href.length - a.href.length
      )[0]?.href
  return (
    <nav aria-label="Runs" className="flex flex-wrap gap-1 border-b pb-2">
      {tabs.map((tab) => (
        <Link
          key={tab.href}
          to={tab.href}
          aria-current={current === tab.href ? 'page' : undefined}
          className={cn(
            'rounded-md px-3 py-1.5 text-sm font-medium',
            current === tab.href
              ? 'bg-primary text-primary-foreground'
              : 'text-muted-foreground hover:bg-accent hover:text-foreground'
          )}
        >
          {tab.label}
        </Link>
      ))}
    </nav>
  )
}

/** Green for a gain, red for a loss, nothing for zero or no figure. */
export function tone(value: number | null | undefined): string {
  if (!value) return ''
  return value > 0 ? 'text-green-600 dark:text-green-500' : 'text-red-600 dark:text-red-500'
}

export function useMoney() {
  const { user } = useAuthStore()
  return useMemo(() => makeFormatCurrency(user?.broker), [user?.broker])
}

export function StatusBadge({ status }: { status: RunStatus }) {
  const variant = status === 'active' ? 'default' : status === 'paused' ? 'secondary' : 'outline'
  return <Badge variant={variant}>{STATUS_LABEL[status]}</Badge>
}

/** A Run's totals today: capital, the day so far, what it holds against its limits. */
export function runToday(run: Run) {
  const seats = run.today.seats
  const opened = run.today.opened
  const sum = (pick: (s: (typeof seats)[number]) => number | null) =>
    seats.reduce((total, s) => total + (pick(s) ?? 0), 0)
  return {
    opened,
    capital: opened ? sum((s) => s.opening) : run.version.capital,
    net: opened ? sum((s) => s.net) : null,
    charges: opened ? sum((s) => s.charges) : null,
    exposure: sum((s) => s.exposure),
    limit: opened ? sum((s) => s.limit) : null,
    stopped: seats.filter((s) => s.stopped).map((s) => s.label),
  }
}

/** Its net since it started: every booked day, and today as it stands. */
export function netSinceStart(run: Run): number | null {
  if (!run.days.length) return null
  const booked = run.days.filter((d) => d.closed).reduce((t, d) => t + (d.net ?? 0), 0)
  const open = run.days.some((d) => !d.closed && d.trade_date === run.today.date)
  return booked + (open ? (runToday(run).net ?? 0) : 0)
}

export function firstDay(run: Run): string | null {
  return run.days.length ? run.days[0].trade_date : null
}

/** What happened to a Run, in words. */
export function describeEvent(event: RunEvent, direct = false): string {
  const d = event.detail as Record<string, string | number | undefined>
  if (direct && event.kind === 'paused') return 'Paused: its strategies were stopped'
  if (direct && event.kind === 'killed')
    return 'Kill switch: its strategies were stopped, its intraday positions closed and its intraday orders cancelled'
  switch (event.kind) {
    case 'member_not_let_in':
      return `${d.label} not let in on ${d.day}: ${d.reason}`
    case 'release_recorded':
      return `${d.label}: what is compared on a new release was recorded on ${d.release}`
    case 'release_adopted':
      return `${d.label} took ${d.release} on ${d.day} (was ${d.previous}); its adapter, declaration, model and rule files compared equal`
    case 'member_did_not_stop':
      return `${d.label} did not stop when asked and is still trading in this Run's account`
    case 'created':
      return 'Defined'
    case 'edited':
      return `Edit saved; it applies from ${d.effective_from}`
    case 'started':
      return 'Started'
    case 'paused':
      return 'Paused: no new copies; what the accounts hold stays until the square-off'
    case 'killed':
      return 'Kill switch: paused and everything the accounts held was closed'
    case 'stopped':
      return 'Stopped for good; the accounts keep their history'
    case 'day_opened':
      return `Day ${d.day} opened on version ${d.version}`
    case 'not_opened':
      return `Day ${d.day} not opened: ${d.reason}`
    case 'backtest':
      return `Backtest asked for ${d.first} to ${d.last}`
    default:
      return event.kind.replace(/_/g, ' ')
  }
}

/** A time as the trader reads it: IST, to the minute. */
export function istTime(iso: string | null): string {
  if (!iso) return '-'
  const stamp = new Date(iso.endsWith('Z') || iso.includes('+') ? iso : `${iso}Z`)
  return stamp.toLocaleString('en-IN', {
    timeZone: 'Asia/Kolkata',
    day: '2-digit',
    month: 'short',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  })
}

export function Kpi({
  label,
  value,
  className,
  hint,
}: {
  label: string
  value: ReactNode
  className?: string
  hint?: ReactNode
}) {
  return (
    <div className="rounded-lg border bg-card p-4">
      <p className="text-sm text-muted-foreground">{label}</p>
      <p className={cn('mt-1 text-xl font-semibold tabular-nums', className)}>{value}</p>
      {hint && <p className="mt-1 text-xs text-muted-foreground">{hint}</p>}
    </div>
  )
}

/** An account's money movements, as the Accounts tab and a run's Money tab name them. */
export const EVENT_LABEL: Record<string, string> = {
  open: 'Opened',
  deposit: 'Added',
  withdraw: 'Taken out',
  transfer: 'Moved by the P&L policy',
  charges: 'Charges on a fill',
  close: 'Closed',
}

// --------------------------------------------------------------------------- //
// Runs of strategies with an account of their own
// --------------------------------------------------------------------------- //

const STRATEGY_STATUS: Record<string, string> = {
  running: 'Running',
  error: 'Error',
  scheduled: 'Scheduled',
  paused: 'Paused',
  stopped: 'Stopped',
  manually_stopped: 'Stopped by hand',
}

export function StrategyStatusBadge({ status, message }: { status: string; message?: string }) {
  const variant =
    status === 'running' ? 'default' : status === 'error' ? 'destructive' : 'secondary'
  return (
    <Badge variant={variant} title={message}>
      {STRATEGY_STATUS[status] ?? status}
    </Badge>
  )
}

/** A day as the trader reads it: 04 Dec. */
export function shortDate(iso: string | null): string {
  if (!iso) return '-'
  return new Date(`${iso.slice(0, 10)}T00:00:00`).toLocaleDateString('en-IN', {
    day: '2-digit',
    month: 'short',
  })
}

const ENDED: Record<LastSession['ended'], string> = {
  running: 'running now',
  error: 'stopped with an error',
  failed: 'ended early with an error',
  ended: 'ended by itself before its stop time',
  by_hand: 'stopped by hand',
  on_schedule: 'stopped on schedule',
  never: 'never run',
}

/**
 * The last session in words: when, what it made after charges, how it ended,
 * and its error text when it reported one. "No session today" is its own
 * line, apart from a session that ran without a trade.
 */
export function describeLastSession(
  last: LastSession,
  money: (v: number) => string
): { headline: string; detail: string | null; noSessionToday: boolean } {
  const noSessionToday = last.today === 'no_session'
  if (last.ended === 'never' || !last.date) {
    return { headline: 'Never run', detail: last.error, noSessionToday }
  }
  const result = last.traded ? `net ${money(last.net)}` : 'ran, no trade'
  // The host keeps no time for its error, so it is shown as where things stand
  // now, never as how the last session ended: it may be a later start refused.
  if (last.ended === 'error') {
    return {
      headline: `${shortDate(last.date)}: ${result}. Now ${ENDED.error}`,
      detail: last.error,
      noSessionToday,
    }
  }
  const how =
    last.ended === 'failed' && last.exit_code != null
      ? `${ENDED.failed} (exit code ${last.exit_code})`
      : ENDED[last.ended]
  return {
    headline: `${shortDate(last.date)}: ${result}, ${how}`,
    detail: last.error,
    noSessionToday,
  }
}

export function LastSessionText({ last }: { last: LastSession }) {
  const money = useMoney()
  const { headline, detail, noSessionToday } = describeLastSession(last, money)
  return (
    <div className="space-y-0.5">
      {noSessionToday && <p className="font-medium text-amber-600">No session today</p>}
      <p className={cn(noSessionToday && 'text-xs text-muted-foreground')}>{headline}</p>
      {detail && <p className="text-xs text-destructive">{detail}</p>}
    </div>
  )
}

/** Gross, charges and net, side by side. */
export function MoneyParts({ value, className }: { value: Money3; className?: string }) {
  const money = useMoney()
  return (
    <span className={cn('tabular-nums', className)}>
      <span className={tone(value.gross)}>{money(value.gross)}</span>
      <span className="text-muted-foreground"> gross, </span>
      <span>{money(value.charges)}</span>
      <span className="text-muted-foreground"> charges, </span>
      <span className={cn('font-semibold', tone(value.net))}>{money(value.net)}</span>
      <span className="text-muted-foreground"> net</span>
    </span>
  )
}

/** The dialogs and lines a direct Run shows (docs/design/63-runs/README.md, "Direct Runs"). */
export const DIRECT_TEXT = {
  pause:
    'Pause stops every strategy in this Run now. What its accounts hold, and any orders still open, stay until the 15:15 square-off. Press Start to let the strategies trade again.',
  kill: 'The kill switch pauses this Run, and closes every intraday position and cancels every open intraday order in its accounts, now. Delivery and carry-forward positions are not closed.',
  stop: 'Stop ends this Run for good. Its strategies are stopped and removed from it. Its accounts keep their history.',
  charges: 'Charges: every fill is charged; the main Sandbox book is not.',
  lossLimit:
    'Counts intraday positions only. Delivery and carry-forward positions are not limited, not squared off at 15:15 and not closed by the kill switch.',
  sizing: 'Order sizing: decided by the strategy',
}

/** The sentence a direct Run's page shows for a strategy whose process did not stop. */
export function didNotStop(label: string, action: 'pause' | 'kill' | 'stop'): string {
  return `${label} did not stop when asked and is still trading in this Run's account. Press ${
    action === 'stop' ? 'Stop' : 'Pause'
  } again; if it is still running, restart OpenAlgo.`
}

const MEMBER_STATE_LABEL: Record<MemberState, string> = {
  running: 'Running',
  not_let_in: 'Not let in today',
  error: 'Error',
  stopped: 'Stopped for today',
  waiting: 'Waiting',
}

export function MemberStateBadge({ state }: { state: MemberState }) {
  return (
    <Badge
      variant={state === 'error' ? 'destructive' : state === 'running' ? 'default' : 'outline'}
    >
      {MEMBER_STATE_LABEL[state]}
    </Badge>
  )
}

const HEALTH_TONE: Record<string, string> = {
  healthy: 'text-green-600 dark:text-green-500',
  warning: 'text-amber-600 dark:text-amber-500',
  fault: 'text-red-600 dark:text-red-500',
  unknown: 'text-muted-foreground',
}

/** A launcher's Health as its status file says it; nothing for a plain script. */
export function Health({ status }: { status: RuntimeStatus | null | undefined }) {
  if (!status) return <span className="text-muted-foreground">-</span>
  return (
    <span className={HEALTH_TONE[status.state] ?? ''}>
      {status.message}
      {status.source === 'shared' && (
        <span className="block text-muted-foreground">
          From the older shared status folder: this strategy has no report of its own.
        </span>
      )}
    </span>
  )
}
