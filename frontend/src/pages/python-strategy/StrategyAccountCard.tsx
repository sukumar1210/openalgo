// pages/python-strategy/StrategyAccountCard.tsx
// A strategy's Sandbox account of its own. Strategy accounts are retired: a Run
// gives a strategy capital of its own, so an unbound strategy is pointed at the
// Run form, and a strategy still bound keeps adding money, taking it out and
// closing its account until it is closed. Everything changes only while stopped.

import { useEffect, useState } from 'react'
import { Link } from 'react-router'
import { pythonStrategyApi } from '@/api/python-strategy'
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
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { makeFormatCurrency } from '@/lib/utils'
import type { PythonStrategy, StrategyAccount } from '@/types/python-strategy'
import { showToast } from '@/utils/toast'

const money = makeFormatCurrency()

function refusal(e: unknown, fallback: string): string {
  return (e as { response?: { data?: { message?: string } } }).response?.data?.message || fallback
}

export function StrategyAccountCard({
  strategy,
  onChanged,
  showRunLink = false,
}: {
  strategy: Pick<PythonStrategy, 'id' | 'name' | 'status' | 'account'>
  onChanged: (account: StrategyAccount | null) => void
  /** Link to the strategy's run page (off where the card is already on it). */
  showRunLink?: boolean
}) {
  const [amount, setAmount] = useState('')
  const [busy, setBusy] = useState(false)
  // The last refusal, shown on the card: a toast in the Python Strategy category
  // is dropped when that category is turned off, and the refusal with it.
  const [problem, setProblem] = useState<string | null>(null)
  // A refusal belongs to the state it was refused in: a start, a stop or a new
  // account makes it stale.
  useEffect(() => setProblem(null), [strategy.status, strategy.account?.token])
  const running = strategy.status === 'running'
  const account = strategy.account?.status === 'active' ? strategy.account : null

  const act = async (work: () => Promise<void>) => {
    try {
      setProblem(null)
      setBusy(true)
      await work()
    } finally {
      setBusy(false)
    }
  }

  const failed = (e: unknown, fallback: string) => {
    const message = refusal(e, fallback)
    setProblem(message)
    showToast.error(message, 'pythonStrategy')
  }

  const fund = (sign: 1 | -1) =>
    act(async () => {
      try {
        const updated = await pythonStrategyApi.fundAccount(strategy.id, sign * Number(amount))
        onChanged(updated)
        setAmount('')
      } catch (e) {
        failed(e, 'Could not move the money. Try again.')
      }
    })

  const close = () =>
    act(async () => {
      try {
        await pythonStrategyApi.closeAccount(strategy.id)
        onChanged(null)
        showToast.success('Account closed. It trades the main Sandbox again.', 'pythonStrategy')
      } catch (e) {
        failed(e, 'Could not close the account. Try again.')
      }
    })

  // Bound, but the account list cannot say to what (accounts turned off, or no owner
  // recorded). Nothing is offered: opening another or closing would lose track of it.
  if (strategy.account?.status === 'unavailable') {
    return (
      <Card>
        <CardHeader>
          <CardTitle>Sandbox account</CardTitle>
          <CardDescription>{strategy.account.message}</CardDescription>
        </CardHeader>
      </Card>
    )
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Sandbox account</CardTitle>
        <CardDescription>
          {running
            ? 'Stop the strategy to change this.'
            : account
              ? 'It trades only this account: its own money, positions and daily loss limit.'
              : 'It trades the main Sandbox.'}
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        {account ? (
          <>
            <p className="text-sm">
              <span className="font-medium">{account.label}</span>
              {account.equity != null && <> is worth {money(account.equity)}</>}
              {account.starting_capital != null && (
                <span className="text-muted-foreground">
                  {' '}
                  (opened with {money(account.starting_capital)}
                  {account.charges === false ? ', fills not charged' : ''})
                </span>
              )}
            </p>
            {showRunLink && (
              <Link
                to={`/runs/strategy/${encodeURIComponent(strategy.id)}`}
                className="text-sm font-medium text-primary hover:underline"
              >
                Open its run page: positions, orders, trades and P&L
              </Link>
            )}
            <div className="flex items-end gap-2">
              <div className="space-y-2">
                <Label htmlFor="account-amount">Amount</Label>
                <Input
                  id="account-amount"
                  aria-describedby={problem ? 'account-card-problem' : undefined}
                  type="number"
                  min={1}
                  step={1000}
                  value={amount}
                  disabled={running || busy}
                  onChange={(e) => setAmount(e.target.value)}
                />
              </div>
              <Button
                variant="outline"
                disabled={running || busy || !(Number(amount) > 0)}
                onClick={() => fund(1)}
              >
                Add money
              </Button>
              <Button
                variant="outline"
                disabled={running || busy || !(Number(amount) > 0)}
                onClick={() => fund(-1)}
              >
                Take money out
              </Button>
            </div>
            <AlertDialog>
              <AlertDialogTrigger asChild>
                <Button variant="destructive" disabled={running || busy}>
                  Close account
                </Button>
              </AlertDialogTrigger>
              <AlertDialogContent>
                <AlertDialogHeader>
                  <AlertDialogTitle>Close {account.label}?</AlertDialogTitle>
                  <AlertDialogDescription>
                    Only an account holding no position, resting order or GTT can be closed. The
                    strategy stays in Sandbox mode and trades the main Sandbox from its next run.
                  </AlertDialogDescription>
                </AlertDialogHeader>
                <AlertDialogFooter>
                  <AlertDialogCancel>Keep it</AlertDialogCancel>
                  <AlertDialogAction onClick={close}>Close account</AlertDialogAction>
                </AlertDialogFooter>
              </AlertDialogContent>
            </AlertDialog>
          </>
        ) : (
          <div className="space-y-2 text-sm">
            <p>To trade this strategy with capital of its own, add it to a Run.</p>
            <Button asChild variant="outline" size="sm">
              <Link to="/runs/new">Add to a Run</Link>
            </Button>
          </div>
        )}
        {problem && (
          <p id="account-card-problem" role="alert" className="text-sm text-destructive">
            {problem}
          </p>
        )}
      </CardContent>
    </Card>
  )
}
