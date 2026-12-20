import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { afterEach, describe, expect, it, onTestFinished, vi } from 'vitest'
import { actOnRun, getRun, type Run } from '@/api/runs'
import RunDetail from './RunDetail'

vi.mock('./PnlReport', () => ({ PnlReport: () => <p>report</p>, COLORS: ['#000'] }))
vi.mock('./BacktestPanel', () => ({ BacktestPanel: () => <p>backtests</p> }))

const version = {
  number: 1,
  effective_from: '2026-10-15',
  capital: 500000,
  mode: 'isolated',
  policy: 'own',
  limit: 'capital',
  loss_limit_pct: 2,
  members: [
    {
      id: 1,
      seat: 'a',
      label: 'Alpha',
      script_id: 'alpha',
      allocation_kind: 'fixed',
      allocation_value: 300000,
      allocated: 300000,
      sizing: 'platform',
      capital_dependent: false,
      fingerprint: 'f1',
      order_name: 'Trial / Alpha',
      settings: {
        exchange: 'NSE',
        schedule: { start: '09:16', stop: '15:10', days: [] },
        symbols: [],
        script_name: 'Alpha',
        file_name: 'alpha.py',
        code_hash: 'abcdef1234567',
      },
    },
  ],
}
const run = (id: number, name: string): Run =>
  ({
    id,
    name,
    status: 'active',
    version,
    upcoming: { ...version, number: 2, effective_from: '2026-10-16' },
    accounts: { a: 'u~1' },
    days: [
      {
        seat: 'a',
        trade_date: '2026-10-15',
        opening_capital: 300000,
        transfer: 0,
        limit: 300000,
        closing_balance: null,
        gross: null,
        charges: null,
        net: null,
        trades: null,
        closed: false,
      },
    ],
    today: {
      date: '2026-10-15',
      opened: true,
      seats: [
        {
          seat: 'a',
          label: 'Alpha',
          opening: 300000,
          transfer: 0,
          limit: 300000,
          loss_limit: 6000,
          stopped: false,
          net: -120,
          charges: 40,
          trades: 2,
          exposure: 3000,
          positions: [],
        },
      ],
      members: [{ seat: 'a', label: 'Alpha', capital: 300000 }],
    },
    copies: [
      {
        time: '10:00:00',
        member: 'Alpha',
        seat: 'a',
        symbol: 'SBIN',
        action: 'BUY',
        quantity: 30,
        price: 100,
        status: 'placed',
        reason: null,
      },
      {
        time: '11:02:40',
        member: 'Alpha',
        seat: 'a',
        symbol: 'SBIN',
        action: 'BUY',
        quantity: 10,
        price: 101,
        status: 'refused',
        reason: 'past its limit',
      },
    ],
    sources: [
      {
        name: 'Alpha #f1',
        fingerprint: 'f1',
        status: 'active',
        running: true,
        reference_capital: 10_000_000,
        schedule: null,
        runs: [name],
      },
    ],
    events: [
      { kind: 'day_opened', detail: { day: '2026-10-15', version: 1 }, at: '2026-10-15T03:35:00' },
    ],
  }) as unknown as Run

/** A direct Run: each strategy trades the Run's account itself (id 9). */
const directRun = (): Run => {
  const base = run(9, 'res1')
  const member = {
    ...version.members[0],
    label: 'res1',
    order_name: 'res1',
    sizing: 'self',
    settings: {
      ...version.members[0].settings,
      schedule: { start: '09:20', stop: '15:20', days: ['mon', 'tue', 'wed', 'thu', 'fri'] },
      env: { ALGO_PAPER_RUN: 'res1' },
      launcher: true,
    },
    state: 'waiting',
    state_message: 'Starts at 09:20.',
    launcher: true,
    env: { ALGO_PAPER_RUN: 'res1' },
    runtime_status: {
      state: 'healthy',
      reason: 'reported',
      message: 'Healthy: Holding SBIN 10 MIS.',
      as_of: '2026-10-15T10:15:02+05:30',
      source: 'shared',
    },
  }
  return {
    ...base,
    version: { ...version, policy: 'own', execution: 'direct', members: [member] },
    upcoming: null,
    copies: [],
    sources: [],
    events: [
      {
        kind: 'member_did_not_stop',
        detail: { label: 'res1', action: 'pause' },
        at: '2026-10-15T05:00:00',
      },
    ],
  } as unknown as Run
}

vi.mock('@/api/runs', async (original) => ({
  ...(await original<typeof import('@/api/runs')>()),
  getRun: vi.fn(async (id: number) => (id === 9 ? directRun() : run(id, 'Trial'))),
  listRuns: vi.fn(async () => [run(1, 'Trial'), run(2, 'Trial two')]),
  getSources: vi.fn(async () => []),
  actOnRun: vi.fn(async (id: number) => run(id, 'Trial')),
  getPagePreferences: vi.fn(async () => ({ pnl_hidden: [], pnl_page_hidden: false })),
}))

function renderAt(path: string) {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/runs/:runId" element={<RunDetail />} />
          <Route path="/runs/compare" element={<p>Compare page</p>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  )
}

afterEach(() => vi.clearAllMocks())

// Whole pages render: give them room beside other files on a loaded machine.
describe('RunDetail', { timeout: 15_000 }, () => {
  it("shows today's copies, a refusal with its reason, and the upcoming edit", async () => {
    renderAt('/runs/1')
    expect(
      await screen.findByText('Refused: past its limit. The next trade catches up.')
    ).toBeInTheDocument()
    expect(screen.getByText("Filled at the source's price")).toBeInTheDocument()
    expect(screen.getByText(/An edit applies from 2026-10-16 \(version 2\)/)).toBeInTheDocument()
    const row = screen.getByRole('row', { name: /^Alpha/ })
    expect(within(row).getByText('1 filled · 1 refused')).toBeInTheDocument()
    expect(within(row).getByText('Alpha #f1 at 3.00%')).toBeInTheDocument()
  })

  it('asks before the kill switch closes everything', async () => {
    renderAt('/runs/1')
    fireEvent.click(await screen.findByRole('button', { name: 'Kill switch' }))
    const dialog = await screen.findByRole('alertdialog')
    expect(actOnRun).not.toHaveBeenCalled()
    fireEvent.click(within(dialog).getByRole('button', { name: 'Kill switch' }))
    await waitFor(() => expect(actOnRun).toHaveBeenCalledWith(1, 'kill'))
  })
})

describe('RunDetail, direct', { timeout: 15_000 }, () => {
  it("shows each strategy's state, schedule and Health, and nothing about copying", async () => {
    renderAt('/runs/9')
    const table = await screen.findByRole('table', { name: 'Strategies' })
    const row = within(table).getByRole('row', { name: /^res1/ })
    expect(within(row).getByText('Waiting')).toBeInTheDocument()
    expect(within(row).getByText('Starts at 09:20.')).toBeInTheDocument()
    expect(within(row).getByText(/09:20 to 15:20/)).toBeInTheDocument()
    expect(within(row).getByText('Healthy: Holding SBIN 10 MIS.')).toBeInTheDocument()
    expect(within(row).getByText(/From the older shared status folder/)).toBeInTheDocument()
    expect(screen.queryByText('Copies today')).not.toBeInTheDocument()
    expect(screen.queryByRole('tab', { name: 'Backtests' })).not.toBeInTheDocument()
    expect(within(table).queryByRole('columnheader', { name: 'Limit' })).not.toBeInTheDocument()
    // A process that did not stop is named with what to do next.
    expect(
      screen.getByText(
        "res1 did not stop when asked and is still trading in this Run's account. Press Pause again; if it is still running, restart OpenAlgo."
      )
    ).toBeInTheDocument()
  })

  it('says how its money and limits work in its settings', async () => {
    renderAt('/runs/9')
    fireEvent.mouseDown(await screen.findByRole('tab', { name: 'Settings and history' }))
    expect(
      await screen.findByText('Charges: every fill is charged; the main Sandbox book is not.')
    ).toBeInTheDocument()
    expect(screen.getByText(/Order sizing: decided by the strategy/)).toBeInTheDocument()
    expect(screen.getByText(/Counts intraday positions only/)).toBeInTheDocument()
    expect(screen.getByText('ALGO_PAPER_RUN=res1')).toBeInTheDocument()
  })

  it("shows its capital, and splits a Shared Run's day by strategy", async () => {
    const real = vi.mocked(getRun).getMockImplementation()
    const shared = directRun()
    vi.mocked(getRun).mockImplementation(async () => ({
      ...shared,
      version: { ...shared.version, mode: 'shared' },
      money: {
        initial_capital: 1000000,
        equity: 1000125,
        cash: 1000125,
        margin_used: 0,
        unrealized: 0,
        today: { gross: 130, charges: 5, net: 125 },
        total: { gross: 130, charges: 5, net: 125 },
      },
      split: {
        today: {
          members: [{ label: 'A', gross: 100, charges: 5, net: 95, positions: [], fills: 2 }],
          not_attributed: {
            gross: 30,
            charges: 0,
            net: 30,
            positions: [{ symbol: 'SBIN', exchange: 'NSE', product: 'MIS', quantity: 5 }],
            fills: 2,
          },
          flagged: ['B'],
        },
        days: [],
      },
    }))
    onTestFinished(() => {
      if (real) vi.mocked(getRun).mockImplementation(real)
    })
    renderAt('/runs/9')
    const table = await screen.findByRole('table', { name: 'Today by strategy' })
    expect(within(table).getByRole('row', { name: /^A/ })).toBeInTheDocument()
    expect(within(table).getByRole('row', { name: /^Not attributed/ })).toHaveTextContent('SBIN +5')
    expect(
      screen.getByText(/B ran today, but none of today's trades carry its name/)
    ).toBeInTheDocument()
    expect(screen.getByText('Initial capital').parentElement).toHaveTextContent('10,00,000')
    expect(screen.getByText('Current capital').parentElement).toHaveTextContent('10,00,125')
  })

  it('asks before Pause, and names a strategy that did not stop', async () => {
    // No event yet: the sentence can only come from the answer to Pause.
    const real = vi.mocked(getRun).getMockImplementation()
    vi.mocked(getRun).mockImplementation(async () => ({ ...directRun(), events: [] }))
    onTestFinished(() => {
      if (real) vi.mocked(getRun).mockImplementation(real)
    })
    vi.mocked(actOnRun).mockResolvedValueOnce({ ...directRun(), did_not_stop: ['res1'] })
    renderAt('/runs/9')
    expect(await screen.findByRole('table', { name: 'Strategies' })).toBeInTheDocument()
    expect(screen.queryByText(/did not stop when asked/)).not.toBeInTheDocument()
    fireEvent.click(await screen.findByRole('button', { name: 'Pause' }))
    const dialog = await screen.findByRole('alertdialog')
    expect(
      within(dialog).getByText(/Pause stops every strategy in this Run now/)
    ).toBeInTheDocument()
    expect(actOnRun).not.toHaveBeenCalled()
    fireEvent.click(within(dialog).getByRole('button', { name: 'Pause' }))
    await waitFor(() => expect(actOnRun).toHaveBeenCalledWith(9, 'pause'))
    expect(
      await screen.findAllByText(/res1 did not stop when asked and is still trading/)
    ).not.toHaveLength(0)
  })
})
