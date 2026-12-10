// pages/runs/RunsHome.tsx
// Every strategy trading a Sandbox account of its own, one row each: its money
// today and in all (gross, charges, net), what it holds, and how its last
// session went. A row opens the run. Read-only: nothing here reaches the broker,
// and no account key ever reaches this page.

import { useQuery } from '@tanstack/react-query'
import { type ReactNode, useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router'
import { getRunsOverview, runKeys, type StrategyRunRow } from '@/api/runs'
import { PortfolioLineChart } from '@/components/portfolio/PortfolioLineChart'
import { Badge } from '@/components/ui/badge'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import {
  Table,
  TableBody,
  TableCell,
  TableFooter,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { cn } from '@/lib/utils'
import { COLORS } from './PnlReport'
import { RunsList } from './RunsIndex'
import {
  Kpi,
  LastSessionText,
  MoneyParts,
  RunsNav,
  StrategyStatusBadge,
  shortDate,
  tone,
  useMoney,
} from './shared'

type SortKey =
  | 'name'
  | 'status'
  | 'capital'
  | 'equity'
  | 'todayGross'
  | 'todayCharges'
  | 'todayNet'
  | 'totalGross'
  | 'totalCharges'
  | 'totalNet'
  | 'open'
  | 'trades'
  | 'last'

/** Each sortable column: its header and the value it sorts by. */
const COLUMNS: {
  key: SortKey
  label: string
  numeric: boolean
  value: (r: StrategyRunRow) => number | string
}[] = [
  { key: 'name', label: 'Run', numeric: false, value: (r) => r.account.label },
  { key: 'status', label: 'Status', numeric: false, value: (r) => r.status },
  { key: 'capital', label: 'Capital', numeric: true, value: (r) => r.money.capital },
  { key: 'equity', label: 'Equity', numeric: true, value: (r) => r.money.equity },
  { key: 'todayGross', label: 'Today gross', numeric: true, value: (r) => r.money.today.gross },
  {
    key: 'todayCharges',
    label: 'Today charges',
    numeric: true,
    value: (r) => r.money.today.charges,
  },
  { key: 'todayNet', label: 'Today net', numeric: true, value: (r) => r.money.today.net },
  { key: 'totalGross', label: 'Total gross', numeric: true, value: (r) => r.money.total.gross },
  {
    key: 'totalCharges',
    label: 'Total charges',
    numeric: true,
    value: (r) => r.money.total.charges,
  },
  { key: 'totalNet', label: 'Total net', numeric: true, value: (r) => r.money.total.net },
  { key: 'open', label: 'Open positions', numeric: true, value: (r) => r.open_positions },
  { key: 'trades', label: 'Trades today', numeric: true, value: (r) => r.trades_today },
  { key: 'last', label: 'Last session', numeric: false, value: (r) => r.last_session.date ?? '' },
]

function runPath(id: string, tab?: string) {
  return `/runs/strategy/${encodeURIComponent(id)}${tab ? `?tab=${tab}` : ''}`
}

export default function RunsHome() {
  const money = useMoney()
  const navigate = useNavigate()
  const [sort, setSort] = useState<{ key: SortKey; desc: boolean }>({ key: 'name', desc: false })
  const overview = useQuery({
    queryKey: runKeys.overview(),
    queryFn: getRunsOverview,
    refetchInterval: 30_000,
  })
  const data = overview.data
  const rows = useMemo(() => {
    const column = COLUMNS.find((c) => c.key === sort.key) ?? COLUMNS[0]
    const sorted = [...(data?.runs ?? [])].sort((a, b) => {
      const x = column.value(a)
      const y = column.value(b)
      return typeof x === 'number' && typeof y === 'number'
        ? x - y
        : String(x).localeCompare(String(y))
    })
    return sort.desc ? sorted.reverse() : sorted
  }, [data?.runs, sort])

  const sortBy = (key: SortKey) =>
    setSort((s) => ({
      key,
      desc: s.key === key ? !s.desc : COLUMNS.find((c) => c.key === key)!.numeric,
    }))

  // Retired: shown only while a strategy still trades, or traded, an account of its own.
  // Shown while any exist, and when they could not be read: an error is never hidden.
  const strategyAccounts =
    overview.isError ||
    (!!data && data.runs.length + data.unavailable.length + data.closed_accounts.length > 0)

  const curves = rows.map((r, i) => ({
    name: r.account.label,
    color: COLORS[i % COLORS.length],
    data: r.curve.map((p) => ({
      date: p.date,
      value: r.money.capital ? (p.net / r.money.capital) * 100 : 0,
    })),
  }))

  return (
    <div className="container mx-auto space-y-6 px-4 py-6">
      <RunsNav />
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Runs</h1>
          <p className="text-muted-foreground">
            Every Run, Direct and Copied, trading Sandbox accounts and money of its own. Nothing
            here reaches your broker.
          </p>
        </div>
      </div>

      <RunsList />

      {strategyAccounts && (
        <h2 className="pt-4 text-xl font-semibold tracking-tight">Strategy accounts</h2>
      )}
      {strategyAccounts && (
        <p className="text-sm text-muted-foreground">
          Strategies still trading a Sandbox account of their own, from before Runs. They keep
          adding money, taking it out and closing until each account is closed; a Run is how a
          strategy gets capital of its own now.
        </p>
      )}
      {data && data.runs.length > 0 && (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <Kpi label="Runs" value={data.runs.length} />
          <Kpi
            label="Capital and equity"
            value={money(data.totals.equity)}
            hint={`${money(data.totals.capital)} put in`}
          />
          <Kpi
            label="Today, net"
            value={money(data.totals.today.net)}
            className={tone(data.totals.today.net)}
            hint={<MoneyParts value={data.totals.today} />}
          />
          <Kpi
            label="Since opening, net"
            value={money(data.totals.total.net)}
            className={tone(data.totals.total.net)}
            hint={<MoneyParts value={data.totals.total} />}
          />
        </div>
      )}

      {strategyAccounts && (
        <Card>
          <CardHeader>
            <CardTitle>Each strategy's own account</CardTitle>
            <CardDescription>
              Gross is what the trades made, charges what the account paid on its fills, net is
              gross less charges. Today and the totals both include the open P&L of what each holds
              now.
            </CardDescription>
          </CardHeader>
          <CardContent className="overflow-x-auto">
            {overview.isLoading ? (
              <p className="text-sm text-muted-foreground">Loading your runs...</p>
            ) : !data ? (
              <p className="text-sm text-destructive">
                Your strategy accounts could not be read just now. Refresh the page to try again.
              </p>
            ) : data.runs.length === 0 ? (
              <div className="py-8 text-center">
                <p className="text-muted-foreground">
                  No strategy trades an account of its own now.
                </p>
              </div>
            ) : (
              <Table aria-label="Strategy accounts">
                <TableHeader>
                  <TableRow>
                    {COLUMNS.map((c) => (
                      <TableHead
                        key={c.key}
                        className={cn(c.numeric && 'text-right')}
                        aria-sort={
                          sort.key === c.key ? (sort.desc ? 'descending' : 'ascending') : 'none'
                        }
                      >
                        <button
                          type="button"
                          className="font-medium hover:text-foreground"
                          onClick={() => sortBy(c.key)}
                        >
                          {c.label}
                          {sort.key === c.key ? (sort.desc ? ' (high first)' : ' (low first)') : ''}
                        </button>
                      </TableHead>
                    ))}
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {rows.map((r) => (
                    <TableRow
                      key={r.id}
                      className="cursor-pointer"
                      onClick={() => navigate(runPath(r.id))}
                    >
                      <TableCell>
                        <Link
                          to={runPath(r.id)}
                          className="font-medium hover:underline"
                          onClick={(e) => e.stopPropagation()}
                        >
                          {r.account.label}
                        </Link>
                        <div className="text-xs text-muted-foreground">
                          {r.name}
                          {!r.account.charges && ' (fills not charged)'}
                        </div>
                      </TableCell>
                      <TableCell>
                        <StrategyStatusBadge status={r.status} message={r.status_message} />
                      </TableCell>
                      <Num value={money(r.money.capital)} />
                      <Num value={money(r.money.equity)} />
                      <Num
                        value={money(r.money.today.gross)}
                        className={tone(r.money.today.gross)}
                      />
                      <Num value={money(r.money.today.charges)} />
                      <Num
                        value={money(r.money.today.net)}
                        className={cn('font-semibold', tone(r.money.today.net))}
                      />
                      <Num
                        value={money(r.money.total.gross)}
                        className={tone(r.money.total.gross)}
                      />
                      <Num value={money(r.money.total.charges)} />
                      <Num
                        value={money(r.money.total.net)}
                        className={cn('font-semibold', tone(r.money.total.net))}
                      />
                      <TableCell className="text-right">
                        <Link
                          to={runPath(r.id, 'positions')}
                          className="tabular-nums text-primary hover:underline"
                          aria-label={`${r.open_positions} open positions of ${r.account.label}`}
                          onClick={(e) => e.stopPropagation()}
                        >
                          {r.open_positions}
                        </Link>
                      </TableCell>
                      <Num value={r.trades_today} />
                      <TableCell className="min-w-56 text-sm">
                        <LastSessionText last={r.last_session} />
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
                <TableFooter>
                  <TableRow>
                    <TableCell colSpan={2} className="font-medium">
                      Totals
                    </TableCell>
                    <Num value={money(data.totals.capital)} />
                    <Num value={money(data.totals.equity)} />
                    <Num
                      value={money(data.totals.today.gross)}
                      className={tone(data.totals.today.gross)}
                    />
                    <Num value={money(data.totals.today.charges)} />
                    <Num
                      value={money(data.totals.today.net)}
                      className={tone(data.totals.today.net)}
                    />
                    <Num
                      value={money(data.totals.total.gross)}
                      className={tone(data.totals.total.gross)}
                    />
                    <Num value={money(data.totals.total.charges)} />
                    <Num
                      value={money(data.totals.total.net)}
                      className={tone(data.totals.total.net)}
                    />
                    <Num value={data.totals.open_positions} />
                    <Num value={data.totals.trades_today} />
                    <TableCell />
                  </TableRow>
                  {data.main_book && (
                    <TableRow className="text-muted-foreground">
                      <TableCell colSpan={2}>
                        Main Sandbox book, for comparison
                        <div className="text-xs">Strategies without an account; never charged</div>
                      </TableCell>
                      <Num value={money(data.main_book.capital)} />
                      <Num value={money(data.main_book.equity)} />
                      <Num value={money(data.main_book.today)} />
                      <Num value={money(0)} />
                      <Num value={money(data.main_book.today)} />
                      <Num value={money(data.main_book.total)} />
                      <Num value={money(0)} />
                      <Num value={money(data.main_book.total)} />
                      <TableCell />
                      <Num value={data.main_book.trades_today} />
                      <TableCell />
                    </TableRow>
                  )}
                </TableFooter>
              </Table>
            )}
          </CardContent>
        </Card>
      )}

      {curves.some((c) => c.data.length > 0) && (
        <Card>
          <CardHeader>
            <CardTitle>Equity curves</CardTitle>
            <CardDescription>
              Each run's net since it opened, as a percentage of its capital, so runs of different
              sizes compare. Closed trades by day; a day that ended holding a position counts its
              closed trades only.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <PortfolioLineChart series={curves} format={(v) => `${v.toFixed(2)}%`} />
          </CardContent>
        </Card>
      )}

      {(data?.unavailable.length ?? 0) > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>Strategy accounts that could not be read</CardTitle>
          </CardHeader>
          <CardContent className="space-y-2 text-sm">
            {data!.unavailable.map((u) => (
              <p key={u.id}>
                <Link to={runPath(u.id)} className="font-medium hover:underline">
                  {u.name}
                </Link>
                : {u.message ?? 'its account could not be read just now. Refresh in a minute.'}
              </p>
            ))}
          </CardContent>
        </Card>
      )}

      {data && data.closed_accounts.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>Closed accounts</CardTitle>
          </CardHeader>
          <CardContent className="overflow-x-auto">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Account</TableHead>
                  <TableHead>Open</TableHead>
                  <TableHead className="text-right">Started with</TableHead>
                  <TableHead className="text-right">Ended on, net</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {data.closed_accounts.map((a) => (
                  <TableRow key={`${a.label}-${a.opened}`}>
                    <TableCell>
                      {a.label} <Badge variant="outline">Closed</Badge>
                    </TableCell>
                    <TableCell className="text-sm">
                      {shortDate(a.opened)} to {shortDate(a.closed)}
                    </TableCell>
                    <Num value={money(a.starting_capital)} />
                    <Num value={a.net == null ? '-' : money(a.net)} className={tone(a.net)} />
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </CardContent>
        </Card>
      )}
    </div>
  )
}

function Num({ value, className }: { value: ReactNode; className?: string }) {
  return <TableCell className={cn('text-right tabular-nums', className)}>{value}</TableCell>
}
