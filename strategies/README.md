# Python Strategy Management System

## Overview
A complete web-based strategy hosting and scheduling system for OpenAlgo, accessible at `/python`.

## Features
- **Upload & Manage**: Upload Python strategy scripts through web interface
- **Start/Stop**: Control strategy execution with one click
- **Schedule**: Set automatic start/stop times with day selection
- **Exchange-aware calendar**: Each strategy is tagged with an exchange (NSE / BSE / NFO / BFO / MCX / BCD / CDS / CRYPTO) and the host gates start/stop using that exchange's holiday calendar — an MCX strategy keeps running on an NSE/BSE holiday during the MCX session, a CRYPTO strategy ignores all holidays, and SPECIAL_SESSION rows (Muhurat, DR-drill) override weekend rejects
- **Process Isolation**: Each strategy runs in its own process
- **Real-time Monitoring**: View logs and strategy status
- **Parameter Configuration**: Pass custom parameters to strategies

## Installation

1. Install required packages:
```bash
pip install apscheduler psutil
```

2. The system is already integrated into OpenAlgo. Access it at:
```
http://localhost:5000/python
```

## Usage

### 1. Upload a Strategy
- Click "Add Strategy" button
- Provide a name for your strategy
- Select your Python script file
- **Pick the exchange** the strategy trades on (NSE / BSE / NFO / BFO / MCX / BCD / CDS / CRYPTO). This drives which calendar the host uses to gate scheduled start/stop. Pick CRYPTO for 24/7 strategies — the host will skip all holiday checks and pre-fill the schedule to all 7 days
- Add any parameters (will be available as environment variables)
- Click "Upload Strategy"

### 2. Start/Stop Strategy
- Click "Start" to run the strategy immediately
- Click "Stop" to terminate a running strategy
- Process ID (PID) is shown for running strategies

### 3. Schedule Strategy
- Click "Schedule" button on any strategy
- Change exchange if needed (drives the holiday calendar)
- Set start time (required)
- Set stop time (optional - leave empty to run indefinitely)
- Select days to run (defaults to weekdays for equity exchanges, all 7 days for CRYPTO)
- Click "Schedule" to save

The effective trading window is the **intersection** of:
1. Your `start..stop` time, and
2. The exchange's session for that specific date (from the market calendar DB).

So a 09:15-23:55 schedule on an MCX strategy on 14-Apr-2026 will only fire 17:00-23:55 (the partial holiday window the calendar publishes for that date), not 09:15. This is by design — you don't have to redo the schedule for every partial holiday.

### Sandbox or Live: where its orders go

Each strategy has a mode, set on its Schedule tab under **Where its orders go**:

- **Live** (the default, and what every strategy did before modes existed): its
  orders follow Analyzer mode. With Analyzer mode on, the whole platform is in
  the Sandbox, this strategy included; with it off, orders reach your broker.
  Analyzer mode stays the platform's master switch.
- **Sandbox**: every order goes to the Sandbox, whether Analyzer mode is on or
  off. Its positions, order book and funds are the Sandbox's too.

The mode is handed to the run when it starts, so it only changes while the
strategy is stopped. Leaving Sandbox mode is refused while the strategy still
holds a Sandbox position (its exits would otherwise reach your broker and
open real positions). Entering it asks you to close any position it holds at
your broker first, because from the Sandbox its orders can no longer reach it.

How it is enforced: in Sandbox mode the host hands the script a **Sandbox key**
in `OPENALGO_API_KEY` instead of your API key, and every request carrying it
is answered as if Analyzer mode were on. It also cannot switch Analyzer mode,
and its orders are never parked for approval in semi-automatic order mode. A
script that ignores `OPENALGO_API_KEY` and uses your real key some other way
escapes this; the host refuses to start a Sandbox-mode script whose file
contains your API key, which is the usual way that happens.

### Its own Sandbox account

In Sandbox mode a strategy trades the main Sandbox, where two strategies that
hold the same stock share one position: one's exit halves what the other
believes it holds. Give it an account of its own, under **Sandbox account** on
its Schedule tab, with a name and a capital:

- Its orders, positions, funds, the 15:15 MIS square-off and the Sandbox's
  daily loss limit (the same percentage, of this account's own capital) are its
  own. Nothing it does reaches the main Sandbox or another account.
- It is handed the account's key in `OPENALGO_API_KEY`, so its order book,
  positions and order status calls read only its own account, and the
  account's worth in `OPENALGO_STRATEGY_CAPITAL`.
- Opening an account sets the strategy to Sandbox mode. It cannot be switched
  to Live, or deleted, while the account is open.
- An account can be opened only while the strategy holds nothing in the main
  Sandbox: no position and no open order. Close or cancel them first, because
  once it trades its own account it no longer sees them.
- Its orders, positions and trades leave the Sandbox pages, which show the
  main Sandbox, and its strategy P&L page goes empty. Its run page (**Runs** in
  the top bar, then its row) shows its money gross, charged and net, its
  positions, today's orders and trades, its trade history, its days and every
  deposit or withdrawal. The Strategy Dashboard counts its trades too.
- Money can be added or taken out (only what is free), and the account can be
  closed once it holds no position, resting order or GTT. The strategy then
  trades the main Sandbox again from its next run.
- All of it changes only while the strategy is stopped. **Runs** lists every
  strategy with an account of its own, one row each.
- Fills are charged unless **Charge fills** is cleared when the account is
  opened. Uncharged, a run's net compares with the main Sandbox's history,
  which is never charged. The choice is fixed once the account opens.

Needs `SANDBOX_ACCOUNTS_ENABLED=true` in `.env`.

### Its own settings

Two copies of one script often differ only in a setting, such as an exit
time. `.env` is shared by every strategy, so a strategy with its own Sandbox
account can set these under **Settings** on the Schedule tab instead: each is
handed to that strategy's runs, and only its runs, as an environment variable.
There are exactly five, the per-run settings algo-trading's runtime reads:
`ALGO_PAPER_MODEL`, `ALGO_PAPER_RUN`, `ALGO_PAPER_EXIT_TIME`,
`ALGO_PAPER_DISASTER_STOP_PCT` and `ALGO_SHADOW`. Any other name is refused,
because other `ALGO_` names, such as the one that skips the real-money
confirmation, must stay a deliberate choice in `.env`. Each value is one line
of at most 256 characters; leave a setting out rather than empty.

A strategy with a saved setting outside those five, or with settings but no
account of its own, is not started: nothing is dropped silently. Its Settings
card then offers to clear them. Closing its account, or opening a new one after
the old was closed elsewhere, clears its settings.

A setting left empty falls back to `.env`, so a value there reaches every run
that does not set its own. Set `ALGO_SHADOW` on each run rather than relying on
the shared one.

### Symbol lists: a universe typed once

**Symbol lists** (a button on the Python Strategies page) holds named lists of
symbols, each for one exchange. Paste symbols separated by commas, spaces or new
lines. They are checked against your broker's master contract when it is loaded,
and a `.NS` or `.BO` suffix is dropped.

On a strategy's Schedule tab, **Symbols** chooses one of the lists for its exchange.
The script then receives it each time it starts:

```python
import os
SYMBOLS = os.getenv("OPENALGO_SYMBOLS", "").split(",") if os.getenv("OPENALGO_SYMBOLS") else DEFAULT_SYMBOLS
```

- Several strategies can share one list, so the universe is written once.
- A change to a list reaches each strategy at its next start.
- A list that a strategy uses cannot be deleted, and a strategy whose list has
  gone is refused a start rather than run without it.
- Backtests use the same list and download all of it before replaying.

The lists are kept in `strategies/symbol_lists.json`. They are separate from the
Trading terminal's watchlists, so what you watch never changes what a strategy
trades.

### 4. View Logs
- Click "Logs" to view strategy output
- Logs are stored in `logs/strategies/` directory
- Each run creates a new timestamped log file

## Strategy Template

Your strategy should follow this structure:

```python
#!/usr/bin/env python
import os
import time
from datetime import datetime

# Get parameters from environment.
# EXCHANGE prefers OPENALGO_STRATEGY_EXCHANGE (set by /python from your
# strategy's exchange config) so the script trades on the same exchange
# the host is gating its calendar against. Falls back to EXCHANGE env
# var, then NSE — so the same script works standalone too.
SYMBOL   = os.getenv('SYMBOL', 'RELIANCE')
EXCHANGE = os.getenv(
    'OPENALGO_STRATEGY_EXCHANGE',
    os.getenv('EXCHANGE', 'NSE'),
)
API_KEY  = os.getenv('OPENALGO_API_KEY', '')
# HOST_SERVER is the canonical name in OpenAlgo's .env (inherited).
# OPENALGO_HOST is a fallback alias the platform setdefaults to 127.0.0.1:5000.
API_HOST = os.getenv('HOST_SERVER') or os.getenv('OPENALGO_HOST', 'http://127.0.0.1:5000')
WS_URL   = os.getenv('WEBSOCKET_URL') or (
    f"ws://{os.getenv('WEBSOCKET_HOST', '127.0.0.1')}:{os.getenv('WEBSOCKET_PORT', '8765')}"
)

def main():
    print(f"Strategy started at {datetime.now()}")
    print(f"Trading {SYMBOL} on {EXCHANGE}")
    
    while True:
        try:
            # Your strategy logic here
            # 1. Fetch market data
            # 2. Calculate indicators
            # 3. Generate signals
            # 4. Place orders via OpenAlgo API
            
            print(f"[{datetime.now()}] Running strategy...")
            time.sleep(60)  # Check every minute
            
        except KeyboardInterrupt:
            print("Strategy stopped")
            break
        except Exception as e:
            print(f"Error: {e}")
            time.sleep(5)

if __name__ == "__main__":
    main()
```

> **Reading `OPENALGO_STRATEGY_EXCHANGE` is optional but strongly recommended.** If your script hardcodes `exchange = "NSE"`, the host will still gate it correctly per its config (e.g. host runs your script during MCX evening session because `exchange=MCX`), but your `client.placeorder(exchange="NSE", ...)` calls will still send NSE orders — and the broker will reject them. Wiring the env var keeps host calendar and script orders aligned.

## Environment Variables

### Injected by the platform

These are set directly on each strategy subprocess (only the ones below — the host does not inject host/port/websocket vars; see next section):

- `STRATEGY_ID` — unique identifier for the strategy
- `STRATEGY_NAME` — name of the strategy. Put it on your orders (`strategy=STRATEGY_NAME`): the platform recognises a strategy's Sandbox days and positions by the order names seen while it ran, and when two strategies run the same hours, a name both saw is given only to the strategy it names
- `OPENALGO_STRATEGY_EXCHANGE` — the exchange picked at upload/edit time (`NSE` / `BSE` / `NFO` / `BFO` / `MCX` / `BCD` / `CDS` / `CRYPTO`). Read this in your script so its trading calls match the calendar the host is gating against
- `OPENALGO_API_KEY` — the key to call OpenAlgo with: your API key in Live mode, a Sandbox key derived from it in Sandbox mode (see "Sandbox or Live" above), or its own account's key when it has one (see "Its own Sandbox account"). Always read it from here; a Sandbox-mode script with your key written in it is refused
- `OPENALGO_STRATEGY_CAPITAL` — the capital this run trades: its own account's worth when it has one, otherwise its starting capital plus its own net P&L of earlier days
- `OPENALGO_STRATEGY_MODE` — `sandbox` or `live`, the strategy's mode for this run
- `OPENALGO_SYMBOLS` — the strategy's symbol list, comma separated, when one is chosen on its Schedule tab (see "Symbol lists" above); absent otherwise
- `OPENALGO_HOST` — OpenAlgo host URL, **set with `setdefault` to `http://127.0.0.1:5000`**. If `OPENALGO_HOST` is already present in `.env` (it usually isn't — `.env` uses `HOST_SERVER`), that value is kept. Treat this as a convenience fallback only

### Inherited from `.env`

Strategies are launched with `os.environ.copy()`, so they inherit **every** variable from OpenAlgo's `.env`. The relevant ones for connecting to OpenAlgo:

- `HOST_SERVER` — REST host, e.g. `http://127.0.0.1:5000` (this is the canonical name in `.env`; **prefer this in your scripts**)
- `WEBSOCKET_URL` — full WS URL, e.g. `ws://127.0.0.1:8765`
- `WEBSOCKET_HOST` — e.g. `127.0.0.1` (raw component)
- `WEBSOCKET_PORT` — e.g. `8765` (raw component)
- `FLASK_HOST_IP` / `FLASK_PORT` — also present if you need them
- Any other key you've defined in `.env`

> **Recommended pattern in scripts:**
> ```python
> # REST: prefer HOST_SERVER (from .env), fall back to injected OPENALGO_HOST, then a literal
> API_HOST = os.getenv("HOST_SERVER") or os.getenv("OPENALGO_HOST", "http://127.0.0.1:5000")
> # WebSocket: WEBSOCKET_URL is canonical; build from HOST/PORT only if URL isn't set
> WS_URL = os.getenv("WEBSOCKET_URL") or (
>     f"ws://{os.getenv('WEBSOCKET_HOST', '127.0.0.1')}:{os.getenv('WEBSOCKET_PORT', '8765')}"
> )
> ```
>
> Note: there is **no `HOST_URL` variable** anywhere in OpenAlgo. Only `HOST_SERVER` (REST), `OPENALGO_HOST` (injected fallback alias), and `WEBSOCKET_URL` (WS).

### Per-strategy settings

The strategy's own settings (see "Its own settings" above): any of the five `ALGO_` names it sets, handed only to its own runs.

## Directory Structure

```
strategies/
├── scripts/          # Uploaded strategy files
├── examples/         # Example strategies
├── configs.json      # Strategy configurations
└── requirements.txt  # Python dependencies

logs/
└── strategies/       # Strategy log files
```

## API Integration

Example of integrating with OpenAlgo API in your strategy:

```python
import os
import requests

class OpenAlgoAPI:
    def __init__(self, host=None, api_key=None):
        # HOST_SERVER (from .env) wins; OPENALGO_HOST is the platform-injected fallback.
        self.host = host or os.getenv('HOST_SERVER') or os.getenv('OPENALGO_HOST', 'http://127.0.0.1:5000')
        self.api_key = api_key or os.getenv('OPENALGO_API_KEY', '')
        self.headers = {'X-API-KEY': self.api_key}

    def place_order(self, symbol, exchange, action, quantity):
        data = {
            'symbol': symbol,
            'exchange': exchange,
            'action': action,
            'quantity': quantity,
            'order_type': 'MARKET',
            'product': 'MIS'
        }
        response = requests.post(
            f"{self.host}/api/v1/placeorder",
            headers=self.headers,
            json=data
        )
        return response.json()
```

## Scheduling

Strategies can be scheduled to run automatically:

- **Exchange**: Drives the holiday calendar. Defaults to NSE for legacy strategies (auto-backfilled at startup)
- **Start Time**: When to start the strategy (24-hour format, IST)
- **Stop Time**: When to stop the strategy (optional, IST)
- **Days**: Which days to run (Mon-Sun)

Example: NSE EMA strategy → Start 09:15, stop 15:30, Monday-Friday.
Example: MCX evening strategy → exchange=MCX, start 17:00, stop 23:55, Monday-Friday.
Example: CRYPTO arb → exchange=CRYPTO, start 00:00, stop 23:59, all 7 days.

### How exchange-aware gating works

Three things run on the host:

1. **Cron job** — fires `start_<sid>` at your `start_time` on each day in `schedule_days`.
2. **Daily check** at 00:01 IST — for each scheduled strategy, looks up `get_market_status(config["exchange"])`. If the exchange has no session today (closed weekend / full holiday), the strategy is stopped and marked `paused_reason=holiday|weekend`.
3. **Per-minute enforcer** — same per-strategy check. When the exchange reopens (or a special session starts), previously-paused strategies are auto-resumed (unless `manually_stopped`).

The "session today" lookup uses the same calendar DB that powers `/api/v1/market/holidays` — see admin → Holidays to add SPECIAL_SESSION rows for events like Muhurat trading or NSE DR-drill weekends.

### Worked example: 14-Apr-2026 (Ambedkar Jayanti)

| Exchange | Calendar says | Strategy behavior |
|---|---|---|
| NSE / BSE / NFO / BFO / CDS / BCD | Closed all day | All scheduled strategies stopped at 00:01 IST |
| MCX | Open 17:00-23:55 IST (partial holiday) | MCX strategies stay armed; auto-start at 17:00, run within user's `start..stop ∩ 17:00-23:55` |
| CRYPTO | 24/7 | Unaffected |

### Worked example: 8-Nov-2026 (Sunday Diwali Muhurat)

| Exchange | Calendar says | Strategy behavior |
|---|---|---|
| NSE / BSE / NFO / BFO / CDS / BCD | SPECIAL_SESSION 18:00-19:15 | Strategy runs only inside that window, even though it's Sunday |
| MCX | SPECIAL_SESSION 18:00-00:15 next day | Same; user's `schedule_stop` should be 23:59 to honor most of the window |
| CRYPTO | 24/7 | Unaffected |

## Safety Features

- Process isolation prevents strategy crashes from affecting the system
- Automatic cleanup of dead processes
- Graceful shutdown with SIGTERM signal
- Log rotation with timestamped files
- Configuration persistence across restarts

## Troubleshooting

1. **Strategy won't start**: Check logs for errors, ensure Python script is valid
2. **Schedule not working**: Verify APScheduler is running, check system time
3. **Can't stop strategy**: Process may be stuck, use system task manager if needed
4. **Parameters not working**: Ensure parameter names are valid environment variable names
5. **Strategy didn't run on a partial holiday (e.g., MCX evening on NSE holiday)**:
   - Open the strategy → Schedule → confirm `Exchange` is set to the right market (legacy strategies default to `NSE` after the upgrade and need a one-time edit if they trade MCX/CRYPTO/etc.)
   - Confirm the date has a row in admin → Holidays with the partial-open window for your exchange
   - Confirm your `schedule_start..schedule_stop` overlaps the calendar window — they intersect, so a 09:15-15:30 schedule will NOT fire during a 17:00-23:55 partial session
6. **Strategy ran on a Sunday/Saturday (special session)**: that's by design — the calendar's SPECIAL_SESSION row overrides the weekend reject. To opt out, remove the day from `schedule_days`
7. **Strategy paused with `paused_reason=holiday`** but you think today is open: check `get_market_status(exchange)` — the exchange's session may differ from another exchange's. Each strategy is gated by its own exchange
8. **Orders rejected with "market closed" while host says strategy is running**: your script's hardcoded `exchange="NSE"` doesn't match the host's `exchange="MCX"`. Read `OPENALGO_STRATEGY_EXCHANGE` in your script (see Strategy Template)

## Migration notes (existing deployments)

When upgrading to per-strategy modes: no migration. Every existing strategy
is in Live mode, which is exactly how it behaved before (its orders follow
Analyzer mode). Choose Sandbox on its Schedule tab to keep it in the Sandbox
regardless of the switch.


When upgrading to the exchange-aware /python:

- **No data migration required.** `load_configs()` writes `"exchange": "NSE"` into any legacy entry missing the field, on the first read after restart.
- **No strategy is force-restarted or force-stopped by the upgrade itself.** Running PIDs are reaped and re-evaluated normally.
- Strategies that should trade something other than NSE need a one-time UI edit (Schedule → pick exchange → Save). Otherwise they'll behave exactly as before, gated on NSE's calendar.
- `manually_stopped` strategies stay manually stopped — the upgrade does not auto-resume them.
- Forward-compatible: rolling back to the previous code reads the same JSON and ignores the new `exchange` field.

## Example Strategy

See `examples/simple_ema_strategy.py` for a complete working example that:
- Implements EMA crossover logic
- Integrates with OpenAlgo API
- Handles errors gracefully
- Uses environment parameters