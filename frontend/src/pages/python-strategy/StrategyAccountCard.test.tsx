import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { pythonStrategyApi } from '@/api/python-strategy'
import type { PythonStrategy } from '@/types/python-strategy'
import { showToast } from '@/utils/toast'
import { StrategyAccountCard } from './StrategyAccountCard'

vi.mock('@/api/python-strategy', () => ({
  pythonStrategyApi: { bindAccount: vi.fn(), fundAccount: vi.fn(), closeAccount: vi.fn() },
}))

// Toasts render nothing here, as when the Python Strategy alert category is off:
// a refusal must still be read on the card itself.
vi.mock('@/utils/toast', () => ({
  showToast: { success: vi.fn(), error: vi.fn(), warning: vi.fn(), info: vi.fn() },
}))

const refused = (message: string) => ({ response: { data: { message } } })

function strategy(overrides: Partial<PythonStrategy>): PythonStrategy {
  return {
    id: 'alpha',
    name: 'Alpha',
    file_name: 'alpha.py',
    exchange: 'NSE',
    mode: 'live',
    symbol_list: null,
    capital: 500000,
    account: null,
    status: 'stopped',
    process_id: null,
    last_started: null,
    last_stopped: null,
    error_message: null,
    is_scheduled: false,
    schedule_start_time: null,
    schedule_stop_time: null,
    schedule_days: [],
    created_at: '',
    updated_at: '',
    ...overrides,
  }
}

const ACCOUNT = {
  token: '0123abcd',
  label: 'alpha_a_1510',
  status: 'active' as const,
  starting_capital: 500000,
  equity: 500000,
}

describe('StrategyAccountCard', () => {
  it('opens an account of its own with the name and capital given', async () => {
    vi.mocked(pythonStrategyApi.bindAccount).mockResolvedValueOnce(ACCOUNT)
    const onChanged = vi.fn()
    render(<StrategyAccountCard strategy={strategy({})} onChanged={onChanged} />)

    expect(screen.getByText(/It trades the main Sandbox/)).toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'alpha_a_1510' } })
    fireEvent.click(screen.getByRole('button', { name: 'Open account' }))

    await waitFor(() => expect(onChanged).toHaveBeenCalledWith(ACCOUNT))
    expect(pythonStrategyApi.bindAccount).toHaveBeenCalledWith(
      'alpha',
      'alpha_a_1510',
      500000,
      true
    )
  })

  it('suggests a name from the strategy and opens uncharged when Charge fills is cleared', async () => {
    vi.mocked(pythonStrategyApi.bindAccount).mockResolvedValueOnce({ ...ACCOUNT, charges: false })
    render(
      <StrategyAccountCard strategy={strategy({ name: 'Res-1 Adapter' })} onChanged={vi.fn()} />
    )

    expect(screen.getByLabelText('Name')).toHaveValue('res_1_adapter')
    expect(screen.getByRole('checkbox', { name: 'Charge fills' })).toBeChecked()
    fireEvent.click(screen.getByRole('checkbox', { name: 'Charge fills' }))
    fireEvent.click(screen.getByRole('button', { name: 'Open account' }))

    await waitFor(() =>
      expect(pythonStrategyApi.bindAccount).toHaveBeenLastCalledWith(
        'alpha',
        'res_1_adapter',
        500000,
        false
      )
    )
  })

  it('shows its account and moves money in and out of it', async () => {
    vi.mocked(pythonStrategyApi.fundAccount).mockResolvedValueOnce({ ...ACCOUNT, equity: 400000 })
    const onChanged = vi.fn()
    render(<StrategyAccountCard strategy={strategy({ account: ACCOUNT })} onChanged={onChanged} />)

    expect(screen.getByText('alpha_a_1510')).toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('Amount'), { target: { value: '100000' } })
    fireEvent.click(screen.getByRole('button', { name: 'Take money out' }))

    await waitFor(() => expect(onChanged).toHaveBeenCalledWith({ ...ACCOUNT, equity: 400000 }))
    expect(pythonStrategyApi.fundAccount).toHaveBeenCalledWith('alpha', -100000)
  })

  it('cannot be changed while the strategy runs', () => {
    render(
      <StrategyAccountCard
        strategy={strategy({ account: ACCOUNT, status: 'running' })}
        onChanged={vi.fn()}
      />
    )
    expect(screen.getByLabelText('Amount')).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Close account' })).toBeDisabled()
    expect(screen.getByText('Stop the strategy to change this.')).toBeInTheDocument()
  })

  describe('shows a refusal on the card, with toasts off', () => {
    it('when an open is refused', async () => {
      vi.mocked(pythonStrategyApi.bindAccount).mockRejectedValueOnce(
        refused('An account named alpha already exists.')
      )
      render(<StrategyAccountCard strategy={strategy({})} onChanged={vi.fn()} />)

      fireEvent.click(screen.getByRole('button', { name: 'Open account' }))

      expect(await screen.findByRole('alert')).toHaveTextContent(
        'An account named alpha already exists.'
      )
      // The toast is still sent: with its category on, it shows too.
      expect(showToast.error).toHaveBeenCalledWith(
        'An account named alpha already exists.',
        'pythonStrategy'
      )
      expect(screen.getByLabelText('Capital')).toHaveAttribute(
        'aria-describedby',
        'account-card-problem'
      )
      // The name keeps its own hint and gains the refusal.
      expect(screen.getByLabelText('Name')).toHaveAttribute(
        'aria-describedby',
        'account-label-hint account-card-problem'
      )
    })

    it('and clears it when the strategy starts', async () => {
      vi.mocked(pythonStrategyApi.bindAccount).mockRejectedValueOnce(
        refused('Sandbox accounts are turned off.')
      )
      const { rerender } = render(
        <StrategyAccountCard strategy={strategy({})} onChanged={vi.fn()} />
      )
      fireEvent.click(screen.getByRole('button', { name: 'Open account' }))
      expect(await screen.findByRole('alert')).toBeInTheDocument()

      rerender(
        <StrategyAccountCard strategy={strategy({ status: 'running' })} onChanged={vi.fn()} />
      )
      expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    })

    it('when adding or taking out money is refused', async () => {
      vi.mocked(pythonStrategyApi.fundAccount)
        .mockRejectedValueOnce(refused('Only 1,00,000 is free to take out.'))
        .mockRejectedValueOnce(refused('Sandbox accounts are turned off.'))
      render(<StrategyAccountCard strategy={strategy({ account: ACCOUNT })} onChanged={vi.fn()} />)
      fireEvent.change(screen.getByLabelText('Amount'), { target: { value: '200000' } })

      fireEvent.click(screen.getByRole('button', { name: 'Take money out' }))
      expect(await screen.findByRole('alert')).toHaveTextContent(
        'Only 1,00,000 is free to take out.'
      )

      fireEvent.click(screen.getByRole('button', { name: 'Add money' }))
      await waitFor(() =>
        expect(screen.getByRole('alert')).toHaveTextContent('Sandbox accounts are turned off.')
      )
    })

    it('when a close is refused', async () => {
      vi.mocked(pythonStrategyApi.closeAccount).mockRejectedValueOnce(
        refused('It still holds a position. Close it first.')
      )
      render(<StrategyAccountCard strategy={strategy({ account: ACCOUNT })} onChanged={vi.fn()} />)

      fireEvent.click(screen.getByRole('button', { name: 'Close account' }))
      const confirm = await screen.findAllByRole('button', { name: 'Close account' })
      fireEvent.click(confirm[confirm.length - 1])

      expect(await screen.findByRole('alert')).toHaveTextContent(
        'It still holds a position. Close it first.'
      )
    })

    it('and clears it when the next attempt starts', async () => {
      vi.mocked(pythonStrategyApi.fundAccount)
        .mockRejectedValueOnce(refused('Sandbox accounts are turned off.'))
        .mockResolvedValueOnce({ ...ACCOUNT, equity: 600000 })
      render(<StrategyAccountCard strategy={strategy({ account: ACCOUNT })} onChanged={vi.fn()} />)
      fireEvent.change(screen.getByLabelText('Amount'), { target: { value: '100000' } })

      fireEvent.click(screen.getByRole('button', { name: 'Add money' }))
      expect(await screen.findByRole('alert')).toBeInTheDocument()

      fireEvent.click(screen.getByRole('button', { name: 'Add money' }))
      await waitFor(() => expect(screen.queryByRole('alert')).not.toBeInTheDocument())
    })
  })
})
