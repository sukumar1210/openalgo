// pages/runs/PnlDashboard.tsx
// One page for checking P&L: every Run, one strategy within a Run, the main
// Sandbox account and the strategies trading outside Runs, over any window,
// each on its own or added up. The report itself is PnlReport.

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router'
import {
  errorMessage,
  getPagePreferences,
  listRuns,
  type PnlQuery,
  runKeys,
  setPagePreferences,
} from '@/api/runs'
import { getDashboard, strategyDashboardKeys } from '@/api/strategy-dashboard'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Switch } from '@/components/ui/switch'
import { PnlReport, type View } from './PnlReport'
import { RunsNav } from './shared'

export type Preset = 'today' | 'week' | 'month' | 'year' | 'all' | 'custom'

const PRESETS: [Preset, string][] = [
  ['today', 'Today'],
  ['week', 'This week'],
  ['month', 'This month'],
  ['year', 'This year'],
  ['all', 'All'],
  ['custom', 'Custom'],
]

const isoOf = (d: Date) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`

/** The first and last day a preset covers, ending today; none for All. */
export function windowOf(preset: Preset, today: Date = new Date()): { from?: string; to?: string } {
  const end = isoOf(today)
  if (preset === 'today') return { from: end, to: end }
  if (preset === 'week') {
    const monday = new Date(today)
    monday.setDate(today.getDate() - ((today.getDay() + 6) % 7))
    return { from: isoOf(monday), to: end }
  }
  if (preset === 'month') return { from: `${end.slice(0, 7)}-01`, to: end }
  if (preset === 'year') return { from: `${end.slice(0, 4)}-01-01`, to: end }
  return {}
}

/** One line the page can show, as its filter lists it. */
export interface Line {
  key: string
  label: string
  group: string
}

/** What the filter's button says: it always states the selection. */
export function filterLabel(selected: number, total: number): string {
  if (!total || selected === 0) return 'None selected'
  return selected === total ? `All ${total} selected` : `${selected} of ${total} selected`
}

export default function PnlDashboard() {
  const queryClient = useQueryClient()
  const runs = useQuery({ queryKey: runKeys.list(), queryFn: listRuns })
  const outside = useQuery({
    queryKey: strategyDashboardKeys.data('', '', []),
    queryFn: () => getDashboard('', '', []),
  })
  const preferences = useQuery({ queryKey: runKeys.preferences(), queryFn: getPagePreferences })
  const save = useMutation({
    mutationFn: setPagePreferences,
    onSuccess: (data) => queryClient.setQueryData(runKeys.preferences(), data),
  })
  const [seat, setSeat] = useState('')
  const [preset, setPreset] = useState<Preset>('month')
  const [custom, setCustom] = useState({ from: '', to: '' })
  const [view, setView] = useState<View>('individual')

  // The filter states a selection only once it knows every line it can list.
  const loading = runs.isLoading || outside.isLoading || preferences.isLoading
  const traded = (runs.data ?? []).filter((r) => r.status !== 'draft')
  const lines: Line[] = [
    ...traded.map((r) => ({ key: `run:${r.id}`, label: r.name, group: 'Runs' })),
    { key: 'main', label: 'Main Sandbox account', group: 'Main Sandbox account' },
    ...(outside.data?.strategies ?? []).map((s) => ({
      key: s.key,
      label: s.name,
      group: 'Strategies outside Runs',
    })),
  ]
  // Kept as what is hidden, so a line that appears later is shown.
  const hidden = new Set(preferences.data?.pnl_hidden ?? [])
  const shown = (key: string) => !hidden.has(key)
  const selected = lines.filter((line) => shown(line.key))
  const hiddenCount = lines.length - selected.length
  const chosen = traded.filter((r) => shown(`run:${r.id}`)).map((r) => r.id)
  const single = chosen.length === 1 ? traded.find((r) => r.id === chosen[0]) : undefined
  const span = preset === 'custom' ? custom : windowOf(preset)

  // The query key is this object as JSON, so a new object each render asks nothing new.
  const query: PnlQuery = {
    runs: single && seat ? [] : chosen,
    members: single && seat ? [[single.id, seat]] : [],
    main: shown('main'),
    strategies: (outside.data?.strategies ?? []).map((s) => s.key).filter(shown),
    from: span.from || undefined,
    to: span.to || undefined,
  }

  // A choice is saved over the copy the server last confirmed, so nothing can be
  // chosen while a save is under way (the filter is locked meanwhile), and
  // nothing at all while the saved choices could not be read: saving then
  // would replace them with what this page wrongly believes they are.
  const locked = loading || save.isPending || preferences.isError
  const keep = (keys: string[], runsChanged: boolean) => {
    if (locked) return
    if (runsChanged) setSeat('') // a strategy within a Run belongs to the one Run chosen
    save.mutate({ pnl_hidden: keys })
  }
  const toggle = (key: string) =>
    keep(
      hidden.has(key) ? [...hidden].filter((k) => k !== key) : [...hidden, key],
      key.startsWith('run:')
    )
  const saveError = save.isError
    ? errorMessage(save.error, 'Your choice could not be saved just now. Try again.')
    : null

  if (preferences.data?.pnl_page_hidden) {
    return (
      <div className="container mx-auto space-y-6 px-4 py-6">
        <RunsNav />
        <Card>
          <CardHeader>
            <CardTitle>The P&L page is hidden</CardTitle>
            <CardDescription>
              It was taken off the Runs tabs. Hiding it changed and deleted nothing; turn it back on
              to see it again.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <div className="flex items-center gap-2">
              <Switch
                id="pnl-page-shown"
                checked={false}
                disabled={save.isPending}
                onCheckedChange={(on) => on && save.mutate({ pnl_page_hidden: false })}
              />
              <Label htmlFor="pnl-page-shown">Show the P&L page</Label>
            </div>
            {saveError && (
              <p role="alert" className="mt-2 text-sm text-destructive">
                {saveError}
              </p>
            )}
          </CardContent>
        </Card>
      </div>
    )
  }

  return (
    <div className="container mx-auto space-y-6 px-4 py-6">
      <RunsNav />
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">P&L</h1>
          <p className="text-muted-foreground">
            Every Run, the main Sandbox account and the strategies outside Runs. Net is after
            charges. The main account is never charged, so its charges are modelled and its figures
            are recomputed from its trades. A strategy outside Runs is measured on the main
            account's balance, not on a capital of its own (the Strategy Dashboard uses its declared
            capital).
          </p>
        </div>
        <div className="flex gap-2">
          <Button asChild variant="outline">
            <Link to="/strategy-dashboard">Each strategy's ledger</Link>
          </Button>
          <Button
            variant="ghost"
            disabled={save.isPending}
            onClick={() => save.mutate({ pnl_page_hidden: true })}
          >
            Hide this page
          </Button>
        </div>
      </div>

      <Card>
        <CardContent className="space-y-4 pt-6">
          <div className="flex flex-wrap items-center gap-3">
            <span className="text-sm font-medium">Show</span>
            <LineFilter
              lines={lines}
              shown={shown}
              loading={loading}
              disabled={locked}
              onToggle={toggle}
              onSelectAll={() => keep([], true)}
              onUnselectAll={() =>
                keep(
                  lines.map((line) => line.key),
                  true
                )
              }
            />
            {hiddenCount > 0 && (
              <span className="text-sm text-muted-foreground">
                {hiddenCount} hidden.{' '}
                <Button
                  variant="link"
                  className="h-auto p-0"
                  disabled={locked}
                  onClick={() => keep([], true)}
                >
                  Show all
                </Button>
              </span>
            )}
            {saveError && (
              <span role="alert" className="text-sm text-destructive">
                {saveError}
              </span>
            )}
            {preferences.isError && (
              <span className="text-sm text-muted-foreground">
                Your saved choices could not be read, so everything is shown, and the filter is off
                until they can be. Refresh the page to try again.
              </span>
            )}
            {(runs.isError || outside.isError) && (
              <span className="text-sm text-muted-foreground">
                {runs.isError && outside.isError
                  ? 'Your Runs and the strategies outside Runs'
                  : runs.isError
                    ? 'Your Runs'
                    : 'The strategies outside Runs'}{' '}
                could not be read just now, so the filter does not list them. Refresh the page to
                try again.
              </span>
            )}
          </div>
          <div className="flex flex-wrap items-end gap-4">
            <div className="flex flex-wrap gap-1" role="radiogroup" aria-label="Window">
              {PRESETS.map(([key, label]) => (
                <Button
                  key={key}
                  role="radio"
                  aria-checked={preset === key}
                  variant={preset === key ? 'default' : 'outline'}
                  size="sm"
                  onClick={() => setPreset(key)}
                >
                  {label}
                </Button>
              ))}
            </div>
            {preset === 'custom' && (
              <div className="flex gap-2">
                <div className="space-y-1">
                  <Label htmlFor="pnl-from">From</Label>
                  <Input
                    id="pnl-from"
                    type="date"
                    value={custom.from}
                    onChange={(e) => setCustom((c) => ({ ...c, from: e.target.value }))}
                  />
                </div>
                <div className="space-y-1">
                  <Label htmlFor="pnl-to">To</Label>
                  <Input
                    id="pnl-to"
                    type="date"
                    value={custom.to}
                    onChange={(e) => setCustom((c) => ({ ...c, to: e.target.value }))}
                  />
                </div>
              </div>
            )}
            <div className="flex gap-1" role="radiogroup" aria-label="Lines">
              {(['individual', 'combined'] as const).map((v) => (
                <Button
                  key={v}
                  role="radio"
                  aria-checked={view === v}
                  variant={view === v ? 'default' : 'outline'}
                  size="sm"
                  onClick={() => setView(v)}
                >
                  {v === 'individual' ? 'Each on its own' : 'Combined'}
                </Button>
              ))}
            </div>
            {single && (
              <label className="flex items-center gap-2 text-sm">
                Strategy within the Run
                <select
                  value={seat}
                  onChange={(e) => setSeat(e.target.value)}
                  className="rounded-md border border-input bg-background px-2 py-1.5 text-sm"
                >
                  <option value="">The whole Run</option>
                  {single.version.members.map((m) => (
                    <option key={m.seat} value={m.seat}>
                      {m.label}
                    </option>
                  ))}
                </select>
              </label>
            )}
          </div>
        </CardContent>
      </Card>

      {loading ? (
        <p className="py-10 text-center text-sm text-muted-foreground">Loading...</p>
      ) : selected.length === 0 ? (
        <p className="py-10 text-center text-sm text-muted-foreground">
          Nothing selected. Pick what to show in the filter above, or press Show all.
        </p>
      ) : (
        <PnlReport query={query} view={view} />
      )}
    </div>
  )
}

function LineFilter({
  lines,
  shown,
  loading,
  disabled,
  onToggle,
  onSelectAll,
  onUnselectAll,
}: {
  lines: Line[]
  shown: (key: string) => boolean
  loading: boolean
  disabled: boolean
  onToggle: (key: string) => void
  onSelectAll: () => void
  onUnselectAll: () => void
}) {
  const groups = [...new Set(lines.map((line) => line.group))]
  const count = lines.filter((line) => shown(line.key)).length
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="outline" size="sm" disabled={disabled}>
          {loading ? 'Loading...' : filterLabel(count, lines.length)}
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="w-72">
        <DropdownMenuItem disabled={disabled} onSelect={onSelectAll}>
          Select all
        </DropdownMenuItem>
        <DropdownMenuItem disabled={disabled} onSelect={onUnselectAll}>
          Unselect all
        </DropdownMenuItem>
        {groups.map((group) => (
          <DropdownMenuGroup key={group}>
            <DropdownMenuSeparator />
            <DropdownMenuLabel>{group}</DropdownMenuLabel>
            {lines
              .filter((line) => line.group === group)
              .map((line) => (
                <DropdownMenuCheckboxItem
                  key={line.key}
                  disabled={disabled}
                  checked={shown(line.key)}
                  onSelect={(e) => e.preventDefault()}
                  onCheckedChange={() => onToggle(line.key)}
                >
                  {line.label}
                </DropdownMenuCheckboxItem>
              ))}
          </DropdownMenuGroup>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
