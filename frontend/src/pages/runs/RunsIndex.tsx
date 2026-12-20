// pages/runs/RunsIndex.tsx
// Every Run at a glance, the top of /runs: how each trades, what it started
// with and is worth now, its day and its total, what it holds, its Health,
// and the sources trading for copied Runs. A Run trades in Sandbox accounts of
// its own; nothing here reaches the broker.

import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router'
import {
  actOnRun,
  deleteRun,
  errorMessage,
  getPagePreferences,
  getSources,
  listRuns,
  MODE_LABEL,
  type Run,
  type RunAction,
  runKeys,
} from '@/api/runs'
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from '@/components/ui/alert-dialog'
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
import { cn } from '@/lib/utils'
import { didNotStop, firstDay, Health, Kpi, runToday, StatusBadge, tone, useMoney } from './shared'

/** The worst its strategies report, in their own words: a colour alone does not say what is wrong. */
function RunHealth({ run }: { run: Run }) {
  const { members } = run.version
  return members
    .filter((m) => m.runtime_status && m.runtime_status.state === run.health)
    .map((m) => (
      <div key={m.seat}>
        {members.length > 1 && `${m.label}: `}
        <Health status={m.runtime_status} />
      </div>
    ))
}

type BulkAction = Exclude<RunAction, 'kill'> | 'delete'

/** What each bulk action does, said in its confirm dialog, and the word for one done. */
const BULK: { action: BulkAction; label: string; text: string; done: string }[] = [
  {
    action: 'start',
    label: 'Start',
    text: 'Each starts trading now if the market is open, otherwise from the next open. A Run that has stopped cannot be started again.',
    done: 'Started',
  },
  {
    action: 'pause',
    label: 'Pause',
    text: 'Each stops trading now. What its accounts hold, and any orders still open, stay until the 15:15 square-off.',
    done: 'Paused',
  },
  {
    action: 'stop',
    label: 'Stop',
    text: 'Each ends for good and cannot be started again. Its strategies are stopped; its accounts keep their history.',
    done: 'Stopped for good',
  },
  {
    action: 'delete',
    label: 'Delete',
    text: 'A Run that never placed an order is deleted: its strategies are stopped, its Sandbox accounts are closed so no total counts them, and its name is free again. A Run that placed any order keeps its record and is refused.',
    done: 'Deleted',
  },
]

type BulkResult = { id: number; name: string; ok: boolean; text: string }

/** Every Run, direct and copied, one row each, with the overview copied Runs had of their own. */
export function RunsList() {
  const money = useMoney()
  const navigate = useNavigate()
  const client = useQueryClient()
  const [chosen, setChosen] = useState<number[]>([])
  const [working, setWorking] = useState(false)
  const [results, setResults] = useState<BulkResult[]>([])
  const runs = useQuery({ queryKey: runKeys.list(), queryFn: listRuns, refetchInterval: 30_000 })
  const sources = useQuery({ queryKey: runKeys.sources(), queryFn: getSources })
  const preferences = useQuery({ queryKey: runKeys.preferences(), queryFn: getPagePreferences })
  const pnlHidden = preferences.data?.pnl_page_hidden === true

  const rows = runs.data ?? []
  const active = rows.filter((r) => r.status === 'active')
  const netToday = active.reduce((t, r) => t + (r.money?.today.net ?? 0), 0)
  const capitalNow = active.reduce((t, r) => t + (r.money?.equity ?? 0), 0)
  const running = (sources.data ?? []).filter((s) => s.status === 'active')

  const toggle = (id: number) =>
    setChosen((ids) => (ids.includes(id) ? ids.filter((i) => i !== id) : [...ids, id]))
  const picked = rows.filter((r) => chosen.includes(r.id))

  // One Run at a time, each on its own: a refusal on one does not stop the others.
  const runBulk = async (action: BulkAction, done: string) => {
    setWorking(true)
    setResults([])
    const out: BulkResult[] = []
    for (const run of picked) {
      try {
        if (action === 'delete') {
          await deleteRun(run.id)
          out.push({ id: run.id, name: run.name, ok: true, text: done })
          continue
        }
        const left = (await actOnRun(run.id, action)).did_not_stop ?? []
        out.push(
          left.length && action !== 'start'
            ? {
                id: run.id,
                name: run.name,
                ok: false,
                text: left.map((l) => didNotStop(l, action)).join(' '),
              }
            : { id: run.id, name: run.name, ok: true, text: done }
        )
      } catch (e) {
        out.push({
          id: run.id,
          name: run.name,
          ok: false,
          text: errorMessage(e, 'It could not be changed just now. Try again.'),
        })
      }
    }
    const gone = out.filter((r) => r.ok && action === 'delete').map((r) => r.id)
    setChosen((ids) => ids.filter((id) => !gone.includes(id)))
    setResults(out)
    setWorking(false)
    await client.invalidateQueries({ queryKey: runKeys.all })
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="flex flex-wrap gap-2">
          {BULK.map((b) => (
            <AlertDialog key={b.action}>
              <AlertDialogTrigger asChild>
                <Button
                  variant={b.action === 'delete' ? 'destructive' : 'outline'}
                  disabled={working || picked.length === 0}
                >
                  {b.label}
                </Button>
              </AlertDialogTrigger>
              <AlertDialogContent role="alertdialog">
                <AlertDialogHeader>
                  <AlertDialogTitle>
                    {b.label} {picked.length === 1 ? 'this Run' : `these ${picked.length} Runs`}?
                  </AlertDialogTitle>
                  <AlertDialogDescription>{b.text}</AlertDialogDescription>
                </AlertDialogHeader>
                <ul className="list-disc pl-5 text-sm">
                  {picked.map((r) => (
                    <li key={r.id}>{r.name}</li>
                  ))}
                </ul>
                <AlertDialogFooter>
                  <AlertDialogCancel>Cancel</AlertDialogCancel>
                  <AlertDialogAction onClick={() => runBulk(b.action, b.done)}>
                    {b.label}
                  </AlertDialogAction>
                </AlertDialogFooter>
              </AlertDialogContent>
            </AlertDialog>
          ))}
        </div>
        <div className="flex gap-2">
          <Button
            variant="outline"
            disabled={chosen.length < 2}
            onClick={() => navigate(`/runs/compare?runs=${chosen.join(',')}`)}
          >
            Compare selected
          </Button>
          <Button asChild>
            <Link to="/runs/new">New Run</Link>
          </Button>
        </div>
      </div>

      {working && (
        <p className="text-sm text-muted-foreground">Working through the selected Runs...</p>
      )}
      {results.length > 0 && (
        <ul className="space-y-1 text-sm" aria-label="What happened to each Run">
          {results.map((r) => (
            <li key={r.id} className={r.ok ? '' : 'text-destructive'}>
              <span className="font-medium">{r.name}</span>: {r.text}
            </li>
          ))}
        </ul>
      )}

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Kpi label="Active Runs" value={active.length} />
        <Kpi
          label="Net today, all Runs, after charges"
          value={money(netToday)}
          className={tone(netToday)}
        />
        <Kpi label="Capital in Runs now" value={money(capitalNow)} />
        <Kpi
          label="Strategies running for Runs"
          value={running.length}
          hint="One process per configuration, however many Runs copy it."
        />
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Runs</CardTitle>
          <CardDescription>
            Tick Runs to start, pause, stop or delete them together, or two or more to compare them
            on one chart.
          </CardDescription>
        </CardHeader>
        <CardContent className="overflow-x-auto">
          {runs.error ? (
            <p className="text-sm text-destructive">
              Your Runs could not be read just now. Refresh the page to try again.
            </p>
          ) : !runs.isLoading && rows.length === 0 ? (
            <div className="py-10 text-center">
              <p className="text-muted-foreground">
                No Runs yet. A Run trades some of your Python strategies together with money of its
                own, in the Sandbox.
              </p>
              <Button asChild className="mt-4">
                <Link to="/runs/new">New Run</Link>
              </Button>
            </div>
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead className="w-8">
                    <span className="sr-only">Select</span>
                  </TableHead>
                  <TableHead>Run</TableHead>
                  <TableHead>Trading</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead className="text-right">Initial capital</TableHead>
                  <TableHead className="text-right">Current capital</TableHead>
                  <TableHead className="text-right">Net today</TableHead>
                  <TableHead className="text-right">Net in all</TableHead>
                  <TableHead className="text-right">Open positions</TableHead>
                  <TableHead>Health</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {rows.map((run) => {
                  const day = runToday(run)
                  const start = firstDay(run)
                  const m = run.money
                  const gross = (part?: { gross: number; charges: number }) =>
                    part ? `Gross ${money(part.gross)}, charges ${money(part.charges)}` : undefined
                  return (
                    <TableRow key={run.id}>
                      <TableCell>
                        <input
                          type="checkbox"
                          aria-label={`Select ${run.name}`}
                          checked={chosen.includes(run.id)}
                          onChange={() => toggle(run.id)}
                          className="h-4 w-4"
                        />
                      </TableCell>
                      <TableCell>
                        <Link to={`/runs/${run.id}`} className="font-medium hover:underline">
                          {run.name}
                        </Link>
                        <div className="text-xs text-muted-foreground">
                          {run.version.members.map((x) => x.label).join(', ')}
                          {start
                            ? ` · since ${start}`
                            : run.status === 'draft'
                              ? ' · not started yet'
                              : ''}
                        </div>
                      </TableCell>
                      <TableCell>
                        <StatusBadge status={run.status} />
                        {day.stopped.length > 0 && (
                          <div className="mt-1 text-xs text-red-600 dark:text-red-500">
                            Loss limit reached today
                          </div>
                        )}
                      </TableCell>
                      <TableCell className="text-right tabular-nums">
                        {m && run.status !== 'draft' ? money(m.initial_capital) : '-'}
                      </TableCell>
                      <TableCell className="text-right tabular-nums">
                        {m && run.status !== 'draft' ? money(m.equity) : '-'}
                      </TableCell>
                      <TableCell
                        className={cn('text-right tabular-nums', tone(m?.today.net))}
                        title={gross(m?.today)}
                      >
                        {m && run.status !== 'draft' ? money(m.today.net) : '-'}
                      </TableCell>
                      <TableCell
                        className={cn('text-right tabular-nums', tone(m?.total.net))}
                        title={gross(m?.total)}
                      >
                        {m && run.status !== 'draft' ? money(m.total.net) : '-'}
                      </TableCell>
                      <TableCell className="text-right tabular-nums">
                        {run.open_positions ?? '-'}
                      </TableCell>
                      <TableCell className="min-w-56 space-y-1 whitespace-normal text-xs">
                        <RunHealth run={run} />
                      </TableCell>
                      <TableCell className="whitespace-nowrap">
                        {run.version.execution === 'direct' ? 'Direct' : 'Copied'} ·{' '}
                        {MODE_LABEL[run.version.mode]}
                      </TableCell>
                    </TableRow>
                  )
                })}
              </TableBody>
            </Table>
          )}
          {runs.isLoading && <p className="py-6 text-sm text-muted-foreground">Loading...</p>}
        </CardContent>
      </Card>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Strategies running for Runs</CardTitle>
            <CardDescription>
              One process per configuration. Runs that hold the same strategy with the same settings
              copy the same one, each scaled to its own capital.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-2">
            {(sources.data ?? []).length === 0 ? (
              <p className="text-sm text-muted-foreground">
                None yet. Starting a Run starts what it copies.
              </p>
            ) : (
              (sources.data ?? []).map((s) => (
                <div
                  key={s.fingerprint}
                  className="flex flex-wrap items-center justify-between gap-2 border-b py-2 text-sm last:border-0"
                >
                  <span className="font-medium">{s.name}</span>
                  <span className="text-muted-foreground">
                    {s.status !== 'active'
                      ? 'Retired'
                      : s.running
                        ? 'Running'
                        : s.schedule
                          ? `Starts at ${s.schedule.start}`
                          : 'Waiting'}
                    {s.runs.length > 0 &&
                      ` · copied by ${s.runs.length} Run${s.runs.length > 1 ? 's' : ''}`}
                  </span>
                </div>
              ))
            )}
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Outside Runs</CardTitle>
            <CardDescription>
              Strategies started from Strategies keep trading the main Sandbox account, as before.
              {!pnlHidden && ' Their P&L sits beside the Runs on the P&L page.'}
            </CardDescription>
          </CardHeader>
          {!pnlHidden && (
            <CardContent>
              <Button asChild variant="outline">
                <Link to="/runs/pnl">Open P&L</Link>
              </Button>
            </CardContent>
          )}
        </Card>
      </div>
    </div>
  )
}
