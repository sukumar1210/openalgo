import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  getPagePreferences,
  getPnl,
  listRuns,
  type PagePreferences,
  type PnlQuery,
  type PnlSeries,
  type Run,
  setPagePreferences,
} from '@/api/runs'
import { getDashboard } from '@/api/strategy-dashboard'
import PnlDashboard, { filterLabel, windowOf } from './PnlDashboard'
import { dayRows, PnlReport, toCsv } from './PnlReport'

vi.mock('@/components/portfolio/PortfolioLineChart', () => ({
  PortfolioLineChart: ({ series }: { series: { name: string }[] }) => (
    <ul aria-label="chart">
      {series.map((s) => (
        <li key={s.name}>{s.name}</li>
      ))}
    </ul>
  ),
}))

const summary = {
  total_pnl: 0,
  gross_pnl: 0,
  charges: 0,
  unmodelled_fills: 0,
  return_pct: 0,
  days: 2,
  winning_days: 1,
  best_day: 0,
  worst_day: 0,
  max_drawdown: 0,
  max_drawdown_pct: 0,
  trades: 0,
  last_day: '2026-10-15',
}

function series(key: string, name: string, nets: [string, number][]): PnlSeries {
  let total = 0
  return {
    key,
    name,
    kind: 'run',
    charged: true, // a Run's accounts pay their charges
    summary: { ...summary, total_pnl: nets.reduce((t, [, n]) => t + n, 0) },
    daily: nets.map(([date, net]) => {
      total += net
      return {
        date,
        opening: 500000,
        transfer: 0,
        pnl: net + 20,
        charges: 20,
        net,
        trades: 2,
        cumulative: total,
      }
    }),
  }
}

const RUNS = [
  { id: 1, name: 'Alpha, isolated' },
  { id: 2, name: 'Alpha, pooled' },
].map(
  ({ id, name }) =>
    ({
      id,
      name,
      status: 'active',
      version: { members: [{ seat: `s${id}`, label: `Member ${id}` }] },
      days: [],
    }) as unknown as Run
)

// The server's copy of the page's preferences: a reload reads it again.
const server = vi.hoisted(() => ({
  preferences: { pnl_hidden: [] as string[], pnl_page_hidden: false },
  strategies: [] as { key: string; name: string }[],
}))

// Three strategies outside Runs on one 5,00,000 account, nets by hand:
// res1 -8,944 then +4,406.12; res1_1330 +100 on day one; res1_trail3 -50 on day two.
const OUTSIDE: [string, string, [string, number][]][] = [
  [
    'name:res1',
    'res1',
    [
      ['2026-12-07', -8944],
      ['2026-12-08', 4406.12],
    ],
  ],
  ['name:res1_1330', 'res1_1330', [['2026-12-07', 100]]],
  ['name:res1_trail3', 'res1_trail3', [['2026-12-08', -50]]],
]

vi.mock('@/api/runs', async (original) => ({
  ...(await original<typeof import('@/api/runs')>()),
  listRuns: vi.fn(async () => RUNS),
  getPagePreferences: vi.fn(async () => ({ ...server.preferences })),
  setPagePreferences: vi.fn(async (change: Partial<PagePreferences>) => {
    server.preferences = { ...server.preferences, ...change }
    return { ...server.preferences }
  }),
  getPnl: vi.fn(async (query: PnlQuery) => {
    const out: PnlSeries[] = []
    for (const id of query.runs ?? [])
      out.push(
        series(`run:${id}`, RUNS[id - 1].name, [
          ['2026-10-14', 1000 * id],
          ['2026-10-15', -400],
        ])
      )
    if (query.main) out.push(series('main', 'Main Sandbox account', [['2026-10-15', 50]]))
    for (const [key, name, nets] of OUTSIDE)
      if (query.strategies?.includes(key)) out.push(series(key, name, nets))
    const byDate = new Map<string, number>()
    for (const s of out)
      for (const d of s.daily) byDate.set(d.date, (byDate.get(d.date) ?? 0) + d.net)
    return {
      series: out,
      combined: series(
        'combined',
        'Combined',
        [...byDate.entries()].sort().map(([d, n]) => [d, n] as [string, number])
      ),
    }
  }),
}))

vi.mock('@/api/strategy-dashboard', async (original) => ({
  ...(await original<typeof import('@/api/strategy-dashboard')>()),
  getDashboard: vi.fn(async () => ({
    capital: 500000,
    strategies: server.strategies,
    combined: null,
  })),
}))

function renderPage() {
  return render(
    <QueryClientProvider
      client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
    >
      <MemoryRouter initialEntries={['/runs/pnl']}>
        <PnlDashboard />
      </MemoryRouter>
    </QueryClientProvider>
  )
}

const lastQuery = () => vi.mocked(getPnl).mock.calls.at(-1)?.[0]

/** One CSV line's cells, a quoted cell's commas and doubled quotes kept. */
function csvCells(line: string): string[] {
  const out: string[] = []
  let cell = ''
  let quoted = false
  for (let i = 0; i < line.length; i++) {
    const ch = line[i]
    if (quoted && ch === '"' && line[i + 1] === '"') {
      cell += '"'
      i++
    } else if (ch === '"') {
      quoted = !quoted
    } else if (ch === ',' && !quoted) {
      out.push(cell)
      cell = ''
    } else {
      cell += ch
    }
  }
  out.push(cell)
  return out
}

beforeEach(() => {
  server.preferences = { pnl_hidden: [], pnl_page_hidden: false }
  server.strategies = OUTSIDE.map(([key, name]) => ({ key, name }))
})
afterEach(() => vi.clearAllMocks())

const kpi = (label: string) =>
  (screen.getByText(label).parentElement?.textContent ?? '').replace(/[^0-9.-]/g, '')

// Driving a real menu takes a second or two, more on a loaded machine.
const MENU_BUDGET = 20_000

const lastSaved = () => vi.mocked(setPagePreferences).mock.lastCall?.[0]

/** The filter's button once its three lists have loaded, which takes longer on a loaded machine. */
const filterButton = (name: string | RegExp) =>
  screen.findByRole('button', { name }, { timeout: 10_000 })

async function openFilter(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await filterButton(/selected$/))
}

// Whole pages render: give them room beside other files on a loaded machine.
describe('PnlDashboard', { timeout: 15_000 }, () => {
  it(
    'shows everything until the trader unselects it, and the filter changes the series',
    async () => {
      const user = userEvent.setup({ delay: null })
      renderPage()
      expect(await filterButton('All 6 selected')).toBeInTheDocument()
      await waitFor(() => expect(lastQuery()?.runs).toEqual([1, 2]))
      expect(lastQuery()?.main).toBe(true)
      expect(lastQuery()?.strategies).toEqual(OUTSIDE.map(([key]) => key))

      await openFilter(user)
      await user.click(screen.getByRole('menuitemcheckbox', { name: 'Alpha, pooled' }))
      await waitFor(() => expect(lastQuery()?.runs).toEqual([1]))
      await user.keyboard('{Escape}')
      // One Run chosen: a strategy within it can be shown on its own.
      fireEvent.change(screen.getByRole('combobox', { name: 'Strategy within the Run' }), {
        target: { value: 's1' },
      })
      await waitFor(() => expect(lastQuery()?.members).toEqual([[1, 's1']]))
      expect(lastQuery()?.runs).toEqual([])
    },
    MENU_BUDGET
  )

  it('opens a day chosen in the calendar beside it', async () => {
    server.preferences.pnl_hidden = OUTSIDE.map(([key]) => key) // October's Runs only
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: /2026-10-15: net/ }))
    const aside = screen.getByRole('complementary', { name: 'The day chosen' })
    expect(within(aside).getByRole('heading', { name: '2026-10-15' })).toBeInTheDocument()
    expect(within(aside).getByText('Alpha, isolated')).toBeInTheDocument()
    expect(within(aside).getByText('Alpha, pooled')).toBeInTheDocument()
  })

  it('downloads exactly the rows the table shows', async () => {
    const blobs: Blob[] = []
    URL.createObjectURL = vi.fn((blob: Blob) => {
      blobs.push(blob)
      return 'blob:pnl'
    }) as typeof URL.createObjectURL
    URL.revokeObjectURL = vi.fn()
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: 'Download CSV' }))
    // jsdom's Blob has no text(); a FileReader reads it as a browser would.
    const text = await new Promise<string>((resolve) => {
      const reader = new FileReader()
      reader.onload = () => resolve(String(reader.result))
      reader.readAsText(blobs[0])
    })
    const lines = text.split('\n')
    const table = screen.getByRole('table', { name: 'Every day' })
    const rows = within(table).getAllByRole('row').slice(1)
    expect(lines).toHaveLength(rows.length + 1)
    rows.forEach((row, i) => {
      const cells = within(row)
        .getAllByRole('cell')
        .map((c) => c.textContent)
      const [date, name, , , , , net, , trades] = csvCells(lines[i + 1])
      expect([cells[0], cells[1], cells[8]]).toEqual([date, name, trades])
      expect(Number((cells[6] ?? '').replace(/[^0-9.-]/g, ''))).toBe(Number(net))
    })
  })
})

describe('the main account and its strategies', { timeout: 15_000 }, () => {
  // Three strategies on one main Sandbox account of 5,00,000: day one -8,844
  // gross, day two +4,356.12. The account is never charged, so its balance
  // moves by the gross: it ends at 4,95,512.12, whatever the modelled charges.
  const days = [
    { date: '2026-12-07', opening: 500000, pnl: -8844, charges: 60, net: -8904 },
    { date: '2026-12-08', opening: 491156, pnl: 4356.12, charges: 40, net: 4316.12 },
  ].map((d, i, all) => ({
    ...d,
    transfer: 0,
    trades: 4,
    account: d.pnl,
    cumulative: all.slice(0, i + 1).reduce((t, x) => t + x.net, 0),
  }))
  const combined: PnlSeries = {
    key: 'combined',
    name: 'Combined',
    kind: 'combined',
    daily: days,
    charged: false,
    summary: {
      ...summary,
      total_pnl: -4587.88,
      gross_pnl: -4487.88,
      charges: 100,
      return_pct: -0.917576,
      basis: 500000,
      account_pnl: -4487.88,
      capital_now: 495512.12,
    },
  }
  const kpi = (label: string) =>
    (screen.getByText(label).parentElement?.textContent ?? '').replace(/[^0-9.-]/g, '')

  it('says the charges are modelled, and the capital follows the account', async () => {
    vi.mocked(getPnl).mockResolvedValueOnce({
      series: [{ ...combined, key: 'main', name: 'Main Sandbox account', kind: 'main' }],
      combined,
      note: 'res1, res1_1330 are already part of Main Sandbox account, so they are counted once, in it.',
    })
    render(
      <QueryClientProvider client={new QueryClient()}>
        <PnlReport
          query={{ main: true, strategies: ['name:res1', 'name:res1_1330'] }}
          view="combined"
        />
      </QueryClientProvider>
    )

    expect(await screen.findByText('Net, after modelled charges')).toBeInTheDocument()
    expect(kpi('Account P&L')).toContain('-4487.88')
    expect(kpi('Capital now')).toContain('495512.12')
    expect(
      screen.getByText('modelled: the main Sandbox account is never charged')
    ).toBeInTheDocument()
    expect(screen.getByText(/already part of Main Sandbox account/)).toBeInTheDocument()
    expect(
      screen.getByText(
        "Return is the account balance's change; net return is after modelled charges."
      )
    ).toBeInTheDocument()
    // The account's own P&L is a column of its own, in the table and the CSV.
    const table = screen.getByRole('table', { name: 'Every day' })
    expect(within(table).getByRole('columnheader', { name: 'Account' })).toBeInTheDocument()
  })
})

describe('a line under more than one order name', () => {
  it('says which other names its orders carry', async () => {
    vi.mocked(getPnl).mockResolvedValueOnce({
      series: [
        {
          ...series('python:res1', 'res1', [['2026-12-07', 100]]),
          kind: 'python',
          other_names: ['alpha_a_adapter'],
        },
        {
          ...series('python:res1_1330', 'res1_1330', [['2026-12-07', 50]]),
          kind: 'python',
          other_names: [],
        },
      ],
      combined: series('combined', 'Combined', [['2026-12-07', 150]]),
    })
    render(
      <QueryClientProvider client={new QueryClient()}>
        <PnlReport query={{ strategies: ['python:res1', 'python:res1_1330'] }} view="individual" />
      </QueryClientProvider>
    )
    expect(await screen.findByText('Includes orders named alpha_a_adapter')).toBeInTheDocument()
    expect(screen.getAllByText(/Includes orders named/)).toHaveLength(1)
  })
})

describe('the filter', () => {
  const onlyOutside = () => {
    server.preferences.pnl_hidden = ['run:1', 'run:2', 'main']
  }

  it(
    'recomputes Combined from what is selected: toggle one, unselect all, select all',
    async () => {
      const user = userEvent.setup({ delay: null })
      onlyOutside()
      renderPage()
      expect(await filterButton('3 of 6 selected')).toBeInTheDocument()
      expect(screen.getByText(/3 hidden/)).toBeInTheDocument()
      // All three: -8,944 + 4,406.12 + 100 - 50.
      await waitFor(() => expect(kpi('Net, after charges')).toBe('-4487.88'))

      await openFilter(user)
      await user.click(screen.getByRole('menuitemcheckbox', { name: 'res1_1330' }))
      expect(lastSaved()).toEqual({
        pnl_hidden: ['run:1', 'run:2', 'main', 'name:res1_1330'],
      })
      await waitFor(() =>
        expect(lastQuery()?.strategies).toEqual(['name:res1', 'name:res1_trail3'])
      )
      await waitFor(() => expect(kpi('Net, after charges')).toBe('-4587.88'))
      await user.keyboard('{Escape}') // an open menu hides the rest of the page
      expect(screen.getByRole('button', { name: '2 of 6 selected' })).toBeInTheDocument()

      await openFilter(user)
      await user.click(screen.getByRole('menuitem', { name: 'Unselect all' }))
      expect(await screen.findByText(/Nothing selected/)).toBeInTheDocument()
      expect(screen.queryByText('Net, after charges')).not.toBeInTheDocument()
      expect(screen.getByRole('button', { name: 'None selected' })).toBeInTheDocument()

      await openFilter(user)
      await user.click(screen.getByRole('menuitem', { name: 'Select all' }))
      expect(lastSaved()).toEqual({ pnl_hidden: [] })
      expect(await filterButton('All 6 selected')).toBeInTheDocument()
      expect(screen.queryByText(/hidden\./)).not.toBeInTheDocument()
    },
    MENU_BUDGET
  )

  it(
    'keeps the selection on the server, so a reload shows it',
    async () => {
      const user = userEvent.setup({ delay: null })
      const first = renderPage()
      await openFilter(user)
      await user.click(screen.getByRole('menuitemcheckbox', { name: 'res1_trail3' }))
      await waitFor(() => expect(server.preferences.pnl_hidden).toEqual(['name:res1_trail3']))
      first.unmount()

      renderPage()
      expect(await filterButton('5 of 6 selected')).toBeInTheDocument()
      await waitFor(() => expect(lastQuery()?.strategies).not.toContain('name:res1_trail3'))
    },
    MENU_BUDGET
  )

  it('shows a strategy that appears later', async () => {
    server.preferences.pnl_hidden = ['name:res1_1330']
    server.strategies = [...server.strategies, { key: 'name:new_one', name: 'new_one' }]
    renderPage()
    expect(await filterButton('6 of 7 selected')).toBeInTheDocument()
    await waitFor(() => expect(lastQuery()?.strategies).toContain('name:new_one'))
  })

  it.each([
    ['the Runs', () => vi.mocked(listRuns).mockReturnValueOnce(new Promise(() => {}))],
    [
      'the saved choices',
      () => vi.mocked(getPagePreferences).mockReturnValueOnce(new Promise(() => {})),
    ],
    [
      'the strategies outside Runs',
      () => vi.mocked(getDashboard).mockReturnValueOnce(new Promise(() => {})),
    ],
  ])('states no selection until it knows every line it can list: %s never arrive', async (_, never) => {
    never()
    renderPage()
    // The other two lists arrive; the filter must still not state a selection.
    await waitFor(() => expect(listRuns).toHaveBeenCalled())
    await waitFor(() => expect(getPagePreferences).toHaveBeenCalled())
    await waitFor(() => expect(getDashboard).toHaveBeenCalled())
    await act(() => new Promise((resolve) => setTimeout(resolve, 200)))
    expect(screen.getByRole('button', { name: 'Loading...' })).toBeDisabled()
    expect(screen.queryByRole('button', { name: /selected$/ })).not.toBeInTheDocument()
    expect(getPnl).not.toHaveBeenCalled()
  })

  it(
    'takes no second choice while the first is being saved, so neither is lost',
    async () => {
      const user = userEvent.setup({ delay: null })
      let finish: () => void = () => {}
      vi.mocked(setPagePreferences).mockImplementationOnce(
        (change) =>
          new Promise((resolve) => {
            finish = () => {
              server.preferences = { ...server.preferences, ...change }
              resolve({ ...server.preferences })
            }
          })
      )
      renderPage()
      await openFilter(user)
      await user.click(screen.getByRole('menuitemcheckbox', { name: 'res1_1330' }))
      const second = screen.getByRole('menuitemcheckbox', { name: 'res1_trail3' })
      expect(second).toHaveAttribute('aria-disabled', 'true')
      await user.click(second)
      expect(setPagePreferences).toHaveBeenCalledTimes(1)

      await act(async () => finish())
      await waitFor(() =>
        expect(screen.getByRole('menuitemcheckbox', { name: 'res1_trail3' })).not.toHaveAttribute(
          'aria-disabled'
        )
      )
      await user.click(screen.getByRole('menuitemcheckbox', { name: 'res1_trail3' }))
      // Built on the saved first choice, so the server ends with both.
      await waitFor(() =>
        expect(server.preferences.pnl_hidden).toEqual(['name:res1_1330', 'name:res1_trail3'])
      )
    },
    MENU_BUDGET
  )

  it(
    'keeps the strategy chosen within a Run when another line is ticked or unticked',
    async () => {
      const user = userEvent.setup({ delay: null })
      server.preferences.pnl_hidden = ['run:2']
      renderPage()
      const picker = await screen.findByRole(
        'combobox',
        { name: 'Strategy within the Run' },
        { timeout: 10_000 }
      )
      fireEvent.change(picker, { target: { value: 's1' } })
      await waitFor(() => expect(lastQuery()?.members).toEqual([[1, 's1']]))

      await openFilter(user)
      await user.click(screen.getByRole('menuitemcheckbox', { name: 'Main Sandbox account' }))
      await waitFor(() => expect(lastQuery()?.main).toBe(false))
      expect(lastQuery()?.members).toEqual([[1, 's1']])
      await user.keyboard('{Escape}')
      expect(screen.getByRole('combobox', { name: 'Strategy within the Run' })).toHaveValue('s1')
    },
    MENU_BUDGET
  )

  it('turns itself off when the saved choices cannot be read, rather than overwrite them', async () => {
    vi.mocked(getPagePreferences).mockRejectedValueOnce(new Error('down'))
    renderPage()
    expect(
      await screen.findByText(/Your saved choices could not be read/, {}, { timeout: 10_000 })
    ).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'All 6 selected' })).toBeDisabled()
    expect(screen.queryByRole('button', { name: 'Show all' })).not.toBeInTheDocument()
    expect(setPagePreferences).not.toHaveBeenCalled()
  })

  it('says which list could not be read, rather than list only part of the lines', async () => {
    vi.mocked(listRuns).mockRejectedValueOnce(new Error('down'))
    renderPage()
    expect(
      await screen.findByText(/Your Runs could not be read just now/, {}, { timeout: 10_000 })
    ).toBeInTheDocument()
  })

  it(
    'shows the refusal the server gives, word for word',
    async () => {
      const user = userEvent.setup({ delay: null })
      vi.mocked(setPagePreferences).mockRejectedValueOnce({
        response: { data: { message: 'Too many lines are hidden to keep.' } },
      })
      renderPage()
      await openFilter(user)
      await user.click(screen.getByRole('menuitemcheckbox', { name: 'res1' }))
      await user.keyboard('{Escape}')
      expect(await screen.findByRole('alert')).toHaveTextContent(
        'Too many lines are hidden to keep.'
      )
    },
    MENU_BUDGET
  )

  it('states the selection on its button', () => {
    expect(filterLabel(3, 3)).toBe('All 3 selected')
    expect(filterLabel(2, 3)).toBe('2 of 3 selected')
    expect(filterLabel(0, 3)).toBe('None selected')
  })
})

describe('hiding the P&L page', () => {
  it(
    'takes it off the tabs, says how to bring it back, and stays hidden after a reload',
    async () => {
      const user = userEvent.setup({ delay: null })
      const first = renderPage()
      await user.click(await screen.findByRole('button', { name: 'Hide this page' }))
      expect(await screen.findByText('The P&L page is hidden')).toBeInTheDocument()
      expect(lastSaved()).toEqual({ pnl_page_hidden: true })
      const nav = screen.getByRole('navigation', { name: 'Runs' })
      expect(within(nav).queryByRole('link', { name: 'P&L calendar' })).not.toBeInTheDocument()
      expect(screen.queryByText('Net, after charges')).not.toBeInTheDocument()
      first.unmount()

      renderPage()
      expect(await screen.findByText('The P&L page is hidden')).toBeInTheDocument()
      // On the hidden page no tab claims to be the page shown.
      expect(
        within(screen.getByRole('navigation', { name: 'Runs' }))
          .getAllByRole('link')
          .filter((link) => link.hasAttribute('aria-current'))
      ).toEqual([])
      await user.click(screen.getByRole('switch', { name: 'Show the P&L page' }))
      expect(await filterButton('All 6 selected')).toBeInTheDocument()
      expect(
        within(screen.getByRole('navigation', { name: 'Runs' })).getByRole('link', {
          name: 'P&L calendar',
        })
      ).toBeInTheDocument()
    },
    MENU_BUDGET
  )
})

describe('the hidden P&L page', () => {
  it('says so when bringing the page back could not be saved', async () => {
    const user = userEvent.setup({ delay: null })
    server.preferences.pnl_page_hidden = true
    vi.mocked(setPagePreferences).mockRejectedValueOnce(new Error('down'))
    renderPage()
    await user.click(await screen.findByRole('switch', { name: 'Show the P&L page' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Your choice could not be saved just now. Try again.'
    )
  })
})

describe('the P&L helpers', () => {
  it('heads the CSV with the account column', () => {
    const csv = toCsv([])
    expect(csv.split('\n')[0]).toBe(
      'Day,Of,Opened with,Moved at the open,Gross,Charges,Net,Account,Trades'
    )
  })

  it('quotes a name with a comma in the CSV', () => {
    const csv = toCsv(dayRows([series('run:1', 'Alpha, isolated', [['2026-10-14', 10]])]))
    expect(csv.split('\n')[1]).toBe('2026-10-14,"Alpha, isolated",500000,0,30,20,10,10,2')
  })

  it('windows end today', () => {
    const today = new Date(2026, 9, 15) // a Thursday
    expect(windowOf('week', today)).toEqual({ from: '2026-10-12', to: '2026-10-15' })
    expect(windowOf('month', today)).toEqual({ from: '2026-10-01', to: '2026-10-15' })
    expect(windowOf('all', today)).toEqual({})
  })
})
