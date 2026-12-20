import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router'
import { describe, expect, it, vi } from 'vitest'
import {
  actOnRun,
  deleteRun,
  getPagePreferences,
  getRunsOverview,
  type Run,
  type RunsOverview,
  type StrategyRunRow,
} from '@/api/runs'
import RunsHome from './RunsHome'
import { describeLastSession } from './shared'

/** Room for a busy machine: the first render of a page can take over a second. */
const WAIT = { timeout: 5000 }

vi.mock('@/components/portfolio/PortfolioLineChart', () => ({
  PortfolioLineChart: ({ series }: { series: { name: string }[] }) => (
    <ul aria-label="chart">
      {series.map((s) => (
        <li key={s.name}>{s.name}</li>
      ))}
    </ul>
  ),
}))

const money = (today: [number, number], total: [number, number]) => ({
  capital: 500000,
  equity: 500000 + total[0] - total[1],
  cash: 400000,
  margin_used: 100000,
  unrealized: 0,
  today: { gross: today[0], charges: today[1], net: today[0] - today[1] },
  total: { gross: total[0], charges: total[1], net: total[0] - total[1] },
})

function row(id: string, overrides: Partial<StrategyRunRow>): StrategyRunRow {
  return {
    id,
    name: id.toUpperCase(),
    order_tag: id,
    file_name: `${id}.py`,
    exchange: 'NSE',
    mode: 'sandbox',
    status: 'running',
    status_message: 'Running',
    is_running: true,
    schedule: { start: '09:00', stop: '16:00', days: ['mon'], on: true },
    account: {
      label: `${id}_1510`,
      starting_capital: 500000,
      charges: true,
      opened: '2026-12-01T10:00:00',
      status: 'active',
    },
    money: money([0, 0], [0, 0]),
    open_positions: 0,
    trades_today: 0,
    last_session: {
      date: '2026-12-04',
      ended: 'on_schedule',
      error: null,
      exit_code: null,
      traded: true,
      gross: 1900,
      charges: 80,
      net: 1820,
      today: 'ran',
    },
    curve: [{ date: '2026-12-04', net: 1820, gross: 1900 }],
    ...overrides,
  }
}

const OVERVIEW: RunsOverview = {
  runs: [
    row('alpha', { money: money([2384, 84], [4410, 310]), open_positions: 2, trades_today: 6 }),
    row('res1', {
      status: 'error',
      status_message: 'Waiting for master contracts',
      money: money([0, 0], [-790, 0]),
      account: {
        label: 'res1_1510',
        starting_capital: 500000,
        charges: false,
        opened: null,
        status: 'active',
      },
      last_session: {
        date: '2026-12-04',
        ended: 'error',
        error: 'Waiting for master contracts',
        exit_code: null,
        traded: false,
        gross: 0,
        charges: 0,
        net: 0,
        today: 'no_session',
      },
    }),
  ],
  totals: {
    capital: 1000000,
    equity: 1003310,
    open_positions: 2,
    trades_today: 6,
    today: { gross: 2384, charges: 84, net: 2300 },
    total: { gross: 3620, charges: 310, net: 3310 },
  },
  main_book: { capital: 500000, equity: 458298, today: 0, total: -41702, trades_today: 0 },
  unavailable: [],
  closed_accounts: [],
}

/** Two Runs: a direct one with a launcher reporting a warning, and a copied draft. */
const runMoney = (initial: number, equity: number, today: number, total: number) => ({
  initial_capital: initial,
  equity,
  cash: equity,
  margin_used: 0,
  unrealized: 0,
  today: { gross: today + 20, charges: 20, net: today },
  total: { gross: total + 50, charges: 50, net: total },
})
const RUNS = [
  {
    id: 1,
    name: 'res1',
    status: 'active',
    version: {
      execution: 'direct',
      mode: 'isolated',
      capital: 500000,
      members: [
        {
          label: 'RES-1',
          seat: 's1',
          runtime_status: {
            state: 'warning',
            reason: 'reported',
            message: 'Warning since 09:16: the entry was late.',
            as_of: '2026-12-09T09:20:00+05:30',
            source: 'own',
          },
        },
      ],
    },
    days: [{ trade_date: '2026-12-08' }],
    today: { date: '2026-12-09', opened: true, seats: [], members: [] },
    money: runMoney(500000, 512345, 2345, 12345),
    open_positions: 2,
    health: 'warning',
  },
  {
    id: 2,
    name: 'pair',
    status: 'draft',
    version: { execution: 'copy', mode: 'shared', capital: 1000000, members: [{ label: 'A' }] },
    days: [],
    today: { date: '2026-12-09', opened: false, seats: [], members: [] },
    money: runMoney(0, 0, 0, 0),
    open_positions: 0,
    health: null,
  },
] as unknown as Run[]

vi.mock('@/api/runs', async (original) => ({
  ...(await original<typeof import('@/api/runs')>()),
  getRunsOverview: vi.fn(async () => OVERVIEW),
  listRuns: vi.fn(async () => RUNS),
  getSources: vi.fn(async () => []),
  getPagePreferences: vi.fn(async () => ({ pnl_hidden: [], pnl_page_hidden: false })),
  actOnRun: vi.fn(),
  deleteRun: vi.fn(),
}))

function Where() {
  const location = useLocation()
  return <p>at {location.pathname + location.search}</p>
}

function renderPage() {
  return render(
    <QueryClientProvider
      client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
    >
      <MemoryRouter initialEntries={['/runs']}>
        <Routes>
          <Route path="/runs" element={<RunsHome />} />
          <Route path="/runs/strategy/:id" element={<Where />} />
          <Route path="/runs/compare" element={<Where />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  )
}

const bodyRows = () =>
  within(
    within(screen.getByRole('table', { name: 'Strategy accounts' })).getAllByRole('rowgroup')[1]
  ).getAllByRole('row')

// Whole pages render: give them room beside other files on a loaded machine.
describe('RunsHome', { timeout: 15_000 }, () => {
  it('lists each run with gross, charges and net, totals and the main book', async () => {
    renderPage()
    const alpha = (await screen.findByRole('link', { name: 'alpha_1510' }, WAIT)).closest('tr')!
    for (const figure of ['2,384', '84', '2,300', '4,410', '310', '4,100']) {
      expect(within(alpha).getAllByText(new RegExp(figure)).length).toBeGreaterThan(0)
    }
    expect(screen.getByText('Totals')).toBeInTheDocument()
    expect(screen.getByText('Main Sandbox book, for comparison')).toBeInTheDocument()
    expect(screen.getByText(/fills not charged/)).toBeInTheDocument()
    expect(screen.getByLabelText('chart')).toHaveTextContent('alpha_1510')
  })

  it('tells no session today apart from a session that ran without a trade, with its error', async () => {
    renderPage()
    const res1 = (await screen.findByRole('link', { name: 'res1_1510' }, WAIT)).closest('tr')!
    expect(within(res1).getByText('No session today')).toBeInTheDocument()
    expect(within(res1).getByText(/ran, no trade. Now stopped with an error/)).toBeInTheDocument()
    expect(within(res1).getAllByText('Waiting for master contracts').length).toBeGreaterThan(0)
    const alpha = screen.getByRole('link', { name: 'alpha_1510' }).closest('tr')!
    expect(within(alpha).queryByText('No session today')).not.toBeInTheDocument()
    expect(within(alpha).getByText(/net .*1,820.*stopped on schedule/)).toBeInTheDocument()
  })

  it('sorts by any column, and a second click reverses it', async () => {
    renderPage()
    await screen.findByRole('link', { name: 'alpha_1510' }, WAIT)
    fireEvent.click(screen.getByRole('button', { name: 'Total net' }))
    expect(bodyRows()[0]).toHaveTextContent('alpha_1510') // high first
    fireEvent.click(screen.getByRole('button', { name: /Total net/ }))
    expect(bodyRows()[0]).toHaveTextContent('res1_1510')
  })

  it('opens a run from its row, and its positions in one click', async () => {
    renderPage()
    fireEvent.click(await screen.findByLabelText('2 open positions of alpha_1510', {}, WAIT))
    expect(
      await screen.findByText('at /runs/strategy/alpha?tab=positions', {}, WAIT)
    ).toBeInTheDocument()
  })

  it('a row click opens the run', async () => {
    renderPage()
    const res1 = (await screen.findByRole('link', { name: 'res1_1510' }, WAIT)).closest('tr')!
    fireEvent.click(within(res1).getAllByRole('cell')[3])
    expect(await screen.findByText('at /runs/strategy/res1', {}, WAIT)).toBeInTheDocument()
  })

  it('says the strategy accounts could not be read, never that there are none', async () => {
    vi.mocked(getRunsOverview).mockRejectedValueOnce(new Error('500'))
    renderPage()
    expect(
      await screen.findByText(/Your strategy accounts could not be read just now/, {}, WAIT)
    ).toBeInTheDocument()
    expect(screen.queryByText(/No strategy trades an account/)).not.toBeInTheDocument()
  })

  it('lists every Run first, with its money, open positions and Health', async () => {
    renderPage()
    const table = await screen.findByRole('link', { name: 'res1' }, WAIT)
    const row = table.closest('tr')!
    const cells = within(row)
      .getAllByRole('cell')
      .map((c) => c.textContent)
    expect(cells).toContain('Direct · Isolated')
    expect(cells).toContain('₹5,00,000.00') // initial capital
    expect(cells).toContain('₹5,12,345.00') // current capital
    expect(cells).toContain('2') // open positions
    // Its own words: the state alone does not say what is wrong.
    expect(cells).toContain('Warning since 09:16: the entry was late.')
  })

  it('shows strategy accounts under their own heading, and offers none to open', async () => {
    renderPage()
    expect(
      await screen.findByRole('heading', { name: 'Strategy accounts' }, WAIT)
    ).toBeInTheDocument()
    expect(screen.queryByText(/open an account/i)).not.toBeInTheDocument()
  })

  it('has no strategy accounts heading once none exist', async () => {
    vi.mocked(getRunsOverview).mockResolvedValueOnce({
      ...OVERVIEW,
      runs: [],
      unavailable: [],
      closed_accounts: [],
    })
    renderPage()
    expect(await screen.findByRole('link', { name: 'res1' }, WAIT)).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Strategy accounts' })).not.toBeInTheDocument()
  })

  it('offers the P&L page only while it is shown', async () => {
    const first = renderPage()
    expect(await screen.findByRole('link', { name: 'Open P&L' }, WAIT)).toBeInTheDocument()
    first.unmount()
    vi.mocked(getPagePreferences).mockResolvedValue({ pnl_hidden: [], pnl_page_hidden: true })
    renderPage()
    await screen.findByRole('link', { name: 'res1' }, WAIT)
    await waitFor(() =>
      expect(screen.queryByRole('link', { name: 'Open P&L' })).not.toBeInTheDocument()
    )
    expect(screen.queryByText(/on the P&L page/)).not.toBeInTheDocument()
    vi.mocked(getPagePreferences).mockResolvedValue({ pnl_hidden: [], pnl_page_hidden: false })
  })

  it('compares the Runs ticked, two or more', async () => {
    renderPage()
    const compare = await screen.findByRole('button', { name: 'Compare selected' }, WAIT)
    fireEvent.click(await screen.findByRole('checkbox', { name: 'Select res1' }))
    expect(compare).toBeDisabled()
    fireEvent.click(screen.getByRole('checkbox', { name: 'Select pair' }))
    fireEvent.click(compare)
    expect(await screen.findByText('at /runs/compare?runs=1,2')).toBeInTheDocument()
  })

  it('deletes the Runs ticked one by one, after a dialog naming them, each with its own result', async () => {
    vi.mocked(deleteRun)
      .mockRejectedValueOnce({
        response: { data: { message: 'res1 has placed orders, so it keeps its record.' } },
      })
      .mockResolvedValueOnce(undefined)
    renderPage()
    const remove = await screen.findByRole('button', { name: 'Delete' }, WAIT)
    expect(remove).toBeDisabled()
    fireEvent.click(await screen.findByRole('checkbox', { name: 'Select res1' }))
    fireEvent.click(screen.getByRole('checkbox', { name: 'Select pair' }))
    fireEvent.click(remove)
    const dialog = await screen.findByRole('alertdialog')
    expect(within(dialog).getByText('Delete these 2 Runs?')).toBeInTheDocument()
    expect(within(dialog).getByText('res1')).toBeInTheDocument()
    expect(within(dialog).getByText('pair')).toBeInTheDocument()
    fireEvent.click(within(dialog).getByRole('button', { name: 'Delete' }))
    const results = await screen.findByRole('list', { name: 'What happened to each Run' }, WAIT)
    expect(results).toHaveTextContent('res1: res1 has placed orders, so it keeps its record.')
    expect(results).toHaveTextContent('pair: Deleted') // the refusal did not stop it
    expect(vi.mocked(deleteRun).mock.calls.map((c) => c[0])).toEqual([1, 2])
  })

  it('pauses the Runs ticked and names a strategy that did not stop', async () => {
    vi.mocked(actOnRun).mockResolvedValueOnce({ did_not_stop: ['RES-1'] } as unknown as Run)
    renderPage()
    fireEvent.click(await screen.findByRole('checkbox', { name: 'Select res1' }, WAIT))
    fireEvent.click(screen.getByRole('button', { name: 'Pause' }))
    fireEvent.click(
      within(await screen.findByRole('alertdialog')).getByRole('button', { name: 'Pause' })
    )
    const results = await screen.findByRole('list', { name: 'What happened to each Run' }, WAIT)
    expect(results).toHaveTextContent('RES-1 did not stop when asked')
    expect(actOnRun).toHaveBeenCalledWith(1, 'pause')
  })

  it('names its tabs Runs, P&L calendar, Compare runs and Accounts', async () => {
    renderPage()
    const nav = await screen.findByRole('navigation', { name: 'Runs' })
    expect(
      within(nav)
        .getAllByRole('link')
        .map((l) => l.textContent)
    ).toEqual(['Runs', 'P&L calendar', 'Compare runs', 'Accounts'])
  })
})

describe('describeLastSession', () => {
  const format = (v: number) => `Rs ${v}`
  it('names an early failure with its exit code', () => {
    const last = { ...row('a', {}).last_session, ended: 'failed' as const, exit_code: 1 }
    expect(describeLastSession(last, format).headline).toBe(
      '04 Dec: net Rs 1820, ended early with an error (exit code 1)'
    )
  })
  it('says never run for a run that has not started', () => {
    const last = { ...row('a', {}).last_session, ended: 'never' as const, date: null }
    expect(describeLastSession(last, format).headline).toBe('Never run')
  })
  it('says never run, with the refusal, when the first start was refused', () => {
    const last = {
      ...row('a', {}).last_session,
      ended: 'error' as const,
      date: null,
      error: 'Waiting for master contracts',
    }
    expect(describeLastSession(last, format)).toMatchObject({
      headline: 'Never run',
      detail: 'Waiting for master contracts',
    })
  })
})
