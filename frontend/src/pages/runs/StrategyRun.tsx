// pages/runs/StrategyRun.tsx
// One strategy's run: its Sandbox account and everything in it. Money (gross,
// charges, net, today and in all), the last session, the equity curve, its
// settings, and tabs for its positions, today's orders and trades, its trade
// history, its days and the money moved in or out. Opening, funding and
// closing the account are here too. Without an account it says what opening
// one needs, checked now. No account key ever reaches this page.

import { useQuery, useQueryClient } from '@tanstack/react-query'
import { type ReactNode, useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router'
import {
  getStrategyRun,
  getStrategyRunDays,
  getStrategyRunTrades,
  runKeys,
  type StrategyRunPage,
} from '@/api/runs'
import { PortfolioLineChart } from '@/components/portfolio/PortfolioLineChart'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { cn } from '@/lib/utils'
import { StrategyAccountCard } from '@/pages/python-strategy/StrategyAccountCard'
import type { PythonStrategy } from '@/types/python-strategy'
import {
  EVENT_LABEL,
  Kpi,
  LastSessionText,
  MoneyParts,
  RunsNav,
  StrategyStatusBadge,
  shortDate,
  tone,
  useMoney,
} from './shared'

type Open = Extract<StrategyRunPage, { account_state: 'open' }>

const TABS = ['positions', 'orders', 'trades', 'history', 'days', 'money'] as const
type Tab = (typeof TABS)[number]

const DAYS_UNREAD = 'Its days could not be read just now. Refresh in a minute.'
const SOURCE_LABEL = { own: 'its own', inherited: 'inherited from .env', unset: 'not set' }

export default function StrategyRun() {
  const { strategyId = '' } = useParams()
  const queryClient = useQueryClient()
  const page = useQuery({
    queryKey: runKeys.strategy(strategyId),
    queryFn: () => getStrategyRun(strategyId),
    refetchInterval: 15_000,
  })
  const run = page.data
  const refresh = () => queryClient.invalidateQueries({ queryKey: runKeys.all })

  return (
    <div className="container mx-auto space-y-6 px-4 py-6">
      <RunsNav />
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <Link to="/runs" className="text-sm hover:underline">
            Runs
          </Link>
          <h1 className="flex items-center gap-2 text-2xl font-bold tracking-tight">
            {run?.account_state === 'open' ? run.account.label : (run?.name ?? strategyId)}
            {run && <StrategyStatusBadge status={run.status} message={run.status_message} />}
          </h1>
          {run && (
            <p className="text-sm text-muted-foreground">
              Strategy {run.name}, its orders tagged "{run.order_tag}". Ledger run name:{' '}
              <span className="font-medium text-foreground">
                {run.ledger_run_name ?? 'not set (ALGO_PAPER_RUN)'}
              </span>
            </p>
          )}
          {run && ['error', 'paused'].includes(run.status) && run.status_message && (
            <p className="text-sm text-destructive">{run.status_message}</p>
          )}
        </div>
        <Button asChild variant="outline">
          <Link to={`/python/${encodeURIComponent(strategyId)}/schedule`}>
            Open in Python Strategies
          </Link>
        </Button>
      </div>

      {page.error && (
        <p className="text-sm text-destructive">
          This run could not be read just now. Check the strategy still exists under Python
          Strategies, then refresh.
        </p>
      )}
      {page.isLoading && <p className="text-sm text-muted-foreground">Loading the run...</p>}

      {run?.account_state === 'unavailable' && (
        <Card>
          <CardHeader>
            <CardTitle>Its account cannot be read</CardTitle>
            <CardDescription>{run.message}</CardDescription>
          </CardHeader>
        </Card>
      )}

      {run?.account_state === 'none' && (
        <>
          <Card>
            <CardHeader>
              <CardTitle>No account of its own yet</CardTitle>
              <CardDescription>
                It trades the main Sandbox book. Before an account can be opened:
              </CardDescription>
            </CardHeader>
            <CardContent>
              <ul className="space-y-1 text-sm">
                <Check ok={run.before_opening.stopped}>
                  {run.before_opening.stopped
                    ? 'It is stopped.'
                    : 'Stop the strategy first: it is running.'}
                </Check>
                <Check
                  ok={run.before_opening.main_book_readable && run.before_opening.held.length === 0}
                >
                  {!run.before_opening.main_book_readable
                    ? 'The main book could not be read just now. Refresh in a minute.'
                    : run.before_opening.held.length
                      ? `It still holds ${run.before_opening.held.join(', ')} in the main book. Close those first.`
                      : 'It holds nothing in the main book.'}
                </Check>
                <Check
                  ok={
                    run.before_opening.main_book_readable && run.before_opening.resting.length === 0
                  }
                >
                  {!run.before_opening.main_book_readable
                    ? 'Its resting orders could not be checked: the main book could not be read.'
                    : run.before_opening.resting.length
                      ? `It has resting orders for ${run.before_opening.resting.join(', ')} in the main book. Cancel those first.`
                      : 'It has no resting orders in the main book.'}
                </Check>
              </ul>
            </CardContent>
          </Card>
          <StrategyAccountCard
            strategy={{
              id: run.id,
              name: run.name,
              status: run.status as PythonStrategy['status'],
              account: null,
            }}
            onChanged={refresh}
          />
          <SettingsCard run={run} />
        </>
      )}

      {run?.account_state === 'open' && <OpenRun run={run} onChanged={refresh} />}
    </div>
  )
}

function Check({ ok, children }: { ok: boolean; children: ReactNode }) {
  return (
    <li className="flex gap-2">
      <span className={cn('font-medium', ok ? 'text-green-600' : 'text-amber-600')}>
        {ok ? 'Done' : 'To do'}
      </span>
      <span>{children}</span>
    </li>
  )
}

function OpenRun({ run, onChanged }: { run: Open; onChanged: () => void }) {
  const money = useMoney()
  const [params, setParams] = useSearchParams()
  const tab: Tab = TABS.includes(params.get('tab') as Tab)
    ? (params.get('tab') as Tab)
    : 'positions'
  const days = useQuery({
    queryKey: runKeys.strategyDays(run.id),
    queryFn: () => getStrategyRunDays(run.id),
  })
  const held = run.positions.filter((p) => p.quantity !== 0)
  const notFlat = (days.data ?? []).filter((d) => !d.flat_at_close)
  const schedule = run.schedule.on
    ? `${run.schedule.days.join(', ')} ${run.schedule.start ?? ''}-${run.schedule.stop ?? ''}`
    : 'not scheduled'

  return (
    <>
      <p className="text-sm text-muted-foreground">
        Account {run.account.label}, opened {shortDate(run.account.opened)} with{' '}
        {money(run.account.starting_capital)}, fills{' '}
        {run.account.charges ? 'charged' : 'not charged'}. Schedule: {schedule}.
      </p>

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Kpi
          label="Equity"
          value={money(run.money.equity)}
          hint={`${money(run.money.capital)} put in`}
        />
        <Kpi
          label="Cash and margin used"
          value={money(run.money.cash)}
          hint={`${money(run.money.margin_used)} in margin`}
        />
        <Kpi
          label="Today, net"
          value={money(run.money.today.net)}
          className={tone(run.money.today.net)}
          hint={<MoneyParts value={run.money.today} />}
        />
        <Kpi
          label="Since opening, net"
          value={money(run.money.total.net)}
          className={tone(run.money.total.net)}
          hint={<MoneyParts value={run.money.total} />}
        />
      </div>

      <Card>
        <CardHeader className="pb-2">
          <CardTitle className="text-base">Last session</CardTitle>
        </CardHeader>
        <CardContent className="text-sm">
          <LastSessionText last={run.last_session} />
        </CardContent>
      </Card>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Equity curve</CardTitle>
            <CardDescription>
              Net and gross since opening, by day, from closed trades.
              {notFlat.length > 0 &&
                ` Ended holding a position (closed trades only): ${notFlat.map((d) => shortDate(d.date)).join(', ')}.`}
            </CardDescription>
          </CardHeader>
          <CardContent>
            {days.error ? (
              <p className="text-sm text-destructive">{DAYS_UNREAD}</p>
            ) : days.isLoading ? (
              <p className="text-sm text-muted-foreground">Loading...</p>
            ) : (days.data ?? []).length === 0 ? (
              <p className="text-sm text-muted-foreground">No trades yet.</p>
            ) : (
              <PortfolioLineChart
                height={240}
                series={[
                  {
                    name: 'Net',
                    color: '#3b82f6',
                    data: days.data!.map((d) => ({
                      date: d.date,
                      value: run.money.capital + d.cumulative_net,
                    })),
                  },
                  {
                    name: 'Gross',
                    color: '#a3a3a3',
                    data: days.data!.map((d) => ({
                      date: d.date,
                      value: run.money.capital + d.cumulative_gross,
                    })),
                  },
                ]}
                format={money}
              />
            )}
          </CardContent>
        </Card>
        <SettingsCard run={run} />
      </div>

      <Tabs value={tab} onValueChange={(value) => setParams({ tab: value }, { replace: true })}>
        <TabsList className="flex-wrap">
          <TabsTrigger value="positions">Positions ({held.length})</TabsTrigger>
          <TabsTrigger value="orders">Orders today ({run.orderbook.length})</TabsTrigger>
          <TabsTrigger value="trades">Trades today ({run.tradebook.length})</TabsTrigger>
          <TabsTrigger value="history">Trade history</TabsTrigger>
          <TabsTrigger value="days">Daily P&L</TabsTrigger>
          <TabsTrigger value="money">Money</TabsTrigger>
        </TabsList>

        <TabsContent value="positions">
          <BookTable
            empty="It holds nothing."
            head={[
              'Symbol',
              'Product',
              'Quantity',
              'Average',
              'LTP',
              'Unrealised P&L',
              'P&L today',
            ]}
            rows={held.map((p) => [
              `${p.symbol} ${p.exchange}`,
              p.product,
              p.quantity,
              money(p.average_price),
              money(p.ltp),
              <span key="u" className={tone(p.unrealized_pnl)}>
                {money(p.unrealized_pnl)}
              </span>,
              <span key="p" className={tone(p.pnl)}>
                {money(p.pnl)}
              </span>,
            ])}
          />
        </TabsContent>
        <TabsContent value="orders">
          <BookTable
            empty="No orders today."
            head={['Time', 'Symbol', 'Side', 'Quantity', 'Type', 'Price', 'Filled at', 'Status']}
            rows={run.orderbook.map((o) => [
              o.timestamp.slice(11),
              `${o.symbol} ${o.exchange}`,
              o.action,
              o.quantity,
              `${o.pricetype} ${o.product}`,
              o.price ? money(o.price) : '-',
              o.average_price ? money(o.average_price) : '-',
              o.order_status,
            ])}
          />
        </TabsContent>
        <TabsContent value="trades">
          <BookTable
            empty="No trades today."
            head={['Time', 'Symbol', 'Side', 'Quantity', 'Price', 'Product']}
            rows={run.tradebook.map((t) => [
              t.timestamp.slice(11),
              `${t.symbol} ${t.exchange}`,
              t.action,
              t.quantity,
              money(t.average_price),
              t.product,
            ])}
          />
        </TabsContent>
        <TabsContent value="history">
          <TradeHistory id={run.id} />
        </TabsContent>
        <TabsContent value="days">
          <BookTable
            empty={
              days.error ? DAYS_UNREAD : days.isLoading ? 'Loading...' : 'No trading days yet.'
            }
            head={['Day', 'Trades', 'Gross', 'Charges', 'Net', 'Net since opening', 'Close']}
            rows={[...(days.data ?? [])].reverse().map((d) => [
              shortDate(d.date),
              d.trades,
              <span key="g" className={tone(d.gross)}>
                {money(d.gross)}
              </span>,
              money(d.charges),
              <span key="n" className={cn('font-semibold', tone(d.net))}>
                {money(d.net)}
              </span>,
              <span key="c" className={tone(d.cumulative_net)}>
                {money(d.cumulative_net)}
              </span>,
              d.flat_at_close ? (
                'Flat'
              ) : (
                <Badge key="f" variant="outline">
                  Held a position: closed trades only
                </Badge>
              ),
            ])}
          />
        </TabsContent>
        <TabsContent value="money">
          <BookTable
            empty="No money has moved."
            head={['Day', 'What', 'Amount', 'Note']}
            rows={run.events.map((e) => [
              shortDate(e.date),
              EVENT_LABEL[e.kind] ?? e.kind,
              <span key="a" className={tone(e.amount)}>
                {money(e.amount)}
              </span>,
              e.reason ?? '',
            ])}
          />
        </TabsContent>
      </Tabs>

      <StrategyAccountCard
        strategy={{
          id: run.id,
          name: run.name,
          status: run.status as PythonStrategy['status'],
          account: {
            token: '',
            label: run.account.label,
            status: 'active',
            starting_capital: run.account.starting_capital,
            charges: run.account.charges,
            equity: run.money.equity,
          },
        }}
        onChanged={onChanged}
      />
    </>
  )
}

function SettingsCard({ run }: { run: StrategyRunPage }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Settings</CardTitle>
        <CardDescription>
          Handed to each session of the strategy. Change them on its schedule page while it is
          stopped.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <Table>
          <TableBody>
            {run.settings.map((s) => (
              <TableRow key={s.name}>
                <TableCell className="font-mono text-xs">{s.name}</TableCell>
                <TableCell className="tabular-nums">{s.value ?? '-'}</TableCell>
                <TableCell className="text-xs text-muted-foreground">
                  {SOURCE_LABEL[s.source]}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
        <Link
          to={`/python/${encodeURIComponent(run.id)}/schedule`}
          className="mt-3 inline-block text-sm font-medium text-primary hover:underline"
        >
          Edit settings
        </Link>
      </CardContent>
    </Card>
  )
}

function TradeHistory({ id }: { id: string }) {
  const money = useMoney()
  const [page, setPage] = useState(1)
  const history = useQuery({
    queryKey: runKeys.strategyTrades(id, page),
    queryFn: () => getStrategyRunTrades(id, page),
  })
  const data = history.data
  return (
    <div className="space-y-2">
      <BookTable
        empty={
          history.error
            ? 'Its trade history could not be read just now. Refresh in a minute.'
            : history.isLoading
              ? 'Loading...'
              : 'No trades yet.'
        }
        head={['When', 'Symbol', 'Side', 'Quantity', 'Price', 'Product']}
        rows={(data?.trades ?? []).map((t) => [
          t.timestamp,
          `${t.symbol} ${t.exchange}`,
          t.action,
          t.quantity,
          money(t.price),
          t.product,
        ])}
      />
      {data && data.pages > 1 && (
        <div className="flex items-center gap-2 text-sm">
          <Button
            variant="outline"
            size="sm"
            disabled={page <= 1}
            onClick={() => setPage(page - 1)}
          >
            Newer
          </Button>
          <span>
            Page {data.page} of {data.pages} ({data.total} trades)
          </span>
          <Button
            variant="outline"
            size="sm"
            disabled={page >= data.pages}
            onClick={() => setPage(page + 1)}
          >
            Older
          </Button>
        </div>
      )}
    </div>
  )
}

function BookTable({ head, rows, empty }: { head: string[]; rows: ReactNode[][]; empty: string }) {
  if (rows.length === 0) return <p className="py-4 text-sm text-muted-foreground">{empty}</p>
  return (
    <div className="overflow-x-auto">
      <Table>
        <TableHeader>
          <TableRow>
            {head.map((h) => (
              <TableHead key={h}>{h}</TableHead>
            ))}
          </TableRow>
        </TableHeader>
        <TableBody>
          {rows.map((cells, i) => (
            <TableRow key={i}>
              {cells.map((cell, j) => (
                <TableCell key={j} className="tabular-nums">
                  {cell}
                </TableCell>
              ))}
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  )
}
