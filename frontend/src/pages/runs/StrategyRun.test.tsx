import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { describe, expect, it, vi } from 'vitest'
import { getStrategyRun, type StrategyRunDay, type StrategyRunPage } from '@/api/runs'
import StrategyRun from './StrategyRun'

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

const IDENTITY = {
  id: 'res1',
  name: 'Res-1',
  order_tag: 'Res-1',
  file_name: 'res1.py',
  exchange: 'NSE',
  mode: 'sandbox',
  status: 'stopped',
  status_message: 'Stopped',
  is_running: false,
  schedule: { start: '09:00', stop: '16:00', days: ['mon', 'tue'], on: true },
  settings: [
    { name: 'ALGO_PAPER_RUN', value: 'res1_1510', source: 'own' as const },
    { name: 'ALGO_PAPER_DISASTER_STOP_PCT', value: '2', source: 'inherited' as const },
    { name: 'ALGO_SHADOW', value: null, source: 'unset' as const },
  ],
  ledger_run_name: 'res1_1510',
}

const OPEN: StrategyRunPage = {
  ...IDENTITY,
  account_state: 'open',
  account: {
    label: 'res1_1510',
    starting_capital: 500000,
    charges: true,
    opened: '2026-12-01T10:00:00',
    status: 'active',
  },
  money: {
    capital: 500000,
    equity: 507200,
    cash: 451300,
    margin_used: 55900,
    unrealized: 0,
    today: { gross: 3973, charges: 73, net: 3900 },
    total: { gross: 7510, charges: 310, net: 7200 },
  },
  open_positions: 1,
  trades_today: 1,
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
  curve: [],
  positions: [
    {
      symbol: 'SBIN',
      exchange: 'NSE',
      product: 'MIS',
      quantity: 10,
      average_price: 800,
      ltp: 812,
      pnl: 120,
      unrealized_pnl: 120,
    },
  ],
  orderbook: [],
  tradebook: [],
  events: [
    { date: '2026-12-01', kind: 'open', amount: 500000, reason: 'res1_1510', reference: null },
  ],
}

const DAYS: StrategyRunDay[] = [
  {
    date: '2026-12-03',
    gross: 1500,
    charges: 60,
    net: 1440,
    trades: 4,
    flat_at_close: false,
    cumulative_gross: 1500,
    cumulative_net: 1440,
  },
]

vi.mock('@/api/runs', async (original) => ({
  ...(await original<typeof import('@/api/runs')>()),
  getStrategyRun: vi.fn(async () => OPEN),
  getStrategyRunDays: vi.fn(async () => DAYS),
  getStrategyRunTrades: vi.fn(async () => ({ trades: [], page: 1, pages: 1, total: 0 })),
}))

vi.mock('@/api/python-strategy', () => ({
  pythonStrategyApi: { bindAccount: vi.fn(), fundAccount: vi.fn(), closeAccount: vi.fn() },
}))

function renderAt(path: string) {
  return render(
    <QueryClientProvider
      client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
    >
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/runs/strategy/:strategyId" element={<StrategyRun />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  )
}

describe('StrategyRun', () => {
  it('shows its money gross, charges and net, its settings and its positions', async () => {
    renderAt('/runs/strategy/res1?tab=positions')
    expect(await screen.findByRole('heading', { name: /res1_1510/ }, WAIT)).toBeInTheDocument()
    expect(screen.getByText(/Ledger run name/)).toHaveTextContent('res1_1510')
    expect(screen.getByText('Today, net').parentElement).toHaveTextContent(
      /3,973.* gross, .*73.* charges, .*3,900.* net/
    )
    expect(screen.getByText('inherited from .env')).toBeInTheDocument()
    expect(screen.getByText('not set')).toBeInTheDocument()
    expect(screen.getByText(/net .*1,820.*stopped on schedule/)).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: 'Positions (1)' })).toHaveAttribute(
      'aria-selected',
      'true'
    )
    expect(screen.getByText('SBIN NSE')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Add money' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Close account' })).toBeInTheDocument()
  })

  it('flags a day that ended holding a position', async () => {
    renderAt('/runs/strategy/res1?tab=days')
    expect(
      await screen.findByText('Held a position: closed trades only', {}, WAIT)
    ).toBeInTheDocument()
    expect(screen.getByText(/Ended holding a position .*03 Dec/)).toBeInTheDocument()
  })

  it('lists the money moved in and out', async () => {
    renderAt('/runs/strategy/res1?tab=money')
    const panel = await screen.findByRole('tabpanel', {}, WAIT)
    expect(within(panel).getByText('Opened')).toBeInTheDocument()
  })

  it('without an account, says what opening one needs and offers it', async () => {
    vi.mocked(getStrategyRun).mockResolvedValueOnce({
      ...IDENTITY,
      status: 'running',
      account_state: 'none',
      before_opening: {
        stopped: false,
        main_book_readable: true,
        held: ['SBIN'],
        resting: [],
      },
    })
    renderAt('/runs/strategy/res1')
    expect(
      await screen.findByText('Stop the strategy first: it is running.', {}, WAIT)
    ).toBeInTheDocument()
    expect(screen.getByText(/It still holds SBIN in the main book/)).toBeInTheDocument()
    expect(screen.getByRole('checkbox', { name: 'Charge fills' })).toBeChecked()
    expect(screen.getByLabelText('Name')).toHaveValue('res_1')
    expect(screen.getByRole('button', { name: 'Open account' })).toBeDisabled()
  })

  it('never ticks a check it could not make', async () => {
    vi.mocked(getStrategyRun).mockResolvedValueOnce({
      ...IDENTITY,
      account_state: 'none',
      before_opening: { stopped: true, main_book_readable: false, held: [], resting: [] },
    })
    renderAt('/runs/strategy/res1')
    expect(
      await screen.findByText(/resting orders could not be checked/, {}, WAIT)
    ).toBeInTheDocument()
    const items = screen.getAllByRole('listitem')
    expect(items.filter((li) => li.textContent?.startsWith('Done'))).toHaveLength(1) // stopped only
  })
})
