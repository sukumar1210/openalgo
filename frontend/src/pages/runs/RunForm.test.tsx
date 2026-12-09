import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { actOnRun, createRun } from '@/api/runs'
import RunForm, { dayTwo } from './RunForm'

vi.mock('@/api/python-strategy', () => ({
  pythonStrategyApi: {
    getStrategies: vi.fn(async () => [
      {
        id: 'alpha',
        name: 'Alpha A',
        exchange: 'NSE',
        schedule_start_time: '09:16',
        schedule_stop_time: '15:10',
        symbol_list: { id: 'l', name: 'Nifty', count: 49 },
      },
      {
        id: 'res',
        name: 'RES-1',
        exchange: 'NSE',
        schedule_start_time: '09:20',
        schedule_stop_time: null,
        symbol_list: null,
      },
      {
        id: 'gold',
        name: 'Gold',
        exchange: 'MCX',
        schedule_start_time: '09:00',
        schedule_stop_time: null,
        symbol_list: null,
      },
      {
        id: 'early',
        name: 'Early bird',
        exchange: 'NSE',
        schedule_start_time: '09:00',
        schedule_stop_time: '16:00',
        schedule_days: ['mon', 'tue', 'wed', 'thu', 'fri', 'sat'],
        symbol_list: null,
      },
    ]),
  },
}))

vi.mock('@/api/runs', async (original) => ({
  ...(await original<typeof import('@/api/runs')>()),
  getAccounts: vi.fn(async () => ({
    main: { label: 'Main Sandbox account', starting_capital: 500000, equity: 500000 },
    accounts: [],
  })),
  createRun: vi.fn(async () => ({ id: 7 })),
  actOnRun: vi.fn(async () => ({ id: 7 })),
  getFormOptions: vi.fn(async () => ({
    setting_names: ['ALGO_PAPER_RUN', 'ALGO_SHADOW'],
    launchers: ['res'],
  })),
}))

function renderForm() {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter initialEntries={['/runs/new']}>
        <Routes>
          <Route path="/runs/new" element={<RunForm />} />
          <Route path="/runs/:runId" element={<p>The Run's page</p>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  )
}

/** Two copied members: the Run as it traded before direct Runs. */
async function twoMembers() {
  renderForm()
  await waitFor(() => expect(screen.getByLabelText('Capital')).toHaveValue(500000))
  fireEvent.click(screen.getByRole('radio', { name: /^Copied/ }))
  fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Trial' } })
  fireEvent.click(screen.getByRole('button', { name: 'Add a strategy' }))
  fireEvent.click(screen.getByRole('button', { name: 'Add a strategy' }))
  fireEvent.change(screen.getByLabelText('Allocation 1'), { target: { value: '300000' } })
  fireEvent.change(screen.getByLabelText('Allocation kind 2'), { target: { value: 'percent' } })
  fireEvent.change(screen.getByLabelText('Allocation 2'), { target: { value: '40' } })
}

afterEach(() => vi.clearAllMocks())

// The whole form renders and changes field by field: give it room beside other files.
describe('RunForm', { timeout: 15_000 }, () => {
  it('adds up the allocations and shows day two by every policy', async () => {
    await twoMembers()
    expect(screen.getByLabelText('Strategy 1')).toHaveValue('alpha')
    expect(screen.getByLabelText('Strategy 2')).toHaveValue('res')
    expect(screen.getByText(/of ₹5,00,000.00 · 100%/)).toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('Day one result 1'), { target: { value: '10000' } })
    fireEvent.change(screen.getByLabelText('Day one result 2'), { target: { value: '-20000' } })
    const own = screen.getByRole('row', { name: /Own result \(chosen\)/ })
    expect(
      within(own)
        .getAllByRole('cell')
        .map((c) => c.textContent)
    ).toEqual(['Own result (chosen)', '₹3,10,000.00', '₹1,80,000.00'])
    const pooled = screen.getByRole('row', { name: /Pooled/ })
    expect(
      within(pooled)
        .getAllByRole('cell')
        .slice(1)
        .map((c) => c.textContent)
    ).toEqual(['₹2,94,000.00', '₹1,96,000.00'])
  })

  it('cannot choose a strategy a Run does not take, and says why', async () => {
    renderForm()
    fireEvent.click(await screen.findByRole('button', { name: 'Add a strategy' }))
    const gold = await screen.findByRole('option', { name: /Gold/ })
    expect(gold).toBeDisabled()
    expect(gold).toHaveTextContent('Runs take NSE and BSE strategies for now')
  })

  it('a shared Run cannot keep each strategy its own result', async () => {
    renderForm()
    fireEvent.click(await screen.findByRole('radio', { name: /^Copied/ }))
    fireEvent.click(await screen.findByRole('radio', { name: /^Shared/ }))
    expect(screen.getByRole('radio', { name: /^Own result/ })).toBeDisabled()
    expect(screen.getByRole('radio', { name: /^Pooled/ })).toBeChecked()
  })

  it('saves the definition and starts it', async () => {
    await twoMembers()
    fireEvent.click(screen.getByRole('button', { name: 'Save and start' }))
    expect(await screen.findByText("The Run's page")).toBeInTheDocument()
    expect(vi.mocked(createRun).mock.calls[0][0]).toEqual({
      name: 'Trial',
      capital: 500000,
      mode: 'isolated',
      policy: 'own',
      limit: 'capital',
      loss_limit_pct: null,
      execution: 'copy',
      members: [
        {
          script_id: 'alpha',
          label: undefined,
          allocation_kind: 'fixed',
          allocation_value: 300000,
          sizing: 'platform',
        },
        {
          script_id: 'res',
          label: undefined,
          allocation_kind: 'percent',
          allocation_value: 40,
          sizing: 'platform',
        },
      ],
    })
    expect(actOnRun).toHaveBeenCalledWith(7, 'start')
  })
})

describe('RunForm, direct', { timeout: 15_000 }, () => {
  async function direct(name = 'res1') {
    renderForm()
    await waitFor(() => expect(screen.getByLabelText('Capital')).toHaveValue(500000))
    await waitFor(() => expect(screen.getByRole('radio', { name: /^Direct/ })).toBeChecked())
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: name } })
  }
  const addStrategy = () => fireEvent.click(screen.getByRole('button', { name: 'Add a strategy' }))

  it('is the default, and hides what a direct Run does not use', async () => {
    await direct()
    addStrategy()
    expect(screen.queryByRole('radio', { name: /^Own result/ })).not.toBeInTheDocument()
    expect(screen.queryByRole('radio', { name: /^A fixed amount/ })).not.toBeInTheDocument()
    expect(screen.queryByLabelText('Sized by 1')).not.toBeInTheDocument()
    expect(screen.queryByText('Day one')).not.toBeInTheDocument()
    expect(screen.getByLabelText('Start 1')).toBeInTheDocument()
    expect(screen.getByLabelText('Allocation 1')).toBeInTheDocument()
  })

  it('a Shared direct Run hides allocation and warns of the one margin', async () => {
    await direct()
    fireEvent.click(screen.getByRole('radio', { name: /^Shared/ }))
    addStrategy()
    expect(screen.queryByLabelText('Allocation 1')).not.toBeInTheDocument()
    expect(
      screen.getByText(/every strategy is given the whole Run's value as its capital/)
    ).toBeInTheDocument()
  })

  it('prefills each member: the Run name first, a launcher its ledger, the session kept', async () => {
    await direct('res1')
    addStrategy() // Alpha A, the first usable: 09:16 to 15:10
    fireEvent.change(screen.getByLabelText('Strategy 1'), { target: { value: 'res' } })
    addStrategy()
    fireEvent.change(screen.getByLabelText('Strategy 2'), { target: { value: 'early' } })

    expect(screen.getByLabelText('Label 1')).toHaveValue('res1')
    expect(screen.getByLabelText('Label 2')).toHaveValue('Early bird')
    expect(screen.getByLabelText('Start 2')).toHaveValue('09:15') // 09:00, inside the session
    expect(screen.getByLabelText('Stop 2')).toHaveValue('15:30') // 16:00, inside the session
    const days = within(screen.getByRole('group', { name: 'Days 2' }))
    expect(days.getAllByRole('checkbox')).toHaveLength(5) // Monday to Friday only
    expect(days.getAllByRole('checkbox').every((box) => (box as HTMLInputElement).checked)).toBe(
      true
    )
    expect(
      screen.getByLabelText('ALGO_PAPER_RUN', { selector: '#env-0-ALGO_PAPER_RUN' })
    ).toHaveValue('res1') // RES-1 is a launcher
    expect(
      screen.getByLabelText('ALGO_PAPER_RUN', { selector: '#env-1-ALGO_PAPER_RUN' })
    ).toHaveValue('') // a plain script has no ledger
  })

  it("refuses a start before 09:15 itself, with the server's sentence", async () => {
    await direct()
    addStrategy()
    fireEvent.change(screen.getByLabelText('Start 1'), { target: { value: '09:10' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save as draft' }))
    expect(
      await screen.findByText(
        "Start res1 at 09:15 or later. A Run's strategies trade from the session's open at 09:15, after the Run has opened for the day."
      )
    ).toBeInTheDocument()
    expect(createRun).not.toHaveBeenCalled()
  })

  it('shows a refusal from the server in its error line', async () => {
    vi.mocked(createRun).mockRejectedValueOnce({
      response: {
        data: { message: 'Two strategies in this Run are named A. Give each its own name.' },
      },
    })
    await direct()
    addStrategy()
    fireEvent.click(screen.getByRole('button', { name: 'Save as draft' }))
    expect(
      await screen.findByText('Two strategies in this Run are named A. Give each its own name.')
    ).toBeInTheDocument()
  })

  it('saves its schedule and settings, and no sizing', async () => {
    await direct('res1')
    addStrategy()
    fireEvent.change(screen.getByLabelText('Strategy 1'), { target: { value: 'res' } })
    fireEvent.change(screen.getByLabelText('Allocation 1'), { target: { value: '500000' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save as draft' }))
    expect(await screen.findByText("The Run's page")).toBeInTheDocument()
    const sent = vi.mocked(createRun).mock.calls[0][0]
    expect(sent.execution).toBe('direct')
    expect(sent.members).toEqual([
      {
        script_id: 'res',
        label: 'res1',
        allocation_kind: 'fixed',
        allocation_value: 500000,
        schedule: { start: '09:20', stop: '15:30', days: ['mon', 'tue', 'wed', 'thu', 'fri'] },
        env: { ALGO_PAPER_RUN: 'res1' },
      },
    ])
  })
})

describe('dayTwo', () => {
  it('opens day two as portfolio/run_capital.day_open does', () => {
    // The worked example in docs/design/63-runs.
    expect(dayTwo([300000, 200000], [10000, -20000])).toEqual({
      reset: [300000, 200000],
      own: [310000, 180000],
      pooled: [294000, 196000],
    })
  })
})
