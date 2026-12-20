# Changelog

All notable changes to OpenAlgo will be documented in this file.

Each release adds a stanza here summarising what changed and who contributed.
The full notes for a release, with commit SHAs and the reasoning behind each
fix, live in [docs/releases](releases/).

## [Unreleased]

### Runs: Health shows what each strategy reports (fork)

- **Fixed: Health said Unknown, or an old date, while the strategies were
  reporting.** A strategy in a Run writes its status in its own folder, and the
  pages read only the older shared one. They now read the strategy's own first.
  The shared one is used only when there is no report of its own, and the Run
  page says so.
- **Fixed: a strategy that does not set its own ledger name showed no Health**
  and was left out of its Run's. Its report is now read too, and a strategy that
  has reported nothing says Unknown.
- **A stopped Run keeps showing what its strategies last reported.**
- **New: the Runs list says what is wrong, not only Warning.** The Health column
  shows the strategy's own words, such as "Warning since 09:16: the entry was
  late". In a Run of several strategies it names the ones in the worst state.

### MCP: an assistant can no longer switch between Analyze and Live (fork)

- **Now refused:** the MCP tool `analyzer_toggle` changes nothing, over stdio
  and over HTTP, and answers that the operator disabled it. The mode is changed
  only in the OpenAlgo UI, with the Live/Analyze switch at the top of every
  page. A wrong call used to turn simulated orders into real ones.
- **Unchanged:** `analyzer_status` still reads the mode and the tool is still
  listed. `POST /api/v1/analyzer/toggle` still works for a program holding your
  API key, except in Semi-Auto mode, as before.

### Runs: act on several Runs at once, and delete any Run that never traded (fork)

- **New: bulk Start, Pause, Stop and Delete on /runs.** Tick the Runs, press
  the action, and a dialog names them before anything happens. Each Run is
  acted on in turn and gets its own line saying what happened; a refusal on
  one (a stopped Run cannot be started, a Run that traded cannot be deleted)
  does not stop the others. Compare works as before.
- **Changed: Delete works for any Run that never placed an order, whatever its
  status** (it used to be drafts only). Its strategies are stopped and their
  entries removed, its Sandbox accounts are closed, so the capital totals stop
  counting them, and its name is free for a new Run.
- **Still refused:** a Run with any order in any of its accounts, even one
  rejected or cancelled, keeps its record. Stop it instead.
- **If a strategy will not stop:** the Run is left stopped, not deleted, and
  the message names the strategy. Delete it again a minute later.
- **For developers:** `DELETE /runs/api/runs/<id>` now answers
  `{"id", "name", "deleted": true}`.

### Runs: an assistant can read, start and pause them over MCP (fork)

- **New: four MCP tools.** `runs_list` and `run_get` read the Runs' states;
  `run_start` and `run_pause` start and pause one. The same four are at
  `POST /api/v1/runs` for any program holding your API key.
- **You are told.** Every start and pause made this way sends you a WhatsApp
  message naming the Run, the action, who asked and the result. If it cannot be
  sent, the change stands and the answer says the message did not go out. A start
  or pause that failed part of the way is told as CRITICAL, with the Run's state
  as it is now.
- **A loop cannot flood your WhatsApp.** One Run can be started 3 times a minute
  and 10 an hour, and paused as often, this way; past that the call is refused
  and nothing is done. Change it with `RUN_CHANGE_RATE_LIMIT` in `.env`. The Runs
  page has no such limit.
- **Not offered, on purpose:** stopping a Run for good, the Kill switch, and
  creating, editing or deleting a Run. Use the Runs page.
- **Hosted MCP clients** (ChatGPT, Claude on the web) need the new scopes
  `read:runs` and `write:runs`. Connect the client again to grant them.
  `MCP_OAUTH_WRITE_SCOPE_ENABLED` and MCP 2FA now cover `write:runs` as well as
  `write:orders`, and `OPENALGO_MCP_READ_ONLY=1` drops the start and pause tools.
- **Refused in words, not quietly accepted:** starting a Run already trading and
  pausing one that is not. A state that could not be read is an error saying so,
  never an empty list or a Run shown as stopped.

### Runs: an assistant can read what they did over MCP (fork)

- **New: six read-only MCP tools.** `runs_status` (each Run's state, health
  report and last session), `run_ledger`, `run_audit`, `run_events`,
  `deploy_status` and `snapshot_status`. They need the `read:runs` scope and
  stay available with `OPENALGO_MCP_READ_ONLY=1`.
- **A client that already has `read:runs` gets them without being asked again,**
  ledgers with profit and loss and audit trails included. Revoke it under Remote
  MCP if it should not. The consent screen now names all of it.
- **A missing file is an error naming it,** never an empty list, and a health
  report that is out of date reads as unknown. Secrets are redacted.
- **Not covered:** whether a Run is set up correctly, and the records of a Run
  that has been stopped or has several strategies. `deploy_status` is
  unavailable until algo-trading's deploy pipeline writes its file.
- **If OpenAlgo's data is not beside its code,** set `OPENALGO_STATE` to the
  directory holding `db/`, `strategies/` and `paper_data/`.

### Python Strategies: a strategy can no longer be given a Sandbox account of its own (fork)

- **Now refused:** a request to open a strategy's own Sandbox account
  (`POST /python/account/<id>`) is refused with "A strategy can no longer be
  given a Sandbox account of its own. Add it to a Run to trade it with capital
  of its own." Nothing is opened and the strategy is left as it was. The pages
  stopped offering it in the previous change; this closes the server side, so
  a script or an old browser tab cannot open one either.
- **Unchanged:** accounts opened before keep trading, and still add money,
  take it out and close. Closing one returns the strategy to the main Sandbox.
- **For developers:** the frontend's `pythonStrategyApi.bindAccount` is gone.
  The main-book check binding used is gone with it; leaving Sandbox mode keeps
  its own check on the main book's positions.

### Runs: /runs lists every Run first, and strategy accounts are retired from the pages (fork)

- **Changed: /runs opens on your Runs.** Each Run shows how it trades, its
  status, its initial and current capital over every account it opened, net
  today and in all, its open positions and the worst Health its launchers
  report. Tick two to compare. The tabs are Runs, P&L calendar, Compare runs
  and Accounts; an old link to `/runs/scenarios` opens `/runs`.
- **Changed: a strategy's own Sandbox account can no longer be opened from the
  pages.** The strategy's card at Python Strategies and its page under Runs
  point at a Run instead, which is how a strategy gets capital of its own now.
  Accounts opened before keep working: they still add money, take it out and
  close, under **Strategy accounts** below the Runs while any exist.
- **New: the Run page shows its initial and current capital**, and a Shared
  direct Run splits today by strategy: each strategy's figures from the trades
  carrying its name, and **Not attributed** for the rest of the account's
  figure, with a note naming any strategy that ran but named none of the
  trades.
- **Fixed:** a stopped strategy, including a new upload (which is saved
  stopped), is no longer flagged "No session today": nothing was going to
  start it.
- **Not yet refused:** the server still accepts a request to open a strategy
  account; the next change refuses it.

### Runs: Direct Runs on the Run form and the Run page (fork)

- **New: a Run can trade Direct, from the Run form.** It is the default for a
  new Run. Each strategy places its own orders in the Run's own Sandbox
  account, on a schedule and with settings set on the Run, and one strategy can
  be in several Runs. In a Shared Run every strategy is given the whole Run's
  value as its capital, and they draw on one margin.
- A strategy in a Direct Run starts at 09:15 or later and stops by 15:30,
  Monday to Friday. The form fills each one in from the strategy: the first
  takes the Run's name, a launcher its ledger name (ALGO_PAPER_RUN).
- **The Run page shows each strategy's state today** (Running, Waiting, Stopped
  for today, Not let in today, Error) with the reason, its schedule and, for an
  algo-trading runtime, its Health. Pause now asks first and says what stays
  held; a strategy whose process does not stop is named with what to do next.
- Direct Runs keep their results and cannot be backtested yet. Their daily loss
  limit and kill switch act on intraday positions only.

### Runs: choose what the P&L page shows, and hide the page (fork)

- **New: a filter on the P&L page.** One dropdown lists every Run, the main
  Sandbox account and each strategy outside Runs, with a checkbox each and
  Select all and Unselect all. Its button always says the selection ("All 6
  selected", "2 of 6 selected", "None selected"), the page says how many are
  hidden with a Show all, and every figure, chart and the CSV are worked out
  from what is selected only. A strategy that appears later is shown. Nothing
  selected shows "Nothing selected", never zeros. The choice is kept on the
  server, so it survives a reload and another device. While one choice is
  being saved the filter waits for it, so a quick second click is never lost.
  If your saved choices cannot be read, the page shows everything and the
  filter stays off until a refresh, rather than overwrite them.
- **New: Hide this page.** It takes the P&L page off the Runs tabs and the
  Open P&L button off the Runs list; opening it then shows a card with a
  switch to bring it back. Hiding a line or the page changes no record and
  nothing the API answers.
- **Changed:** the Run buttons and the main account and strategies-outside-
  Runs toggles are replaced by the filter, and everything is shown until you
  unselect it. A link to `/runs/pnl?runs=...` no longer preselects Runs.
- **Upgrade:** run `cd upgrade && uv run migrate_all.py`; it adds the table
  that keeps these choices.

### Runs: Direct Runs, in the Runs API (fork)

- **New: a Run can trade Direct.** Each strategy in it places its own orders in
  the Run's own Sandbox account, with a schedule and settings set on the Run,
  instead of running once and being copied in. One strategy can be in several
  Runs. The Run still has its own funded accounts, keeps its results and
  compounds on them. This release adds it to the Runs API; the Run form and
  page offer it in the next release.
- A strategy in a Direct Run starts at 09:15 or later and stops by 15:30,
  Monday to Friday, and trades only on a day its Run let it in.
- Direct Runs have no backtests yet; each strategy can still be backtested from
  Research. Their daily loss limit and kill switch act on intraday positions.
- **Fixed:** a strategy that has never started no longer reads "Stopped by hand"
  on the Runs pages.
- **Upgrade:** run `cd upgrade && uv run migrate_all.py`; it adds one column, and
  every existing Run stays Copied.

### Runs: the P&L page measures shared money once (fork)

- **Fixed: strategies sharing the main Sandbox account were each given its
  whole capital.** Three strategies on one 5,00,000 account read as 15,00,000
  of opening capital, so their combined return and drawdown read a third of
  what they were. Each strategy outside Runs is now measured on the account's
  one capital, and together they open with it once.
- **Fixed: choosing the main account with its strategies, or a Run with its
  strategies, counted their P&L twice.** The combined figures now count each
  once and the page says which choices were already part of another.
- **Fixed: "Capital now" added only the last day.** It is now what the window
  opened with plus everything since, as the account's balance moved.
- **Changed: gross and net are said apart.** The main Sandbox account is never
  charged, so its charges are modelled: the page shows Account P&L (what the
  balance moved by), the charges and whether they were paid or modelled, and
  the net after them.

### Runs: a reader for the health algo-trading reports (fork)

- **New, not yet on any page:** OpenAlgo can read the small status file an
  algo-trading runtime writes about its own health
  (`paper_data/runs_status/<ALGO_PAPER_RUN>.json`) and say healthy, warning,
  fault or unknown. A runtime is never shown as healthy by default: a missing,
  late, oversized or malformed file reads as unknown, and says which. No file
  can make a page fail. The Runs pages start
  showing it as Health in a later release. The file contract is in
  `docs/design/63-runs/README.md`.

### Python Strategies: a new upload starts nothing by itself (fork)

- **Changed: a strategy uploaded at Python Strategies is saved stopped.** It no
  longer starts at its default time on the next weekday. Press Start to run it,
  in the mode set on its page (Live by default); from then on its schedule
  starts it on its scheduled days, as before. Strategies uploaded before this
  release keep their state. This makes room for Runs to give each strategy a
  schedule of its own.
- **Known wording:** a new upload reads "Manually stopped - click Start to
  resume", and its upload message still says it was uploaded with a schedule,
  although nobody stopped it.
- **Fixed: a refused action on a strategy's Sandbox account card could look
  like nothing happened.** Opening, adding money, taking money out and closing
  now show why they were refused on the card itself, even when Python Strategy
  alerts are turned off. The card also says capital is at least 10,000, in
  steps of 1,000.

### Runs: one page for every strategy trading a Sandbox account of its own (fork)

- **New: Runs in the top bar.** `/runs` now lists every Python strategy that
  trades a Sandbox account of its own, one row each: status, capital, equity,
  today and in all (gross, charges and net shown apart; both include the open
  P&L of what it holds now), open positions,
  trades today and how its last session went. Sortable, with totals, the main
  Sandbox book for comparison, and every run's equity curve as a share of its
  capital. "No session today" is shown apart from a session that ran without
  a trade, and a session that stopped on an error shows the error.
- **New: a page per run** (`/runs/strategy/<id>`): its money, its settings
  (its own, inherited from `.env`, or not set), the ledger run name, and tabs
  for positions, today's orders and trades, trade history, daily P&L (a day
  that ended holding a position is flagged, since only its closed trades are
  counted) and every movement of money. The account is opened, funded and
  closed here; without one, the page lists what opening one needs before you
  press it.
- **New: Charge fills,** a checkbox when opening an account, on by default.
  Cleared, the account's fills are not charged, so its net compares with the
  main Sandbox book's history, which never is. Fixed once the account opens.
- **Moved:** the scenario Runs (strategies copied together) are now the
  Scenarios tab; their pages keep their addresses. Runs and P&L left the
  profile menu: P&L calendar, Compare scenarios and Accounts are tabs under
  Runs. A strategy's own account left the Accounts tab for its run page.
- **Fixed: the Strategy Dashboard ignored a strategy's own account.** A
  strategy trading an account of its own showed no trades and no P&L there
  after binding. It now reads the main book before the binding and the
  account after, closed accounts included. Its net is after modelled charges
  even for an account opened with Charge fills cleared, so it can differ from
  the run page's net, which shows what the account actually paid. The capital
  a strategy is handed when it trades the main book is unchanged: an account's
  gains and losses stay with the account.
- **Fixed: a strategy's own account could block its own binding.** The check
  that refuses binding (or leaving Sandbox mode) while something is held in
  the main Sandbox book read every book, so a position in a strategy's account,
  or in another account under the same order name, refused it for nothing. It
  reads the main book only.
- **The host now records how a strategy process ended** when it ended without
  a stop (`last_exited`, `last_exit_code` in its saved settings), for the last
  session. A process adopted after a restart has no exit code to read.
- **Not modelled:** a day's open P&L at its close is never stored, so a day
  that ended holding a position shows its closed trades only. Today's orders
  and trades are the Sandbox's current session.

### A Python strategy can trade a Sandbox account of its own, with settings of its own (fork)

- **New: a strategy's own Sandbox account,** opened from its Schedule tab
  with a name and a capital. Its orders, positions, funds, 15:15 square-off
  and daily loss limit (the Sandbox's percentage, of its own capital) are its
  own. Two strategies holding the same stock no longer share one position in
  the main Sandbox, where one's exit halved what the other believed it held.
  Money can be added or taken out, and the account closed once it holds
  nothing. Needs `SANDBOX_ACCOUNTS_ENABLED=true`.
- **New: a strategy's own settings,** for a strategy with its own account,
  also on its Schedule tab: exactly five, `ALGO_PAPER_MODEL`,
  `ALGO_PAPER_RUN`, `ALGO_PAPER_EXIT_TIME`, `ALGO_PAPER_DISASTER_STOP_PCT` and
  `ALGO_SHADOW`, handed only to that strategy's runs as environment variables.
  Two copies of one script can now run with different exit times or stops.
  Before, `.env` gave every strategy the same. Any other name is refused, and
  a strategy with a saved name outside the five is not started.
- **Refused while a strategy has its own account:** switching it to Live,
  deleting it, and starting it after its account was closed elsewhere. Before
  that last one, it would have traded the main Sandbox without saying so.
- **Refused when binding:** opening an account for a strategy that still
  holds a position or an open order in the main Sandbox. Close or cancel them
  first.
- **When the account list cannot answer** (accounts turned off, for example),
  the account is left bound and closing, deleting and starting are refused,
  rather than treating it as closed and losing track of its money.
- **Fixed: checking one strategy's Sandbox book could adopt an order name it
  had shared with another strategy** running the same hours, and keep it for
  good, so the other strategy's positions and orders counted as its own.
  Switching to Live or opening an account now learns order names across every
  strategy, as the nightly job always did, and a shared name is never adopted.
  A name adopted that way before this release stays adopted.
- **Moves off the Sandbox pages:** a strategy with its own account no longer
  shows on the Sandbox order, position, trade or strategy P&L pages, which
  show the main Sandbox. Its worth and money movements are under Runs, then
  Accounts.
- **Not changed:** a strategy without its own account is started exactly as
  before. Opening an account sets the strategy to Sandbox mode.

### Fyers depth no longer shows a best bid above the best ask (fork)

- **Fixed: about 2% of Fyers depth books in continuous trading were crossed
  (best bid above best ask), and about 2% more locked (equal),** on liquid
  NSE stocks, where neither should appear in continuous trading. When a
  single update from Fyers moved both sides of the book, OpenAlgo passed on
  a half-updated book first: the
  new bid beside the old ask. Its once-a-second limit then kept that one. The
  Sandbox's own prices and every strategy reading depth through OpenAlgo saw
  it. Fyers' own feed showed 0.000% crossed on the same names.
- **Now:** each update from Fyers is applied whole and passed on once. Quotes
  get the same fix, so a price no longer moves ahead of its volume within one
  update.
- **New guard:** an NSE stock's book that is crossed or locked between 09:16
  and 15:20 is dropped. In continuous trading such a book is a feed fault. The
  pre-open, the 15:20 to 15:30 closing auction, where a crossed book is real,
  and other exchanges are left alone.
  - **Counted, never hidden:** each stock is reported at most once an hour,
    with every drop since its last report. The day's totals are logged when
    the window closes, or earlier if the feed is shut down. The connection
    status carries the count.
  - **Limit:** a stock in a call auction inside that window (a listing day's
    special pre-open to about 10:00, a periodic call auction stock, every stock
    after a market-wide circuit breaker) has a real crossed book, and the guard
    drops it too. Fyers' feed does not say which stocks are in an auction.
- **Not changed:** Fyers market data still reaches subscribers at most once
  a second per stock, so a book can be up to a second old.

### Fyers history returns at once when a range has no trades (fork)

- **Fixed: asking Fyers for history over a range with no trades took about
  13 seconds,** however short the range. Fyers answers such a range with "no
  data", and OpenAlgo treated that answer as a failure: three retries with 2,
  4 and 6 seconds of waiting, then one more second. Contracts that did not
  trade, which is most far-from-the-money options, paid that on every
  request. On 2026-10-30 it was about 6.5 hours of one night's derivatives
  download.
- **Now:** an empty range returns an empty result immediately. A real error
  from Fyers is still retried with the same waits, and a rate-limit answer
  is still waited out.

### Python strategies no longer die when the machine is busy (fork)

- **Fixed: a Python strategy failed with `can't start new thread` whenever its
  user already ran 256 processes and threads anywhere on the machine.** The
  limit is counted for the user ID, and in Docker the container's user is
  usually the host's own desktop user, so the host's programs used it up. On
  2026-10-28 that user ran about 270, and both hosted strategies died at their
  decision.
- **Now:** the limit is the setting `STRATEGY_NPROC_LIMIT` in `.env`, and both
  ways OpenAlgo launches a strategy follow it. Before, the default worker's
  launch ignored any setting and always used 256. The default is still 256, so
  an install that sets nothing behaves as before. `0` sets no limit.
- **What to do:** if a strategy's log shows `can't start new thread`, count
  your user's threads with `ps -L -u 1000 --no-headers | wc -l`, set
  `STRATEGY_NPROC_LIMIT = '4096'` in `.env`, and restart OpenAlgo.

### Fyers 50-level depth no longer stops other live prices (fork)

- **Fixed: opening a 50-level depth subscription (a symbol ending in `:50`,
  as the WebSocket test page's 50-level option sends) could stop every live
  price in OpenAlgo for up to 25 seconds,** the Sandbox's included. The
  connection to Fyers' 50-level feed was set up inside the part of OpenAlgo
  that delivers every client's prices, and it waited there for the connection
  to open. On 2026-10-27 no client got a price for 20 seconds. Closing the last
  50-level subscription held it again, for 21 seconds.
- **Fixed: when the 50-level feed did not open in time, that symbol went silent
  for every other client** until OpenAlgo restarted or the broker session was
  renewed. The fallback to 5-level depth took over the symbol's ordinary price
  stream: on 2026-10-27 RELIANCE stopped at 15:12 for everyone, the Sandbox's
  prices included.
- **Now:** the 50-level feed connects in the background, and a 50-level
  subscription is sent as soon as it opens. If it has not opened within 15
  seconds, the subscription gets 5-level depth instead, marked
  `is_50_depth: false` and `depth_levels: 5`, alongside the symbol's own stream
  rather than in place of it.
- **Changed: a 50-level message has no `ltp`.** It used to report the bid/ask
  midpoint, which nothing traded at: the 50-level feed carries the order book
  and no trades. It now carries Fyers' `sequence_no`, `snapshot` and
  `send_time`. The openalgo Python SDK's depth callback keeps only the price,
  time and book, so there the price shows as 0 and the new fields do not
  appear; direct WebSocket clients see them.

### Fyers live depth carries the real traded price and volume (fork)

- **Fixed: a symbol taken in Depth reported the bid/ask midpoint as its last
  price, and 0 as its volume,** to every subscriber of that symbol, Quote and
  LTP included. Fyers' depth feed carries the order book and no trade, the
  midpoint stood in for the price, and OpenAlgo sends a broker only the highest
  mode asked for a symbol. The Sandbox's live order engine checked pending
  LIMIT and stop orders against that midpoint. MARKET orders were not affected.
- **Now:** a Depth subscription also takes Fyers' quote feed, and every depth
  message carries the last traded price, volume, day range and open interest
  from it. Until the first trade of the session arrives, a depth message has no
  last price at all, instead of a made-up one.
- **Not changed:** the 50-level depth feed (symbols ending in `:50`) still
  reports the midpoint as its price. Fyers depth messages still reach
  subscribers at most once a second per symbol.

### WhatsApp sends no longer fail on a corrupted session (fork)

- **Fixed: every WhatsApp message failed** with "database disk image is
  malformed" in the log: order alerts, `/api/v1/whatsapp/notify`, chart
  alerts and command replies. Saving the paired session corrupted it. The save
  read the live session file with a second copy of SQLite inside the same
  process, which releases the WhatsApp client's own file locks and deletes its
  write-ahead log under it. The damaged session was then saved and restored on
  every restart. The save now reads the session from a separate process.
- **Action needed once:** a session that is already damaged stays damaged.
  On the WhatsApp page, Disconnect, then pair again by scanning the QR code.

### Fyers market data comes back after a long outage, with every symbol (fork)

- **Fixed: symbols went silent after an outage longer than about nine
  minutes.** The Fyers feed stopped retrying after 10 attempts, so it stayed
  down once the network came back, and the next subscription opened a new
  connection that knew none of the symbols already subscribed. Any symbol
  another program was still subscribed to never came back until OpenAlgo
  restarted (seen on 2026-10-26: 49 large caps silent from 12:09 to past
  15:00).
- **Now:** the feed keeps retrying at most a minute apart until it is back,
  and subscribes every symbol again. Each retry picks up a fresh login.
- **Changed:** a subscription made while the feed is reconnecting is refused
  with "Fyers market data is reconnecting after a dropped connection. Try
  again shortly." Earlier it opened a second connection beside the first.
- **Not changed:** the Fyers 50-level depth feed (symbols ending in `:50`)
  has its own connection, which still stops after its retry limit.

### WhatsApp: send updates to a chat or group of your choice (fork)

- **New: `/update-here`.** Sent from your own phone in any WhatsApp chat or
  group, it makes that chat the destination for every update meant for you:
  order alerts, `/api/v1/whatsapp/notify` with `"self": true`, the SDK's
  `client.whatsapp(...)` without a `to`, chart alerts and Flow's WhatsApp
  node. Your own chat stays quiet. `/update-self` moves them back and
  `/update-where` says where they go; the WhatsApp page shows it too, with a
  button to send them back to your own chat.
- **Nothing changes until you send it.** Updates keep going to your own chat
  on upgrade. Messages to a named number or group are unchanged.
- **An update is never dropped for an unreachable chat.** If the chosen chat
  cannot be reached, the update comes to your own chat with a note saying so.
  Unlinking the device returns updates to your own chat.
- **Schema:** `whatsapp_config.update_jid`, added by
  `upgrade/migrate_whatsapp_update_chat.py` (run by `migrate_all.py`, and at
  startup).

### Python strategies that launch an installed release are versioned by it (fork)

- **A launcher** is a /python file that only runs an installed module
  (`runpy.run_module`), as algo-trading's Alpha A and RES-1 files do from its
  0.3.10, so it never needs uploading again. Research now records the release
  it runs as the version, so every release is a version of its own in
  backtests and Runs.
- **Refused:** replaying an older release's version, and opening the day of a
  Run that was defined on a release no longer installed. The Run's page says
  so and how to take the installed release: edit the Run and save it.

### Runs: strategies trading together with their own money (fork)

- **New, needs Sandbox accounts on: Runs.** A Run trades several Python
  strategies together in the Sandbox with a capital, a mode, a P&L policy and
  an exposure limit of its own. Pages: **Runs** (`/runs`: each Run, create
  and edit it, and its own page with today's accounts, every copy and its
  result, its days, backtests and history), **P&L** (`/runs/pnl`: Runs, one
  strategy within a Run, the main account and the strategies outside Runs,
  with a calendar of days and a CSV of every day), **Compare** and
  **Accounts**. Both are in the profile menu; the Strategy Dashboard stays,
  for its per-strategy ledgers. The JSON is under `/runs/api`.
  - **Isolated** gives each member an account of its own. **Shared** gives
    the Run one account, with each member's share read from its order name.
  - **P&L policy:** reset to the allocation daily, keep each member's own
    result, or pool and share out by allocation. Applied at 09:05 as recorded
    transfers.
  - **Limit:** each member's total exposure is capped at its capital that day
    (grows with profits) or at its allocation (fixed).
- **One process per configuration.** Members with identical configurations,
  even in different Runs, share one source: a pinned copy of the strategy
  running in an account of its own at Rs 1 crore or more. Each member's
  account copies the source's trades at the same price, scaled to its
  capital and rounded down, and pays its own charges. Sources are not listed
  at /python, and its routes refuse them.
- **A Run is frozen** on the version of each script Research keeps. Editing a
  script does not change a Run; editing a Run applies from the next trading
  day.
- **Refused:** a shared Run that keeps each member's own result; members on
  exchanges other than NSE and BSE; a member with no schedule; a Run while
  Sandbox accounts are off; deleting a Run that has traded (stop it instead).
- **Each day is booked at 15:40** from the accounts: opening capital,
  transfer, charges, net. The open and close catch up after a restart.
- **Daily loss limit:** optional, a % of capital. Each morning every account
  of the Run is given that share of what it opened the day with (a member's
  own when Isolated, the whole Run's when Shared). Past it, counted after
  the charges the account paid, the account's intraday positions are squared
  off and its copies are refused for the day.
  The Sandbox's own loss limit still applies, and the nearer one decides. A
  source account is held to neither. With Sandbox accounts on, the Sandbox's
  loss-limit check is scheduled even while its own limit is 0.
- **Backtests of a Run:** `/runs/api/runs/<id>/backtests`. Each configuration
  is replayed once at its source's reference capital, and reused by any Run
  sharing it; the Run is then simulated over the fills by the Sandbox's own
  rules (`portfolio/run_sim.py`), so a backtest's day and a Sandbox day agree
  to the paise on the same fills. In a backtest the daily loss limit is
  checked at each fill, not each minute.
- **Not yet:** exchanges other than NSE and BSE.
- **Approximate in one case:** in a Shared Run, two strategies holding
  opposite sides of one symbol at the 15:15 square-off net in the account,
  and each strategy's own figures leave the netted part out for that day. The
  Run's total, read from the account, is exact.
- Migration: `migrate_research.py` creates the Run tables, backtests
  included; `migrate_sandbox_accounts.py` creates the copy tables and adds
  `sandbox_accounts.daily_loss_limit`.
- See `docs/design/63-runs/README.md`.

### Sandbox accounts, and three Sandbox faults fixed (fork)

- **New, off by default: Sandbox accounts.** Money of its own inside one
  user's Sandbox, so scenarios trade side by side without one's loss
  spending another's money. The foundation for Runs; nothing opens an account
  yet but code. Set `SANDBOX_ACCOUNTS_ENABLED=true` to use them.
  - An account has its own funds, orders, positions, square-off, T+1 and
    loss limit, and is reached by its own key, which only the owner's real
    key can produce.
  - Its fills are charged, in the fill's own commit, with the schedules a
    Sandbox day is costed with. The main Sandbox is never charged.
  - Its orders share the owner's market-data feed without disturbing it,
    and its order updates arrive on the owner's order stream.
- **Refused:** a key for an account that does not exist or is closed, at
  every Sandbox entry point; an account key while accounts are off; an
  account key on a Research Sandbox session; closing an account that still
  holds a position, a resting order or a GTT; withdrawing more than is free.
- **Changed: the Sandbox's engines keep running with Analyzer mode off**
  while a Python strategy is in Sandbox mode or an account is open. Before,
  such a strategy's resting orders never filled and its intraday positions
  were not squared off unless Analyzer mode was on.
- **Fixed: cancel-all left SL and SL-M orders resting.**
- **Fixed: a fill released the margin of every other resting order.** When
  those orders filled, used margin came up short and the account could
  over-trade.
- **Fixed: the scheduled reset left resting orders and GTTs holding margin**,
  so cancelling one later raised available cash above capital. The reset now
  cancels them. The reset is off unless a reset day is set.
- Migration: `migrate_sandbox_accounts.py` creates two new tables; nothing
  existing changes.
- See `docs/design/62-sandbox-accounts/README.md`.

### Python strategies trade their own capital (fork)

- **New: each Python strategy has its own capital.** Set its starting capital
  on its Schedule tab (**Capital**: Rs 5,00,000 unless set, at least
  Rs 10,000). Each day the script is handed that plus its own net P&L, after
  charges, of every earlier day, as `OPENALGO_STRATEGY_CAPITAL`.
  - A day's result is the strategy's own to use from the next day. One
    strategy's loss never reaches another strategy's capital.
  - Charges are the ones a Sandbox day is costed with: NSE and BSE equity,
    intraday unless the product is CNC. A fill on another exchange has no
    schedule and is counted before charges.
  - It changes only while the strategy is stopped, from its next start.
- **Refused:** starting a strategy whose capital cannot be worked out from its
  Sandbox trades, rather than starting it with the wrong amount; a starting
  capital below Rs 10,000.
- **Backtests hand the same capital day by day**, worked out from the
  replay's own fills.
- **Strategy dashboard: P&L is now after charges.** Each row shows its
  charges and, for a Python strategy, its capital. Drawdown and return are
  measured on the strategy's own capital.
- **A script uses its capital only if it reads it.** algo-trading's adapters
  size from a fixed Rs 5,00,000 until they read `OPENALGO_STRATEGY_CAPITAL`.
- The P&L rules moved from `sandbox/strategy_pnl.py` to
  `portfolio/strategy_pnl.py`, so a backtest's worker, which may not import
  the Sandbox, can use them. No migration.

### Year-long Python strategy backtests are not cut off (fork)

- **Fixed: a Python strategy backtest longer than about four months was
  stopped at two hours.**
  - Every backtest had a two-hour limit (`RESEARCH_JOB_TIMEOUT_SECONDS`).
  - A Python strategy's backtest runs the unchanged script one day at a time,
    each day a real process: about 50 seconds a day for Alpha A and RES-1. A
    year needs about 3.5 hours.
  - RES-1's 2025 backtest was stopped at 35%.
- **The limit now scales with the window.** A Python strategy backtest gets
  the two hours plus two minutes for each weekday in its window: about 10.7
  hours for a year. `RESEARCH_SCRIPT_DAY_SECONDS` changes the per-day
  allowance.
  - Each replayed day keeps its own five-minute cap, so a script that hangs is
    still stopped on that day.
  - Time spent downloading market data before the replay is not counted.
- Other backtests keep the two-hour limit.

### Strategy dashboard (fork)

- **New page: Strategy Dashboard** (`/strategy-dashboard`, in the menu). It
  compares every strategy's Sandbox trading: Python strategies,
  strategy-module strategies and any other order name, each with its daily
  P&L curve, totals and ledger.
  - **Individual:** each checked strategy's cumulative P&L as its own line.
  - **Combined:** the checked strategies added day by day as the one Sandbox
    account they share, with its drawdown and each strategy's share.
  - **Per strategy:** P&L, days traded and won, best and worst day, maximum
    drawdown (in rupees and as a share of the Sandbox's capital), trades, and
    the last day traded. A date window narrows all of them.
  - **Ledger:** every fill of its own orders, and its share of the Sandbox's
    15:15 square-off, marked.
- **A Python strategy is one row whatever names its orders carried.** Alpha
  A's days under `alpha_a_paper_obs_1` and its newer orders under its own
  name are counted together.
- **Its figures are the Sandbox's own.** Realized P&L by trade date, from
  each strategy's average price, before charges: the rule the Sandbox P&L
  filter and the Sandbox days tab use. With one strategy trading, its total
  equals the account's (checked on live data: Rs 599.00).
- The Sandbox P&L page's strategy filter now also names strategy-module
  strategies, not only Python strategies.
- **Not yet shown:** Live trading. A Python strategy in Live mode has no
  ledger of its own here, and live strategy-module runs are not included.

### Symbol lists for Python strategies (fork)

- **Write a universe once and reuse it across strategies.** The Python
  Strategies page has a **Symbol lists** button.
  - A list has a name, an exchange and its symbols, pasted in any mix of
    commas, spaces and new lines.
  - Symbols are checked against your broker's master contract when it is
    loaded. A misspelt one is refused by name.
  - A Yahoo-style `.NS` or `.BO` suffix is dropped.
- **Choose a list per strategy** on its Schedule tab (**Symbols**). The script
  receives it as `OPENALGO_SYMBOLS`, comma separated, each time it starts.
  - Several strategies can share a list.
  - A change to a list reaches each strategy at its next start.
  - A strategy's card shows the list it uses.
- **Backtests use the same list.** All of it is downloaded before the replay,
  instead of being learned by running the script. The list is recorded with
  the run.
- **Refused, so a strategy is never started on a list it did not ask for:**
  - deleting a list that a strategy uses;
  - choosing a list while the strategy runs;
  - choosing a list for another exchange;
  - starting a strategy whose list no longer exists.
- Lists are kept in `strategies/symbol_lists.json`, beside the strategy
  configs. They are separate from the Trading terminal's watchlists on
  purpose. No migration.
- A script reads the list only if it is written to. algo-trading's adapters are
  being changed to read `OPENALGO_SYMBOLS`.

### Python strategy backtests that fit in memory and get their data first (fork)

- **Fixed: backtests of Alpha A failed with MemoryError (or "SystemError: error
  return without exception set").** A backtest runs under a 2 GB address-space
  cap (`RESEARCH_MAX_MEMORY_MB`), and two allocators reserved most of that
  without using it:
  - pyarrow, which a backtest loads to read its bars, reserved 1 GB up front;
  - glibc reserved 64 MB for each of the script's threads.

  A day failed at 2.0 GB reserved while using 342 MB. Both now reserve only
  what they use: about 730 MB reserved for the same 220 MB.
- **A replayed day holds only the bars it can be served:** its own day, and
  the same 45 days of history before it that the first day gets. Before, every
  day loaded the whole window, including days after it. Memory now stays flat
  however long the window. For 49 symbols over a year, one day's bars fell from
  1.17 GB to 0.46 GB.
- **Missing bars are fetched before anything is replayed.**
  - A backtest learns the symbols a script reads by running it. It used to
    replay the whole window once with no data, then again on the part it had,
    and only then download the rest.
  - It now stops at the first day that asks for bars it doesn't have, and goes
    straight to the download.
- **Fixed: a symbol stored for only part of the window is downloaded first.**
  Before, a backtest silently traded the rest of the window without it. For
  example, Alpha A's 8 symbols stored from November 2025 left January to
  October 2025 without them.
- A symbol not loaded yet now says so ("the backtest collects the symbols a
  script asks for..."), so the script's broker check is not mistaken for a
  problem with your broker.
- Shutting down the research runner now also stops its supervisor, which
  could otherwise keep polling after a shutdown while a download was pending.
- **On a machine with little memory, run one backtest at a time:** set
  `RESEARCH_MAX_CONCURRENT = 1` in `.env`. Each backtest holds its window's
  bars plus one replayed day.

### Backtests of algo-trading strategies place orders (fork)

- **Fixed: a backtest of a strategy built on algo-trading (Alpha A, RES-1)
  never placed an order.** Before every order, algo-trading's safety check
  reads Analyzer mode straight from OpenAlgo's database. Inside a backtest,
  that file cannot be opened, so the check saw the switch as unknown and the
  session ran in dry run: it decided, but traded nothing.
- A backtest now hands the script a small database of its own, holding only
  the settings table with Analyzer mode on (through `OPENALGO_DB`). That is
  also what the simulated API answers.
- A backtest's result therefore no longer depends on how the live switch
  happened to be set.
- A backtest also sets `OPENALGO_STRATEGY_MODE=sandbox`, as the host does
  for a Sandbox-mode strategy.

### Python strategies that run the same hours (fork)

- **Fixed: a second Python strategy running the same hours as another was
  never recognised.** Its Sandbox days, its Sandbox P&L filter entry and the
  open-position check when leaving Sandbox mode all rely on the order names
  seen while it ran. Two strategies running together both saw both names,
  and a shared name was given to neither.
  - A shared name now goes to the strategy whose own name (STRATEGY_NAME) or
    id (STRATEGY_ID) it is.
  - Any other shared name is still never guessed.
  - **What to do:** a strategy that runs alongside others should put
    STRATEGY_NAME on its orders (`strategy=`).
- Names already learned are kept, so Alpha A's days are unaffected.

### Sandbox or Live, per Python strategy (fork)

- **Each Python strategy now has a mode**, set on its Schedule tab under
  "Where its orders go", and shown on its card in the strategy list.
  - **Sandbox:** every order goes to the Sandbox, whether Analyzer mode is on
    or off. Positions, order book, funds and order status are the Sandbox's
    too.
  - **Live:** orders follow Analyzer mode. With it on, the whole platform,
    this strategy included, is in the Sandbox; with it off, orders reach
    your broker. Analyzer mode stays the master switch.
- **Nothing changes on upgrade.** Every existing strategy is in Live mode,
  which is exactly how strategies behaved before. No migration.
- **How Sandbox mode is enforced.** The script is handed a Sandbox key in
  `OPENALGO_API_KEY` instead of your API key. Every API request that carries
  it is treated as if Analyzer mode were on.
  - A strategy in Sandbox mode cannot switch Analyzer mode.
  - In semi-automatic order mode, its orders are never parked for approval.
    Parked, an order loses its key, and on approval it would have followed
    the platform's switch.
  - The key is derived from your API key, so nothing new is stored, and
    regenerating your API key retires it as well.
- **Refused, so that a position is never left unmanaged:**
  - Changing the mode while the strategy runs. The run keeps the key it
    started with.
  - Leaving Sandbox mode while the strategy holds a Sandbox position. Its
    exits would reach your broker and open real positions.
  - Starting a Sandbox-mode script whose code contains your API key.
- **Not enforced, and why:** a script that ignores `OPENALGO_API_KEY` and
  reaches your real key some other way is not stopped. Entering Sandbox mode
  while holding a position at your broker is warned about, not refused,
  because a broker position cannot be attributed to one strategy. Shadow
  mode is not built yet.
- New in the strategy's environment: `OPENALGO_STRATEGY_MODE` (`sandbox` or
  `live`).

### Sandbox P&L per strategy, and true drawdowns for Sandbox days (fork)

- **Sandbox P&L has a Strategy filter.** Pick a strategy name and every
  card, the date-wise report, positions and recent trades show only what
  that strategy's orders traded. A Python strategy is named beside the name
  its orders carry.
  - The sandbox's end-of-day square-off is counted for a strategy only up
    to what that strategy held. Otherwise an intraday position would show
    as still open.
  - Realized P&L runs from the strategy's own average price, the way the
    sandbox computes the account's. With one strategy trading, its figures
    equal the account's to the rupee.
  - Holdings and the CSV exports cover the whole account, so they are
    hidden while a strategy is selected.
- **Fixed: the Max drawdown of a Python strategy's Sandbox days.** A day was
  recorded the moment it finished, usually before its minute bars were
  stored, so it was marked only at its entry and exit.
  - A winning day read 0.00% even when it had been well down during the
    day. A losing day read as no worse than where it closed.
  - Such a day now shows no drawdown (n/a) and asks Historify for its bars.
    Once they are stored, it is booked again in place: same run, same link,
    true intraday drawdown.
  - Days already recorded are re-marked the first time the tab loads after
    the upgrade. Their net P&L does not change. On the live data, a day
    that ended up 1.09% had been 1.13% below its intraday high.
- **Fixed: max drawdown counts from the capital a run started with**, not
  from the equity left after its first fill's charges. A day that lost
  0.87% read as a 0.86% drawdown. Backtests, which already started from
  their capital, are unchanged.
- Percentages no longer show as "-0.00%".

### Research is part of Python Strategies (fork)

Research is no longer a separate feature with its own strategies and settings.
It adds three tabs to every Python strategy, beside Code, Logs and Schedule:
**Backtest**, **Sandbox days** and **Results**. Research leaves the menu; links
to existing runs still work, and a script's run page links back to its
strategy.

- **One strategy, one set of settings.** Every script in Python Strategies is
  followed automatically: there is no "Add to Research" step any more, and
  nothing to fill in. A backtest asks only for dates and runs on the script's
  own schedule (start, stop, weekdays) and exchange, with the Sandbox's own
  starting capital and intraday leverage. Only the weekdays the script is
  scheduled for are replayed.
- **A backtest finds the script's symbols by running it.** No setting lists
  them:
  - A symbol the script asks for that the backtest does not have is loaded
    from Historify, and the backtest starts again from the first day.
  - A symbol Historify does not hold is downloaded from your broker. The run
    waits, saying so, and then runs again.
  - The bars the script read are kept with the run.
- **Sandbox days are found without a tag setting.** A script's orders are
  recognised by the strategy name they carry. That name is learned from the
  orders placed while the script was running; the host's run logs say when.
  A name seen while two scripts ran together is never assigned to either.
  Learned names are kept, so a day stays recognisable after its run log is
  deleted.
- **Script backtests are much faster.** Each request to the simulated
  OpenAlgo waited 40 ms. A script that polls every 30 seconds took 33 seconds
  per day; it now takes 2.
- **Superseded:** the "Python strategies" panel on the Research page and its
  Add to Research dialog, with its order tag, capital and symbols fields.
  Uploaded Research strategy files and installed strategy packages are no
  longer shown in the menu.
- **Upgrade:** `cd upgrade && uv run migrate_all.py` adds one column,
  `research_script_links.learned_tags`.
- **The Research page is retired.** Every strategy you run is a Python
  strategy, and Research is its Backtest, Sandbox days and Results tabs.
  - The Research page's own parts are gone from the screen: its strategy list
    (installed packages, uploaded strategy files), experiments, deployments,
    the Live panel and the strategy-file upload. Their addresses now lead to
    Python Strategies.
  - A package such as algo-trading is the code a Python strategy imports; it
    does not trade by itself.
  - Each run's and each past session's own page stays, reached from a
    strategy's tabs, so no result is lost.
  - The old Research Sandbox deployments are marked deleted
    (`research_deployments.deleted_at`). Their sessions and records are kept,
    and a deployment with a session still running cannot be deleted.
  - **Upgrade:** adds one column, `research_deployments.deleted_at`.
- **Fixed: the Schedule tab of a running Python strategy is a tab like the
  others.** It used to replace the whole page, tab bar included. It now keeps
  the tab bar, says the schedule can't change while the strategy runs, and
  shows the current schedule.

### Python Strategies status fix (fork)

- **A Python strategy whose schedule is switched off no longer reads
  "Scheduled".** The status ignored whether a schedule was set at all, so a
  strategy taken off its schedule still said "Starts today at 09:00 IST" and
  then never started. It now reads Stopped: "Not scheduled - it will not
  start on its own."
  - Clicking Start on such a strategy turns its schedule back on, as it always
    has.

### Research session fixes and logs (fork)

- **Fixed: a Sandbox session started before 09:15 failed at its first
  decision.** Bars were built from the ticks of the pre-open auction (from
  09:00), which no broker history and no backtest contains:
  - A session started at 09:07 handed its strategies nine bars of the day at
    the 09:15 decision instead of one. Alpha A and RES-1 check their inputs,
    so both refused, and both sessions ended on 2026-10-12.
  - Session bars now cover the trading session only (09:15 to 15:30). They
    are aligned to the open as the broker's history is, so 30-minute and
    hourly bars start at 09:15 and 09:45. Ticks outside the session still
    keep the last price current.
- **A session's first bar is the broker's own candle.** The 09:15 bar is now
  taken from the broker's 1-minute history, as the hosted runtime and every
  backtest have it, instead of being built from ticks:
  - The open is the opening auction's price, and the volume includes the
    auction; a tick stream shows neither. On 2026-10-12, 44 of 49 tick-built
    opens differed from the broker's.
  - It costs one history call per symbol at 09:16, for up to 90 seconds, as
    two sessions share the broker's rate limit at that minute. A symbol whose
    candle has not arrived by then keeps its tick bar.
  - Each stored bar records where it came from. Later bars of the day are
    still built from ticks.
- **See a run's or session's log on its page,** as Python Strategies shows a
  script's:
  - It shows the worker's progress, any error a strategy raised with its
    traceback, and a script backtest's own output.
  - It refreshes every 5 seconds while the run is active. Only the end of a
    very long log is shown.

### Research backtests that just run (fork)

- **A backtest downloads the bars it needs.** It no longer fails on an empty
  Historify:
  - When Historify does not hold a symbol over the window, the first run of a
    scenario asks Historify to download it from your broker: 1-minute bars
    for intraday intervals, daily for daily.
  - The run waits with its progress shown ("Downloading market data from
    your broker: 12 of 49 symbols") and starts when the download ends.
  - If the download fails, the run says so and what to do: log in to your
    broker, or download the bars in Historify.
  - A scenario whose data is already frozen never downloads again.
  - It needs your broker logged in and an API key generated.
- **Strategies get history before the first day.** A backtest now loads 45
  calendar days of bars before its first day (400 for daily bars) and trades
  from the first day itself:
  - A strategy that reads weeks of history before it decides (Alpha A and
    RES-1 read 21 sessions) decides from day one, instead of three weeks into
    the window.
  - The earlier bars are only read. Nothing before the first day is traded or
    counted in the result.
  - The run and experiment pages show the traded days and the history window
    separately.
  - Scenarios made before this release are unchanged.
- **A Python strategy that writes its own files can now be backtested.** A
  replayed script that writes outside its working folder, such as the hosted
  Alpha A writing its audit log to `ALGO_DATA_DIR`:
  - It gets its own copy of each file, made from the live file first, and
    reads back what it wrote. The live files are never changed.
  - Its Telegram and WhatsApp alerts are refused and counted, so a backtest
    never alerts anyone.
  - Verified with the unchanged hosted Alpha A script.
- **A backtested script is now walled in by the kernel.** Before the script
  starts, Linux Landlock limits it to writing inside its own folder and to
  connecting only to its simulated OpenAlgo. That covers compiled code too,
  such as pyarrow or DuckDB writing a file, which Python's own checks could
  not see. The run page says which wall a backtest had.
  - On a kernel without Landlock, only Python-level checks apply. Landlock
    works in the official Docker image on a current kernel.
- **Upgrade:** `cd upgrade && uv run migrate_all.py` adds one column,
  `research_runs.data_job`. Existing runs, scenarios and deployments are
  untouched.

### Research and Python strategies (fork)

Research now works with the scripts in Python Strategies, not only with
installed packages.

- **Upload a strategy as one file.** On the Research page, Upload strategy
  file takes a `.py` file defining `class Strategy` (an `interval` and a
  `decide(ctx)` method). Its file name becomes its key. It backtests and
  deploys like a packaged strategy. Files live in `strategies/research/`,
  beside the Python strategies' scripts and on the same volume, so upgrades
  never touch them. Uploading a file with the same name, with Replace ticked,
  records a new version; earlier versions and their results are kept.
  - The app never imports an uploaded file. A short process of its own checks
    it under the backtest guard, with a 60 second limit.
  - A file that does not build a strategy is refused with what to fix: a
    syntax error and its line, a missing library, a missing class, or a
    network call at import.
  - Not yet possible: removing an uploaded file from the page. Its registry
    row stays either way, like every strategy's.
- **The Python strategies are listed on the Research page** with status and
  schedule. Start, Stop and Cancel start go through the strategy host exactly
  as /python does.
- **Add to Research** makes a script a Research strategy (source "Python
  strategy"). Research never runs it or changes it:
  - **Each version of the script is kept.** Every version of its file is
    recorded by hash and a copy is kept, so the code behind any result can be
    read back after the script is edited in /python.
  - **Its Sandbox trading is recorded.** Each day it trades in the Sandbox
    becomes a run labelled "Python host". Research finds the day's trades by
    the strategy name its orders send (the dialog lists the names the
    Sandbox's orders already carry).
  - **The automatic square-off counts too.** The Sandbox's own square-off
    (`AUTO_SQUARE_OFF`) is given back to the script, but only up to what it
    held.
  - **Costs match its backtest.** They come from the same cost model, so a
    recorded day and a backtest compare like for like.
  - **When a day is recorded.** Once the script has stopped for that day:
    when the Research page is opened, and by a job at 15:45 IST on weekdays.
    A day is never recorded twice.
- **Backtest a Python strategy unchanged.** Backtest on a followed script
  replays history to the same file, one trading day at a time:
  - **One fresh process a day.** Each day starts at the configuration's start
    time and ends at its stop time, as the strategy host runs it.
  - **The script runs on a simulated clock.** `datetime.now()`,
    `time.time()` and `time.sleep()` follow it, so a script paced by
    `time.sleep` replays a day in seconds.
  - **The API is simulated too.** Its OpenAlgo API is answered from stored
    1-minute bars, as analyzer mode would answer at that moment, never with a
    bar from later.
  - **Orders fill as the Sandbox fills them.** Market orders fill at the last
    price. Limit and stop orders fill when a later bar reaches them. Intraday
    positions square off at the Sandbox's default times.
  - **A day that goes wrong does not end the backtest.** The script failing,
    exiting, or running more than 5 minutes of real time on one day is listed
    on the run, and the next day still runs. So is any API call a backtest
    cannot answer, such as option chains or baskets.
- **What a backtested script is refused:** any network connection other than
  its simulated OpenAlgo, and starting another process. At this release,
  writes outside its folder were refused only through Python's own file
  functions, so compiled code could still write elsewhere. The release above
  closes that with the kernel's wall, and gives the script its own copy of
  each file instead of a refusal.
- **Not modelled yet:**
  - The Sandbox's own MIS loss limit.
  - Positions a script carries overnight in a recorded day (each day is
    recorded on its own).
  - Waits that do not use `time.sleep` (`threading.Event.wait`, `queue.get`
    with a timeout), which still take real time.
  - pandas' `Timestamp.now()`, which reads the real clock.
  - A script that sleeps in several threads at once moves the one clock by
    every sleep, so it runs ahead of itself.
- **Refused for a Python strategy:** a scenario mixing it with other
  strategies, stops, targets and portfolio limits (the script places its own
  exits), and a Research deployment (it trades from /python).
- **Upgrade:** `cd upgrade && uv run migrate_all.py` adds one table,
  `research_script_links`.

### Research strategy properties (fork)

- **Record what is known about each strategy version** under Properties on its
  strategy page: the period its model was trained on, and anything else worth
  keeping (the model, its features, notes). A strategy package can declare its
  own training period in `metadata` (`training_start`, `training_end`); one set
  on the page replaces it. Versions themselves are still never edited.
- **Backtests over a training period are marked in-sample** on their run page,
  with the overlap, so a result scored on data the model already saw is not
  read as one it has not. Sessions trade new data and are never marked.
- **Each run keeps the properties as they were when it ran**, in its
  provenance. Properties never change how a strategy runs or a run's identity.
- **Upgrade:** `cd upgrade && uv run migrate_all.py` adds one table.
- **A strategy's scores are kept with its run.** `ctx.record(name, {symbol:
  value})` in `decide` writes a per-symbol panel (scores, predictions,
  features) to a `records` artifact beside the run's trades, hashed, so a
  model's choices can be audited later. Nothing about the decision changes.

### Research production hardening (fork)

- **A session that hits an error is resumed, not abandoned.** Before, an
  unexpected error marked a session FAILED where it stood, leaving whatever it
  held, in the sandbox or at your broker, with nothing managing it. The app
  now restarts it to carry on from its ledger; the last restart only closes
  what it holds. If even that fails, the session ends saying where its
  positions may still be open.
- **A failed stop no longer says it closed your positions.** A session that
  could not close everything names what is still open.
- **A slow warm-up no longer ends a session at open.** Each symbol's history
  now waits up to a minute, and a symbol whose history does not arrive is
  skipped, as a refused one already was, instead of ending the session.
- **Limits:** a backtest stops after an hour of processor time or two hours in
  all (`RESEARCH_MAX_CPU_SECONDS`, `RESEARCH_JOB_TIMEOUT_SECONDS`) and runs
  below the app's priority; at most four sessions run at once
  (`RESEARCH_MAX_SESSIONS`). Each stop says which limit it hit.
- **Telegram alerts** for research sessions (opened, not opened and why,
  completed with P&L, failed and why), refused live orders and the kill
  switch, when the Telegram bot is on and your account is linked.
- **Operations panel** on the Research page: every running worker, its
  memory, run time and heartbeat, and Stop all sessions.
- **Run logs** older than 30 days are deleted (`RESEARCH_LOG_RETENTION_DAYS`);
  results are kept.
- **A backtest cannot reach the network at all**, not only from strategy code.
- **Log lines** carry `session=`, `run=`, `experiment=`, `scenario=` and
  `order=` ids to search by.

### Sandbox MIS loss limit (fork)

The sandbox can now square off intraday positions on a loss, the way a
broker's risk system does, for sandbox sessions that behave like a real
account. Off by default: an install that does not set it sees no change.

- **Set it on the Sandbox settings page** under Intraday Loss Limit, as a
  percentage of capital (`mis_loss_limit_percent`, 0 to 100, 0 = off). With
  Rs 1 Cr and 2%, the limit is a Rs 2,00,000 loss.
- **What counts** is the day's P&L on MIS positions, realized today plus open
  at current prices, checked every 5 seconds. NRML and CNC positions neither
  count nor are closed.
- **When it is reached**, open MIS orders are cancelled and every MIS position
  is squared off with a MARKET order. Until the next session (03:00 IST by
  default) new MIS orders that would open or add to a position are refused
  with the reason; orders that reduce a position are still accepted.
- **Strategies that run in analyzer mode should expect it when it is on:** a
  position can be closed by the sandbox before the strategy's own exit, by an
  order that is not the strategy's.
- **Upgrade:** `cd upgrade && uv run migrate_all.py` adds
  `sandbox_funds.loss_limit_hit_at` and the setting (as 0, off); the app also
  adds both at startup.

### Research Shadow and Live (fork)

A deployment now chooses where its sessions' orders go: the **Sandbox** (as
before), **Shadow** (each order filled inside the session at the latest price,
nothing sent anywhere), or **Live** (real orders to your broker). The
strategies, books, ledger and analytics are the same in all three; only where
the fills come from changes.

- **Live is off until you turn it on.** Set `RESEARCH_LIVE_ENABLED = 'True'`
  in `.env` and restart. It is off by default, and while it is off nothing in
  Research can place a real order.
- **A live deployment needs, every time:** each strategy version allowed to
  trade live on its strategy page; the scenario run in the Sandbox for a full
  day first; a capital limit the scenario fits within; and the deployment's
  name typed to confirm. Every order that adds to a position is checked again
  when it is sent (still allowed, kill switch off, within the limit); an order
  that closes a position is always sent.
- **Fills arrive as order updates**, the way the strategy module hears them,
  so a live session does not poll your broker. An order that has heard nothing
  for five seconds is checked with the broker directly, at most once every
  five seconds, for brokers without an order-update stream.
- **Kill switch** on the Research page: every live session closes its
  positions and ends, and no live session opens until it is released.
- **Check against the broker**: today's live orders and the intraday positions
  Research expects, beside the broker's own. Other trading on the same account
  shows up too, so a difference is something to look at.
- **Shadow beside the real thing**: a session page links to the same scenario's
  session that day in another environment, and a comparison page sets them side
  by side, order by order, with the fill price difference.
- **Orders route through OpenAlgo's own live pipe** (the one the strategy
  module uses), which ignores the analyzer switch for a live session's orders
  and bypasses the Action Center, so an exit is never parked waiting for a
  click.
- **An order whose outcome is unknown** (a crash in the middle of sending it)
  is never guessed at: the session stops trading that symbol, closes the rest
  and says what to check at the broker.
- **Fixed, in every environment:** a session stopping while an entry order was
  still in flight now closes that position too once it fills; before, it could
  be left open. A partly filled order is applied as filled. The session page
  shows whether the sandbox or broker is answering.
- **Upgrade:** `cd upgrade && uv run migrate_all.py` adds three tables and the
  deployment's environment (existing deployments are Sandbox ones).

### Research Sandbox (fork)

A backtested scenario can now be **deployed to the Sandbox**: each scheduled
trading day it trades live market data in its own session, with every order
filled by OpenAlgo's sandbox. Broker orders are off by construction, not by a
setting: switching the platform between analyze and live mode cannot route a
session's order to a broker. Deploy from a scenario on its experiment page.

- **Same strategies, same accounting.** Isolated and shared modes, each
  strategy's own book and ledger, netting and attribution are the backtest's
  own. In shared mode, strategies wanting opposite positions in a symbol cross
  inside the portfolio and send nothing.
- **Scheduled like Python strategies.** Start and stop times in IST on chosen
  days, skipping exchange holidays. "Start today's session now" opens one
  outside the schedule.
- **Live view** of each session: market data status, each strategy's
  positions, orders waiting for the sandbox, last signal and fill, and a
  history of everything that happened. Pause new trades, resume, or close
  positions and stop.
- **Survives a restart.** An interrupted session resumes with its positions
  rebuilt and every order reconciled with the sandbox, without sending an
  order twice; past the exit time it closes its positions instead.
- **If market data stops**, a session pauses new trades or closes its positions
  and ends, as chosen when deploying. **If a strategy fails** (raises an
  error, or asks for something the platform refuses), the session closes its
  positions and ends, naming the cause; it never leaves them in the sandbox
  unwatched.
- **Strategies are held to what the platform gives them.** While strategy code
  runs (its import, its setup, every decision), in a backtest or a session, it
  cannot open a network connection, a database, a process or a thread. A
  strategy that places orders itself, for example through the `openalgo` SDK,
  is now refused: the platform's order API follows the analyzer switch, so
  such an order could have reached the broker. Its session closes its
  positions and ends; its backtest fails with the reason.
- **New API** for these sessions only: `/api/v1/researchsandbox/placeorder`,
  `orderstatus` and `cancelorder`. They act on the sandbox only.
- **Upgrade:** `cd upgrade && uv run migrate_all.py` adds the new tables and
  columns to `db/research.db`.
- **Not yet modelled:** CNC (positions carried overnight); daily bars; shadow
  and live modes. Bars are built from live ticks and will not match the
  broker's own bars exactly. The sandbox account and its margin are shared
  with everything else using the sandbox. Not yet run against a live market on
  a fork build.

### Research backtests (fork)

A new **Research** page (`/research`, in the profile menu) backtests strategies
against bars stored in Historify and keeps every result next to the exact
inputs that produced it. Nothing on it places an order: the backtest process
refuses to load the broker, the sandbox or order placement at all, and strategy
code cannot open a network connection. Backtest and Sandbox processes are not
given the broker's credentials or the app's keys.

- **Strategy versions and configuration versions.** Strategies come from
  installed packages (the `openalgo.strategies` entry point) plus one built-in
  reference strategy. A changed package appears as a new version, and saving a
  changed configuration creates a new version; neither is ever edited, so an
  old run always shows what it ran with.
- **Experiments and scenarios.** A scenario runs one or more strategies either
  **isolated** (each with its own capital and positions) or **shared** (one
  portfolio: orders are netted between strategies, costs are charged on what
  would reach the broker, and each strategy keeps its own P&L). Scenarios in an
  experiment run side by side and are compared in one table.
- **Runs** execute in their own processes, two at a time by default, with a
  memory limit each. One failing scenario does not affect the others. Runs can
  be cancelled, and a run interrupted by a restart is marked failed.
- **Reproducible.** The first run of a scenario freezes its market data; later
  runs replay exactly those bars. Running identical inputs again returns the
  existing result.
- **Strategy lifecycle.** Besides `decide`, a strategy may define
  `initialize`, `on_fill` and `on_session_end`, called at the same points in a
  backtest and in a Sandbox session, and `metadata` may be a method. Each
  strategy instance gets a seed, recorded with the run, and a generator seeded
  with it (`ctx.rng`), so randomness reproduces. A strategy may declare a
  `model_hash` and an `adapter_version`; both are part of its version, and a
  strategy that declares neither keeps its version.
- **Full ledger.** Every run now records each changed strategy answer, each
  target it led to, each square-off the platform forced and each order the
  moment it is decided, beside its fills and trades, and values every position
  held overnight at each day's close (a Sandbox session at each bar). The run
  page shows it all as one ledger, filterable and downloadable as CSV, with a
  reconciliation panel: trades add up to each strategy's result, strategies to
  the portfolio, every order to the fills it was netted from, every cost to the
  books it was charged to, every position to its fills, and every Sandbox order
  to a final state.
- **Portfolio analytics.** Runs report final capital, average and peak
  exposure, buying power used, time in the market and each strategy's share of
  the result. With more than one strategy, the run page shows what sharing a
  portfolio saved (orders avoided, value netted, costs saved), how often orders
  crossed, how often the strategies held the same symbol on the same or
  opposite sides, and how their daily returns correlate. Drawdown and exposure
  are charted. The experiment page sets isolated beside shared for the same
  strategies, and a strategy's page shows how each configuration did and its
  hash.
- **The registry acts.** Each strategy shows its status and its own result in
  its latest run, with Backtest, Deploy, Pause and Stop on its row. Experiments
  take an objective and show whether they are run, running, done or failed.
  Datasets record where their bars came from, how many symbols and the first
  and last bar (the upgrade fills these in from each stored snapshot).
- **Daily portfolio limits.** A scenario may set a daily loss limit and a daily
  profit target (and, through the API, a lock-profit floor). Reaching one
  closes the portfolio's positions and takes no new trades that day, in a
  backtest and in a Sandbox session alike.
- **Engine version 2.** An order's number is now reserved when it is decided,
  in a backtest as in a session, and intents that cross completely inside a
  shared portfolio settle at the decision bar's close instead of the next bar's
  open (a session always did). Rerunning a scenario therefore computes a new
  result instead of returning the old one; runs completed before keep their
  results and their engine version.
- **A resumed Sandbox session replays its day in order**, each bar after the
  fills that settled before it, so a strategy rebuilding its state sees the
  positions it held at the time instead of none.
- **New cost preset:** India intraday (NSE and BSE).
- **Upgrade:** `cd upgrade && uv run migrate_all.py` creates `db/research.db`.
  The app also creates it on start.
- **Not yet modelled:** intrabar stop fills (stops are checked on the bar's
  close), Sandbox and shadow execution of the same strategies, and pruning of
  run logs and artifacts, which are kept indefinitely.
### Fixed

- Sandbox orders could occasionally fail to place with an error, and when
  they did, the order's margin stayed blocked with no order to show for it.
  Two orders on the same day could be given the same order id, more likely the
  more orders an account placed that day. Every order now gets an id no other
  order has. The id keeps its format, the date followed by eight digits.
- A sandbox order that failed to place for any other reason could also leave
  its margin blocked, because the margin was taken before the order was
  saved. The margin is now taken together with the order: either both are
  recorded or neither is, so a failed order never reduces your available
  funds.

### Dependencies

Security updates. No behaviour change is expected. Two actions sit outside
OpenAlgo itself: install your operating system's certificate update when it is
published, and if you build the frontend yourself, use a patched Node.js. Both
are explained below.

- `certifi` 2026.7.22 to 2026.10.19 (GHSA-6q48-6c7w-9gw2, critical). Several
  eMudhra intermediate certificates were created with private keys that can be
  recovered, so whoever recovers one could issue a certificate that passes for
  any website. The new bundle removes `emSign ECC Root CA - G3`, the root that
  signed them; the other emSign roots stay trusted. Every broker and service
  address named in OpenAlgo's code was tested against the new bundle before
  this change, and none stopped working. Nubra uses a different emSign root
  (G1), which remains trusted.
- Broker live-data feeds connect through the operating system's certificate
  store, not certifi, so they are covered by your operating system's own
  `ca-certificates` update rather than by this release. Install it when it is
  published (on Ubuntu: `sudo apt update && sudo apt upgrade`). Docker images
  include it from the first build after it is published.
- `Pillow` 12.3.0 to 13.0.0 (28 advisories, three critical, including heap
  overflows in JPEG and TIFF decoding and argument injection into
  Ghostscript). OpenAlgo's own code does not open images with Pillow; it draws
  the TOTP QR code at account setup, which was tested on 13.0.0. Pillow 13 is
  a major release, and nothing it removed is used here. The optional
  `analysis` group moves to `streamlit` 1.66.1, the first release that accepts
  Pillow 13.
- Node.js for frontend builds: 22.23.4 or later on 22, 24.22.1 or later on 24,
  or 26.12.1 or later, from the October 21 security release (ten advisories,
  including remote code execution in the Brotli decoder). Node 20 is end of
  life and gets no fix, so it is dropped from CI and from `engines`, and npm
  now warns on an unpatched version. Installed servers do not run Node.js: the
  frontend arrives prebuilt, and the Docker image uses Node only to build the
  frontend, on 22.23.4.
- `aiohttp` 3.14.3 to 3.14.5, which also moves `yarl` to 1.25.1. The update
  closes seven advisories: request smuggling, scheme spoofing, a missing
  header timeout and unbounded memory and CPU use on the server side, and
  three in cookie handling on the client side.
  OpenAlgo does not import aiohttp itself; it is used only by the Agent,
  through LiteLLM, when it calls an AI provider. It is now pinned in the
  requirements files, so an existing install upgrades it on its next update
  instead of keeping the old version.
- `follow-redirects` 1.16.0 to 1.16.1 in the frontend lockfile: credential
  headers could survive a redirect to another site. It is not part of the
  built frontend, because browsers follow redirects themselves.
- Frontend development tools: `vite` 8.0.16 to 8.1.6, for three advisories in
  the development server's open-in-editor feature, and `vitest` 4.1.11 to
  4.1.12, for two advisories in its mock handling. The 8.0 line has no patched
  release. Both run only when a developer builds or tests the frontend, never
  on an installed server.
- `GitPython` 3.1.62 to 3.2.1 in the optional `analysis` group
  (GHSA-83vg-56qc-22m7, high): creating a submodule could plant a git hook,
  which then runs code on the next checkout. OpenAlgo never uses GitPython
  itself, and it is not part of a server install.
- **Not fixed:** `braces`, used only by the frontend test tools, still has no
  patched release for GHSA-vfj7-8cjw-p6xm. It never reaches a browser or the
  server.

## [2.0.2.9] - 2026-10-17

### Custom Intervals and Independent Indicator History Release

20 commits since 2.0.2.8, excluding automated frontend build commits and
including this release. Full notes:
[version-2.0.2.9-released.md](releases/version-2.0.2.9-released.md).
This release adds no database migration.

### Highlights

- `/trading` and Historify use openalgo-charts 2.6.7. Add and remove custom
  intervals, collapse interval groups and save favorites shared between charts.
  Each pane keeps its own selected interval. Unsupported choices are disabled.
- Derive compatible intervals from available native data: 7m from 1m, aligned
  2h from hourly candles, and weeks, months and quarters from daily history.
  A source cannot create finer candles than it records.
- Display daily EMA 200 on a five-minute chart using separately requested
  daily warmup and confirmed observations. Historify uses stored daily data
  and preserves gaps when coverage cannot establish a completed period.
- Start, stop and open logs from the strategy editor. Crypto scheduling and
  weekend sandbox P&L snapshots support continuous operation.
- Open charts from orders, trades and positions. Derivative badges apply only
  to derivative symbols. Navigation uses text tabs and overflow under More.

### Reliability and accessibility

- Legend controls stay in place as readings change. Historify opens the
  selected indicator's settings from its legend and retains the searchable
  mobile drawing chooser with shared drawing favorites.
- Historify chart grids stay within the viewport when interval favorites make
  the toolbar wider. Toolbar controls remain reachable by scrolling.
- Chart order modifications preserve acknowledged fields and serialize edits.
  An uncertain result requires a fresh order book before another edit.
- Failed contract refreshes preserve existing symbols; a running download
  cannot be replaced by stale saved data. Broker prices respect instrument
  precision, and market-price protection rejects non-finite prices.
- An additional broker plugin is available. The multi-instance installer
  adds gthread opt-in, memory profiles and port/snapshot fixes.
- The page loader announces status reliably. Broker executor tests inspect
  their own pools, avoiding interference from scheduled jobs.
- Deployment guidance covers isolated Linux setup, broker login, upgrades and
  Live-order network requirements (`b53f85bc6`, #2240).

### Dependencies

- `openalgo-charts` moves from 2.6.4 at the previous platform release to 2.6.7,
  including the previously integrated 2.6.6 fixes. The chart-indicator skill,
  generated API references and user guides are updated.
- MCP SDK 1.30.0 fixes GHSA-84m7-p3x7-pcfv across all Python installation
  paths. The pinned `openalgo` Python SDK remains 2.0.5.
- No new runtime dependency is introduced by the chart integration.

### Contributors

- **@marketcalls** - chart integration and releases, navigation (#2223),
  strategy and crypto fixes, security update, CI reliability and deployment
  guidance (#2240).
- **@Kalaiviswa** - resilient contract refreshes and instrument precision
  (#2235).
- **@varshathT (Varshath Terli)** - additional broker integration (#2193).
- **@Ayush7614 (Felix-Ayush)** - finite market-price protection validation
  (#2052).
- **@samadarsh (Adarsh)** - prevent stale contract loading during downloads
  (#2133).
- **@dhvanilshah2007 (Dhvanil Shah)** - derivative symbol badges (#2171).
- **@rajatdangra (Rajat Maheshwari)** - strategy editor run controls and log
  links (#2199).
- **@aravindgandavadi (Aravind Gandavadi)** - multi-instance deployment options
  and fixes (#2220).
- **@anmoldwivedi89 (Anmol Dwivedi)** - accessible page loading status (#1869).

## [2.0.2.8] - 2026-10-15

### Freeze Limits and Full-Screen Terminal Release

13 commits since 2.0.2.7, excluding automated frontend build commits. Full
notes: [version-2.0.2.8-released.md](releases/version-2.0.2.8-released.md).

**This release requires a database migration.** Run
`cd upgrade && uv run migrate_all.py` after pulling, then restart. The Ubuntu
and Windows updaters and a Docker restart run it for you.

### Highlights

- The NSE index freeze limits move to the values in force from 5 October 2026,
  so large index orders are split into fewer slices, and NIFTYFPI gets a limit
  of its own instead of NIFTY's.
- `/trading` takes the whole screen on openalgo-charts 2.6.4, with a slimmer
  toolbar, a foldable drawing rail, smooth wheel zoom, and Renko and Point &
  Figure settings.
- The agent's tool calls work the first time on questions about several
  instruments, and the `/trading` assistant can place orders behind the same
  approval card as `/agent`.
- A cancelled sandbox closing order no longer credits margin it never blocked.
- Master contract, history and order fixes for Groww, Flattrade, 5 Paisa,
  Firstock and Tradejini.

### NSE index freeze limits from 5 October 2026

NSE circular NSE/FAOP/76693 raised the quantity freeze limits for index
futures and options from 5 October 2026. OpenAlgo splits an order larger than
the freeze limit into several orders, so until this update an install kept
splitting at the old, smaller limits: more orders than needed, slower to
complete, with more room for the price to move between slices.

| Index | Old limit | New limit | New limit in lots |
| --- | --- | --- | --- |
| NIFTY | 1,800 | 3,510 | 54 |
| BANKNIFTY | 600 | 1,440 | 48 |
| FINNIFTY | 1,800 | 3,240 | 54 |
| MIDCPNIFTY | 2,800 | 5,760 | 48 |
| NIFTYNXT50 | 600 | 1,125 | 45 |
| NIFTYFPI | 8,500 | 53,900 | 49 |

**Existing installs run the migration.** `install/update.sh`, the Windows
updater and a Docker restart run it for you; a manual upgrade runs
`cd upgrade && uv run migrate_all.py`, then restarts OpenAlgo.
`uv run migrate_qty_freeze_oct_2026.py --status` shows what it would change.
It only changes a limit that still holds a value OpenAlgo shipped or NSE
published before. A limit an admin set to something else on the Freeze
Quantities page is left alone and listed, so check those against the table
above. New installs get the new limits from `data/qtyfreeze.csv`.

- NIFTYFPI gets a freeze limit of its own. It had no row, and because its
  contract symbols start with NIFTY, its orders were split at NIFTY's limit.
- The API reference examples show NIFTY's new limit of 3,510.

### /trading: a full-screen terminal with a cleaner toolbar and drawing rail

No database migration and no `update.sh` run are needed. Pull and restart
OpenAlgo; the chart is part of the built frontend.

**What changed for traders**

- /trading uses the whole screen. The app's navigation bar is gone from this
  page only; a Dashboard button at the left of the toolbar takes you back, and
  the Live or Analyze badge, the mode switch, the light and dark toggle and your
  profile menu sit at the right of the same toolbar at every screen width, with
  the broker name beside them on wider screens.
- The toolbar is one slim band: borderless controls with thin dividers between
  groups, a chevron on every control that opens a list, and a soft tint in the
  mode's colour on whatever is switched on (violet in Analyze mode). One-Click
  keeps its name at every width and turns red while it is on. The "Chart 1"
  button is gone; with several charts open, choosing which one the toolbar
  drives is in the layout menu, and the chosen chart's frame is highlighted.
- Every icon in the toolbar, the drawing rail, the right rail, the drawing style
  bar and the chart's right-click menu is drawn at one fine line weight.
- The drawing rail shows a small caret on a group of tools when you hover it;
  click the caret to pick another tool of that group. A dot marks a tool held
  for repeated use, and the magnet shows a solid dot for strong and a ring for
  weak.
- Zooming out with the mouse wheel keeps the latest bar at the right edge and
  compresses history beside it, instead of opening a widening gap after the last
  bar. Hold Ctrl (Cmd on a Mac) while scrolling to zoom about the pointer.
- The drawing rail can fold away: the last button hides it and a small tab at
  the bottom left of the chart brings it back. The choice is remembered, and
  tools, drawings and shortcuts keep working while it is folded.
- New chart colours in Live dark, Live light and Analyze mode: a fainter grid,
  clearer up and down candles, quieter volume bars, crosshair labels in the
  mode's colour, and a gradient under the area chart.

### /trading: openalgo-charts 2.6.4

No database migration and no `update.sh` run are needed. Pull and restart
OpenAlgo; the chart is part of the built frontend.

**What changed for traders**

- The mouse wheel and a trackpad zoom the chart in one smooth motion, however
  fast the wheel turns, instead of a jolt per notch.
- A logarithmic price scale fills the chart again. It used to leave an empty
  band under a long series, because its margins were measured in price rather
  than on the log scale.
- The drawing tool icons draw a finer line, and the horizontal ray icon is
  redrawn for it.

### /trading: Renko and point and figure settings, openalgo-charts 2.6.2

No database migration and no `update.sh` run are needed. Pull and restart
OpenAlgo; the chart is part of the built frontend.

**What changed for traders**

- A Renko or Point & Figure chart now has a settings button beside the chart
  type. It opens a short form: the up and down colours, percent presets, the
  box size and how it is measured (an absolute price, a percent of price, a
  multiple of the ATR, or a percent of the ATR), the ATR length, the reversal
  for point and figure, and whether the boxes follow the close only or each
  bar's high and low.
- Renko bricks can now be sized from price or from the ATR, and built from
  the high and low. Point and figure gains the percent-of-ATR box. The same
  options also appear in Chart settings under Price, and the two always agree.
- A choice is kept for that instrument and chart type, the way the box size
  already was, because a box is a price: a 30 point brick chosen on NIFTY would
  draw nothing on a 100 rupee stock. Reset to defaults in the form goes back
  to the box sized from the instrument's price.
- The range buttons under the chart (1D, 5D, 1M and the rest) and Go to no
  longer say older history cannot load when the only gap before the loaded
  bars is a weekend, a holiday or the hours before the market opens. A month
  that was whole used to be reported as cut short on the days a month back
  fell on a Sunday or a Monday.

**Dependencies.** `openalgo-charts` 2.6.0 to 2.6.2. Nothing changes for a
custom chart indicator: no built-in id was added or removed, and the
chart-indicator skill's index and examples pass on 2.6.2.

### Agent: reliable tool calls on /agent and /trading

No database migration and no `update.sh` run are needed. Restart OpenAlgo after
pulling.

**Questions about several instruments now work the first time.** Asking for
the history of TCS and INFY, the news on BHEL and RELIANCE, or expiries for
crude, gold and silver used to fail every tool call and only succeed after the
model gave up and asked one instrument at a time. The ChatGPT subscription
models (and any model that reaches LiteLLM through its Responses bridge) send
the details of several calls at once in a form LiteLLM 1.104.0 dropped; the
agent now recovers them.

**What changed for traders**

- The `/trading` chart assistant can place orders, with the same approval card
  as `/agent`, when **Allow the agent to place, modify and cancel orders** is on in
  `/agent/config`. With it off, nothing changes: the panel offers no order
  tools.
- An approval card for an order whose details did not arrive (symbol,
  quantity and so on) can no longer be approved; reject it and ask again.
  Cancel-all and close-all, which take no details, are unaffected.
- The agent accepts far more ways of saying the same thing: dates such as
  `09-10-2026` or `today`, intervals such as `1d`, `daily` or `5min`, expiries
  such as `28-OCT-26` or `2026-10-28`, `NSE:INFY` style symbols, `call`/`put`,
  `INTRADAY`/`DELIVERY` and `SLM`. History and charts default to daily candles
  over a recent range when no dates are given.
- Weekly and monthly candles work on brokers that only serve daily ones: the
  agent builds them from daily candles and says so.
- NIFTY or SENSEX named on NSE or BSE is moved to its index exchange for option
  chains, option symbols and option charts, as it already was for quotes.
- The agent can write an OpenScript study or strategy and a Flow workflow,
  guided by the `openscript` and `flow-builder` skills in `.claude/skills/`,
  which it reads live, so edits to those files apply on the next message. An
  OpenScript it saves is stored as source and compiles when you open it in the
  `/trading` editor; it will not overwrite a script you have already compiled.

**Now refused or reported differently**

- Closing a position the broker reports as flat now says there was nothing to
  close and to check the position book, instead of reporting success. Several
  brokers read every position as flat, so the old success message could be
  wrong.
- An order on an index exchange (NSE_INDEX, BSE_INDEX) is refused with the
  exchange its future or option trades on.
- A price sent with a MARKET order, or a trigger sent with a LIMIT order, is
  still refused rather than silently dropped, because the approval card would
  otherwise show a different order from the one sent.

**Not modelled, or deliberately absent**

- External data over MCP is built but no server is registered. The NSE MCP
  servers were tried and removed because they repeatedly timed out. The
  External data section stays hidden on `/agent/config` until a server is
  added.
- The order risk check still charges a buy its full value, so a margin order on
  NFO, BFO, MCX or an intraday equity order can be refused when funds are short
  of the full notional.
- Web search requests now run on the web server's own event loop under the
  default eventlet worker, which removes a way they could stall the server.

### Sandbox

- Cancelling a sandbox order that reserved no margin, such as one closing an
  open position, no longer releases a recalculated margin and raises available
  funds by an amount that was never taken (#2207).

### Brokers

- **Groww** - SL and SL-M orders use Groww's documented order types and SL
  orders carry their limit price; cancel and modify report success only when
  Groww confirms; the order book and trade book read every page, map the
  exchange correctly (stocks such as ICICIBANK were shown as NFO), cover every
  Groww status and no longer invent trades when Groww's trades call fails;
  indices are EQ rows on NSE_INDEX and BSE_INDEX, BSE F&O and NSE commodity
  symbols use the OpenAlgo format, and SENSEX and BANKEX quotes return data
  (#2194).
- **Flattrade** - SENSEX and BANKEX daily charts load (#2196); index rows are
  typed EQ, stale BSE rows with no exchange are dropped, and history skips
  invalid candles, the 09:14 pre-open bar and negative closing-session volume
  that made the chart reject the whole history; a failed master contract
  refresh keeps the existing symbols (#2198); an empty order book is no longer
  logged at info level (#2206).
- **Firstock and Tradejini** - a failed master contract refresh keeps the
  existing symbols and is reported as failed instead of emptying the table
  (#2198).
- **5 Paisa** - duplicate symbol and exchange pairs reduced to one, about 600
  BE-series stocks typed EQ, and a history range with no sessions returns
  nothing instead of today's candle (#2195).
- Option symbols whose underlying contains digits, ampersands or hyphens
  (M&M, BAJAJ-AUTO, 360ONE) are parsed for Greeks, and a symbol with trailing
  text is rejected (#2206).

### Dependencies

- `openalgo-charts` 2.6.0 to 2.6.4. No built-in chart id was added or removed.
- No Python dependencies changed. The pinned `openalgo` SDK stays at 2.0.5.

### Contributors

- **@marketcalls (Rajandran R)** - release management; NSE index freeze limits
  and their migration (#2218); the full-screen `/trading` terminal on
  openalgo-charts 2.6.4 (#2216), Renko and Point & Figure settings (#2215) and
  the restored glyph modules (#2217); reliable agent tool calls and chart
  orders; the two flaky gthread-migration test fixes.
- **@Kalaiviswa** - Groww alignment with Groww's API documentation (#2194);
  5 Paisa master contract and history fixes (#2195); Flattrade BSE index daily
  charts (#2196), master contract, history and refresh safety with Firstock
  and Tradejini (#2198); Flattrade log noise and option symbols with special
  underlyings (#2206); sandbox cancellation of zero-margin orders (#2207).

## [2.0.2.7] - 2026-10-08

### gthread Web Server Release

247 commits since 2.0.2.6, excluding automated frontend build commits, 169 of
them through the gthread branch (#2117). Full notes:
[version-2.0.2.7-released.md](releases/version-2.0.2.7-released.md).

**This release requires a database migration.** Run
`cd upgrade && uv run migrate_all.py` after pulling.

**Ubuntu servers: run `update.sh` once** to install `openscript`, `litellm`,
`agno` and `ddgs`, a browser for Telegram /chart, and to set `.env` and `db/`
back to owner-only.

**Smart orders now refuse when the broker does not answer the position
check.** `/api/v1/placesmartorder` returns an error and sends nothing in that
case, where it used to place the full quantity as if you were flat.

### Highlights

- OpenAlgo can run under gunicorn's gthread worker, a real thread per request
  from a fixed pool of 64, as an opt-in beside eventlet. eventlet stays the
  default and an install that adds nothing to `.env` is left exactly as it is.
  Races that only eventlet's lack of preemption made safe are closed for every
  install.
- The charting terminal moves to openalgo-charts 2.6.0 and OpenScript 0.8.1,
  with a bottom bar, a trading-hours axis, a data window, drawings per symbol,
  a price scale menu, right-click position actions, chart-wide undo and a
  backtest equity view that shows the whole run.
- A smart order no longer doubles or reverses a position when the broker does
  not answer the position check, and updates no longer leave secrets readable
  by every account on the server.
- Fixes for Angel One, Kotak, Zerodha, Fyers, Shoonya, Flattrade, Groww and
  five market data feeds.

### Optional gthread web server

OpenAlgo can now run under gunicorn's gthread worker, which gives every request
its own thread from a fixed pool of 64, instead of eventlet. **eventlet stays
the default.** An install that does not add `OPENALGO_WORKER_CLASS = 'gthread'`
to `.env` keeps its service file, nginx configuration and dependencies exactly
as they are, and an update does not switch anything. How to switch, check that
it works and switch back: [docs/gthread/README.md](gthread/README.md).

- **Ubuntu:** after 23:30 IST, `sudo bash install/switch-worker.sh --to gthread`.
  The script backs up the service file, checks the result and puts the old one
  back if OpenAlgo does not come up. It refuses to restart during the trading
  day unless given `--force`.
- **Docker:** set the line in `.env`, add `stop_grace_period: 45s` to the
  OpenAlgo service in `docker-compose.yaml` (a gthread stop gives open requests
  and running strategies up to 30 seconds, and Docker would otherwise cut it off
  at 10), and recreate the container.
- `OPENALGO_WORKER_CLASS` is the only new setting. The thread count is fixed.

**Further fixes from review.** Historify no longer holds up the rest of
OpenAlgo while it waits to write to its database, cancelling a download paused
on its last symbol no longer leaves it stuck, and a download that finishes
while you pause or resume it is still shown as finished. A sandbox funds change
that fails no longer blocks the sandbox database or saves half of an order
change, and cancelling a sandbox order says so when its margin could not be
released. Under gthread, a Definedge order the broker answered with a rate
limit is not sent a second time, and is not reported as refused before sending,
because it may have reached the broker. The Action Center explains that a
delayed split or basket order may still be sending. The market data service is
started again if its first start fails, and one started while OpenAlgo was
stopping is shut down with it. Chartink tries again to put back scheduled jobs
it could not restore after a restart. The switch script leaves your previous
setup as it was when it cannot back up or write the service file. The guide
now covers each platform and what to check before running continuously.

**What gthread refuses that eventlet waits for.** A request that would wait too
long is answered with a sentence instead: a broker rate limit that would hold a
request more than about 10 seconds (HTTP 429, nothing sent), a second order on
the same symbol still waiting after 30 seconds, a live and sandbox mode change
still waiting after 30 seconds (HTTP 409), and caps on long-lived streams
(live status on the Python Strategies page, remote MCP, agent chats). A Flow workflow whose
Delay and Wait Until steps add up to more than 10 seconds answers at once (HTTP
202) and runs in the background, up to 16 waiting on a Delay and 4 on a Wait
Until at the same time; a refused one is shown in its execution history. The
full list is in the guide above. None of this happens on eventlet.

**Only under gthread, as eventlet already behaved or as the web page already
did:**

- Python strategies that were running when the server stopped are started
  again when it comes back, as after an eventlet restart.
- The Telegram live and sandbox mode buttons start or stop the sandbox engine
  and square-off, as the web toggle does.
- Chartink intraday square-off jobs are put back after a restart, for
  strategies that are switched on, and scheduled starts, stops and square-offs
  still run when they reach a thread up to five minutes late.
- Action Center: approving an order another screen already approved or
  rejected answers 409 with a sentence, and an order the broker pacer refused
  before sending goes back to the pending list to be approved again.
- IIFL: an order write answered with a rate limit is not sent a second time,
  and a cancel or modify whose failure came back inside an HTTP 200 is reported
  as a failure.
- Docker: the container starts the market data service again if it stops
  (after 1 second, then longer if it keeps stopping, up to 30 seconds), and
  stops it within 5 seconds of OpenAlgo stopping. The container's first process
  is now the start script, which passes a stop or an interrupt on to OpenAlgo;
  other signals no longer reach it.

**Changes on every install, eventlet included:**

- The in-process market data client keeps reconnecting after a drop, every 30
  seconds at most, instead of giving up for good on the fifth; it logs a short
  warning every ten failed attempts.
- Telegram: a bot token Telegram rejects is reported in a sentence instead of
  an HTTP status, a check that gets no readable answer from Telegram counts as
  failed instead of storing the token unchecked, and Start while the bot is
  still starting or stopping is refused instead of starting a second copy.
- Force master contract download while the login download is still running
  answers 409 with a sentence instead of starting a second download over it.
  Historify refuses to retry a download that is still running, or was
  cancelled a moment ago and has not stopped yet.
- Action Center: an approval whose send could not be recorded is put back in
  the pending list and the operator is told it was not sent.
- Action Center: an approved order that a restart or crash cut off while it was
  being sent is shown as not confirmed, with a note that it may or may not have
  reached the broker and to check the broker's order book before placing it
  again. OpenAlgo never sends it again, and the page offers no way to. An order
  still being sent is shown as Sending, with no note; only one still unanswered
  two minutes after its approval, longer than any send takes, is shown as not
  confirmed. The All Orders tab lists every order, not only the pending ones.
- Each browser tab keeps one live update connection, shared by every page in
  it. The Action Center, WhatsApp and Historify pages used to open a second
  one, and Historify showed every order alert twice while it was open.
- A sandbox GTT leg whose position has another order in progress fires on the
  next tick instead of holding up every other tick until that order finishes.
- The system report shows the web server, the one `.env` asks for, the request
  threads, where the market data proxy runs and whether it is running. The
  admin Diagnostics page shows the same details in a Web server card, in plain
  words, and its uptime in hours and days. Threads free counts the request
  threads that are idle, and none while requests are waiting.
- The option chain, Greeks, IV, OI, max pain, volatility surface, straddle,
  GEX and Strategy Builder tools, the Arbitrage spread order and the portfolio
  tearsheet download show the server's own sentence when a request is refused
  because the broker is busy or a limit was reached, instead of a generic
  error or a status code. Every other failure shows what it showed before.
- On a stop, the server waits up to 15 seconds for the market data proxy
  process to exit before it exits itself, instead of leaving it to systemd.
- Saving broker credentials refuses a value containing a line break (HTTP 400)
  instead of writing it into `.env` as two lines.
- Jainam XTS and Wisdom: the order book, trade book, positions and holdings no
  longer fail on a server whose Python has no Tk.
- A master contract reload clears the cached option strikes, and an empty
  strike lookup is no longer cached.
- Many races that could double a sandbox fill, a settlement or an alert are
  closed. When requests do not overlap, the outcome is exactly as before.
- Removed `services/telegram_bot_service_fixed.py` and
  `services/telegram_bot_service_v2.py`, which nothing imported.
- Motilal Oswal, Pocketful, Tradejini and Nubra: quote and market depth
  requests answer as soon as the broker has sent everything they read, instead
  of always waiting a fixed time. The answers are the same; they come sooner.
- Pocketful: other requests no longer queue behind the market data feed while
  it connects. A quote asked for after the feed dropped is answered from a new
  packet, never from one left behind by an earlier request.
- OpenScript: Stop reports "closed and stopped" only when the run confirms that
  its position was closed. A run that crashed, or was stopped before its
  closing order filled, is still marked stopped, and Stop now says it could not
  confirm the close and asks you to check your positions. A run started before
  this update cannot confirm, so its first Stop afterwards says so even when it
  did close. Before it measures what it holds, Stop now cancels every order of
  the run still working at the broker and counts the fills that came of them,
  so an entry that filled a moment before Stop is closed, and a resting limit
  or stop order cannot fill after the run has gone. If an order will not
  finish, the run keeps running and says which order to check. Two Stops at
  the same moment no longer lose each other's confirmation.
- `install/update.sh` updates an instance made by `install-multi.sh` when run
  from inside it, and restarts that instance's service. It used to treat such
  an instance as a development checkout and never stopped or started its
  service. A server that also has a single install at `/var/python/openalgo`
  keeps updating that one, as before. Run from another OpenAlgo checkout, such
  as a development clone on the same server, it updates that checkout and
  leaves every instance and its service alone, as before.
- Restarting OpenAlgo no longer writes a false error with a traceback from the
  market data client. While OpenAlgo is stopping, the client does not try to
  reconnect. A market data service that is not accepting connections is
  reported as a one-line warning instead of a traceback, and after 12 attempts
  in a row, about a minute, as one error saying that live prices and
  tick-driven stops are not updating until it is back.
- Upstox: when the Upstox login expires overnight, the market data feed no
  longer fills the log retrying a link Upstox has already refused. It writes
  one warning saying to log in to Upstox again, retries quietly, and says so
  when the feed is back after the next login.
- Historify gives new watchlist symbols, downloads and schedule runs their IDs
  from counters kept in its database, so two requests at the same moment can
  no longer take the same ID. The counters are created for an existing
  database by the database upgrade (`upgrade/migrate_historify_sequences.py`,
  run by `migrate_all.py`) and checked again every time OpenAlgo starts. That
  check also moves a counter past IDs an older version used, so going back to
  an older release and returning no longer leaves Historify unable to add
  symbols or store data for new ones. `--status` reports what it would change
  without changing it.

**Going back to an older release.** A service switched to the launcher starts
through `install/openalgo-gunicorn.sh`, which older releases do not contain. Run
`sudo bash install/switch-worker.sh --restore` before checking out an older
revision; it puts the saved service file back and sets `.env` back to eventlet.
Coming back afterwards needs nothing extra for Historify: its ID counters are
checked again on the first start.

**Still not modelled.** The sandbox margin reconcile does not count margin held
by open and trigger-pending orders (unchanged from before).

### Charting terminal on openalgo-charts 2.6.0 and OpenScript 0.8.1

`/trading` moves from openalgo-charts 2.5.1 to 2.6.0, and OpenScript from 0.5.0
to 0.8.1, both the compiler in the browser (`openalgo-script`) and the engine
that runs strategies on the server (`openscript`).

- **Heikin Ashi, Renko, Range Bars and Line Break are formed by the chart from
  the time bars**, so a brick appears the moment the tick that completes it
  arrives, and a tick back takes it away again until the bar closes. They used
  to be rebuilt from scratch on every tick. **Point & Figure and Kagi** join the
  chart type menu. The brick, range or reversal is still sized from the
  instrument's price when the chart opens (about 0.15 percent of the last
  close), and the Price tab of the chart settings now shows it with the
  transform's other options (reversal boxes, lines to break, box size mode). A
  size you set is kept for that instrument and chart type, not for the pane, so
  it never follows the pane onto another symbol. Saved charts and workspaces
  open as before.
- **Replay on these chart types steps through the time bars**, and the bricks
  form as each bar is revealed. The replay starts from the bar that completed
  the brick you picked, and the volume under a brick counts only bars already
  revealed.
- **Compute on.** A study on a transformed chart has a Compute on row in its
  settings: Chart bars (the bricks or candles drawn, as before) or Underlying
  bars (the time bars, each value shown at the brick it was read on). The
  choice is saved with the study and survives a chart type change.
- **A Timeframe row on 29 built-in studies**: the moving averages, Bollinger,
  Keltner, Donchian, Envelope, Supertrend, Parabolic SAR, ATR, RSI, MACD,
  Stochastic, Stochastic RSI, Williams %R, CCI and ADX. It offers Chart interval
  and your broker's intervals; set, the study is computed on the chart's bars
  folded into that interval, a value appears once its period closes and never
  moves, and the legend names the interval (`EMA 9 close 1h`). The broker's
  monthly interval is not offered there, because the chart cannot fold to it.
  A setting the chart refuses, such as a timeframe on a Renko chart's own
  bricks, keeps the study on the chart without drawing it, and says why.
- **Seven new studies**: ZigZag, 52 Week High/Low, Zero Lag EMA, Variable Index
  Dynamic Average, Elder-Ray Index, Schaff Trend Cycle and Volatility Squeeze
  (112 built-ins).
- **Two drawing tools** in a new Volume studies group on the rail: Anchored
  VWAP and Fixed Range Volume Profile (87 tools). Objects panel rows name every
  drawing as the rail does ("Anchored VWAP", "Trend Line").
- **OpenScript studies draw what 0.5.0 could not**: a band whose colour the
  script computes per bar, and every grid a study declares, each in the corner
  its own `position` names.
- **Loads lighter.** The side panels (watchlist, option chain, alerts,
  strategies, scripts) and the chart's forms (alerts, chart settings, study
  settings, study picker, symbol search, order ticket) load when first opened.
  Less JavaScript loads before `/trading` draws its first chart than before
  this update, although the chart engine itself grew.
- An alert on a transformed chart can now fire on several bricks that one bar
  completes, each delivered with its own numbers.
- The chart's right-click menu no longer closes when the toolbar's own row
  scrolls, which could take it away the moment it opened; a scroll that moves
  the chart still closes it.

**OpenScript 0.6.0 to 0.8.1, what a script author meets.** A mode written as
the third argument of `req.timeframe` (or the fifth of `req.symbol`) is now
read; it used to be ignored and run as `"confirmed"`. A `"lookahead"` read in
a backtest reads a higher timeframe bar's final value from its first bar. A few
spellings that compiled are now refused with a code and a fix: an `input()`
inside a field fixed before bar 0 that is not the whole value (OS3025), and a
plot `style` written from an input (OS3026). Results can differ in their final
bits from 0.5.0's, from the engines' exact arithmetic.

**On the server.** A strategy that reads a minute or hour timeframe with
`req.timeframe` now runs; 0.5.0 refused every such program. A daily, weekly or
monthly read, and `session.isLastBar`, are refused at start with a sentence
naming them, because the server cannot answer them yet; before, they would
have read nothing on every bar.

**What to do after pulling.**
- Open and save again, in `/trading`, any OpenScript strategy that writes a
  request's mode positionally. The server runs the program saved with the
  script, which keeps the mode the older compiler gave it.
- On Ubuntu, run `update.sh` once; it installs `openscript` 0.8.1 from the
  requirements.

**Still not modelled.**
- An OpenScript alert that waits for its bar to close is not announced on a
  transformed chart, as before this update.
- A study alert with no frequency judges a bar once, when the bar first
  appears; a crossing later inside the same bar waits for a frequency that
  watches for it (on bar close, or every update). This is the chart's rule on
  every chart type.
- On a transformed chart whose loaded history has formed no element at all,
  the first bar to complete one is not judged by a study's alerts; every bar
  after it is. The chart library fixes this in its next patch.

**Dependencies.** `openalgo-charts` 2.5.1 to 2.6.0, `openalgo-script` 0.5.0 to
0.8.1, `openscript` 0.5.0 to 0.8.1.

### Charting terminal: bottom bar and trading hours

- **A bottom bar under the chart grid**, one for the whole grid, following the
  chart you last clicked. It costs 28 pixels of height in any layout.
  - **Ranges** 1D, 5D, 1M, 3M, 6M, YTD, 1Y, 5Y and All pick the nearest
    interval your broker offers and load the history needed. When the broker
    has less history, a message says from which date the chart starts.
  - **Go to** jumps to a date or a date range, loading older history if it is
    needed.
  - **Auto-fit, Log and Percent** in one click, saved with the chart's settings.
  - **Market status** (open, pre-open, closed, holiday, and when it next opens)
    and a live IST clock, which also opens the timezone choice.
- **The time axis follows trading hours and holidays** from your admin's market
  timings and OpenAlgo's holiday calendar, including MCX's evening session and
  special sessions, with pre-open shaded. Crypto runs round the clock. If the
  timings cannot be read, the chart draws exactly as before.
- Nothing to do after pulling. Saved charts and workspaces open as before.

### Charting terminal: drawing tools

- **The active drawing tool's icon follows the pointer**, so you always know
  what a click will draw.
- **Drawings stay with the symbol they were drawn on.** Switch a chart to
  another symbol and back, and your lines come back. Drawings saved before this
  update move to the symbol each chart was showing, once, by themselves.
- **Copy, cut and paste drawings** with Ctrl+C, Ctrl+X and Ctrl+V, across
  charts and browser tabs, also from the right-click menu. Text boxes, dialogs
  and the order ticket keep these keys.
- **Remove all drawings** asks first and one Ctrl+Z brings them back. Hide,
  lock, delete and select all are in the trash button's menu. Order and
  position lines are never touched by any of these.
- **Eraser** (in the cursor button's menu), and **magnet weak and strong**.
- **A properties bar beside the selected drawing**: colour, thickness, style,
  fill and opacity, extend left and right, Fibonacci and Gann levels, bring to
  front, send to back, duplicate, hide and lock. It floats over the chart and
  takes no space from it.
- **Double-click a rail tool to keep it** until Esc, and each tool group shows
  the tool you last used there.

### Charting terminal: data window, chart states and replay

- **Data window** on the right rail: the bar's open, high, low, close, volume
  and open interest, and every study's values, at the crosshair (or the latest
  bar). It takes width only while open.
- **A chart says what is happening, on the chart.** Loading dots appear only
  when a load takes more than a moment. "No data for SYMBOL on INTERVAL" and
  "Could not load SYMBOL on INTERVAL" cards explain the cause in plain words and
  offer Try again, while the previous chart stays usable. These replace the
  pop-up messages for those cases.
- **Replay:** the start bar's date and time while you pick it, a clock showing
  the replayed bar's date and time in IST, and a step count while a bar forms.
  Esc cancels picking a start bar.
- Zoom and autoscale animations are off when your system asks for reduced
  motion.

### Charting terminal: price scale

- **Right-click the price scale** for its own menu: auto-fit, fit to the main
  prices only, invert, reset, Linear, Logarithmic, Percent or Indexed to 100,
  and move the scale to the left or right.
- **Price level lines with tags on the scale**: previous close, day high, day
  low, bid and ask, each switched on separately (all off by default, so charts
  look as before). Bid and ask come from the depth the chart already receives.
  A level with nothing behind it says "no data" instead of drawing a wrong line.
- **Shortcuts** on the chart under the pointer: Alt+A auto-fit, Alt+L
  logarithmic, Alt+P percent, Alt+1 indexed to 100, Alt+I invert, Alt+R reset.
- A chart whose saved settings had auto-fit off no longer opens on an empty
  scale.

### Charting terminal: right-click actions and chart-wide undo

- **Right-click a study** (its line, its legend or its pane) for its settings,
  Remove, and on a study pane Move pane up, Move pane down and Collapse or
  Expand. The price pane stays on top.
- **Right-click the chart** for Alerts..., and, when the symbol has something
  open: Cancel orders on SYMBOL (n), Close position, Close half and Reverse
  position. Every one asks first, naming the symbol, side, quantity and
  product, and says whether it goes to your broker or, in analyzer mode, to the
  sandbox.
  - Cancel and Close are the same actions as the positions and orders panel.
  - Close half is one market order for half the position in whole lots. It is
    sent only if the position is still what the menu showed.
  - Reverse closes the position, then opens the order ticket filled in for the
    other side. The new position is entered only when you place that order.
    Delivery (CNC) positions are not reversed.
- **Undo and redo for the whole chart** (Ctrl+Z, Ctrl+Y): drawings, studies
  added, removed or edited, pane moves, scale, chart type and interval. Orders
  are never undone.

### Charting terminal: faster everyday work

- **Type on a chart to change it.** A letter opens symbol search with that
  letter typed; a digit opens a small interval box ("5" then Enter is 5m, also
  1h, D, W, M), accepting only your broker's intervals. Fields, dialogs and the
  order ticket keep their keys.
- **Comparisons:** each compared symbol shows its value and change in the
  legend, can be hidden without removing it, and has Retry if its history
  failed. Four scales: Price (on the chart's own price axis), Percentage,
  Indexed to 100 and Own scale. Comparisons saved before this update open as
  Own scale and look exactly as before, because that is how the old "Price"
  drew them.
- **Resize the charts in a grid** by dragging the gaps between them (or with
  the arrow keys); double-click a gap to go back to the layout's sizes. Sizes
  are saved with the layout, and older layouts open at their usual sizes.
- **Clearer button labels** on the toolbar and the rails: the name, the
  shortcut and one line on what it does, also on buttons that are greyed out.
- **Delete asks first** for study templates and saved workspaces, and a study
  template can be updated from the current chart.
- **Download CSV** lets you choose all loaded bars or only those on screen,
  which studies to include, and comparison closes. Pressing Download straight
  away writes the same file as before.
- **Study inputs:** prices and times can be picked by clicking the chart, and a
  number outside the allowed range is explained beside the field.

**Still not modelled.** A saved named workspace keeps a comparison scale only
as Price or Percentage: Price reopens as Own scale and Indexed to 100 as
Percentage. The unnamed grid keeps all four. The chart library's workspace
format gains the other two in its next patch.

### Charting terminal: backtest equity and drawdown

- **A backtest's results now sit right under Run backtest**, above the
  settings, so a run's figures are visible without scrolling.
- **Equity, Drawdown and Trades tabs** under the figures. Each curve gets the
  panel's full chart height, drawn by the same chart engine as the terminal:
  equity is green above the capital the run started with and red below it,
  and drawdown fills downward from zero in red, so the deepest point of a run
  is the lowest point of its chart. The tab you last chose is remembered.
- **The whole run, on one screen.** Equity and drawdown show the full period
  however long the run, compressed to the chart's width with every peak and
  trough kept. Equity uses the chart's whole height on its own range, with a
  dashed "Start" line at the starting capital, and a drawdown strip under it on
  the same dates. Before, a long run on one-minute bars showed only its last
  few hours, squashed against the starting capital.
- **A reversal is one mark.** When a strategy closes one side and opens the
  other on the same bar, the chart shows "Short -2" (or "Long +2") instead of
  "Exit long -1" and "Short -1" stacked on one candle: the position the bar
  ended in, and the units it took to get there. Two entries on one bar and
  exits on their own keep their own marks.
- **Written the way a trader reads them.** The equity axis is in rupees grouped
  the Indian way and compacted to lakh and crore (₹1.08L), the drawdown axis
  is a percentage of the high it fell from, and times are in the instrument's
  hours. A line above each chart says it in words: "Equity ₹1,10,968
  +₹11,400 (+11.45%) from ₹99,568 at the start", "Deepest drawdown -₹2,283
  (-2.09%) on 04 Sept 2026, 09:00". The current-value tag is green above the
  starting capital and red below it.

### Long-running memory and resource cleanup

- The Windows and macOS/Linux Docker runners allow 45 seconds for container
  shutdown, including containers created before the runner update. The gthread
  guide now covers fresh installations and the required post-install switch.
- Bound authentication failure fingerprint storage and the Strategy Module's
  pending order-update work. A slow update worker applies backpressure through
  the existing bounded event bus instead of retaining an unlimited second queue.
- Pocketful reconnects stop the previous heartbeat, share one retry loop, and
  interrupt retry waits on disconnect. Logout during a token read cannot open
  a replacement feed.
- Flow retains failed subscription releases for retry. Delete and deactivate
  return 503 while release is pending, or 409 while the workflow is executing;
  shared Flow subscriptions remain until their last workflow releases them.
- Leaving the WebSocket test page closes its socket and cancels reconnects.
  Master Contract polling stops at completion, permits one status request at a
  time, and aborts that request when the page closes.

### Agent: newer models and four new providers

The Agent's provider and model lists at `/agent/config` come from LiteLLM, which
moves from 1.99.0 to 1.104.0. Nothing to configure: models you have already
added keep working as they are.

- **Four new providers** in the provider grid: Eden AI, Nadir, Qwen Cloud and
  Qwen AI Platform. Each needs an API key from that provider. Eden AI and Nadir
  route to other vendors' models, so they list no models of their own: type the
  model name when you add one.
- **Newer models across the existing providers**, among them Claude Opus 5.5,
  Claude Fable 5.1, GPT-6 Sol, Luna and Astra, Gemini 3.8 Flash, the Grok 4.20
  family and the Qwen 3.8 models. The model picker shows their context window
  and price as before.
- **ChatGPT Plus or Pro**: `gpt-5.5` and the three `gpt-5.6` variants now come
  from LiteLLM itself, with its context windows. `gpt-6-astra` is still added by
  OpenAlgo so the picker shows it even when the server cannot reach GitHub.
- **The model list depends on the server reaching GitHub.** LiteLLM downloads
  its current model list when the app starts and falls back to the list shipped
  with the package if that fails, so a server without internet access shows a
  shorter list. This was already true before this release; it is written down
  now because it explains why two installs on the same version can show
  different models.

### Fixed

- **A strategy's Long, Short and Exit marks stayed on the chart after the
  strategy was removed.** Backtest from the Scripts panel adds the strategy to
  the chart and marks the run's fills on it; removing the strategy took its
  lines away but left the marks. Now removing it takes its marks down too, and
  so does closing the Backtest panel. Under Run backtest, "Clear marks (N)"
  removes them at any time, and "Show trades on chart" (remembered in this
  browser) runs the report without drawing on the chart at all.
- **The assistant could fail part way through an answer when a reasoning level
  was set on GPT-5.4 or newer models** (#2081), with "Cannot run the event loop
  while another loop is running", and only sometimes. It happened on the
  default web server (eventlet): the library the assistant talks to models
  through ran a second internal loop on the same thread at the wrong moment.
  Those steps now run on a thread of their own, so reasoning at Low, Medium and
  High works on these models. Installs on the optional gthread web server were
  not affected and are unchanged.
- **The assistant on /trading could fail while /agent worked.** The chart
  panel had no model picker, so it always ran the default model. When that
  model's key had stopped working it answered "OpenAI did not accept the API
  key for this model", while /agent kept working on a model picked by hand.
  The chart panel now has the same model and reasoning picker as /agent, and
  the chosen model is remembered in this browser and shared by both. A
  remembered model that is later disabled or removed falls back to the default.
- **An update left your secrets readable by every account on the server.**
  `install/update.sh` opens the whole install with `chmod -R 755` and never
  closed `.env` again, so after each update your `.env` (app keys, broker
  credentials) and the databases in `db/` could be read by any local account.
  This hit every server layout, and since this release also instances made by
  `install-multi.sh`, which the updater now recognises. The updater now sets
  `.env` and every file in `db/` back to owner-only, as a fresh install does.
  Running the updater once fixes an existing server.
- **A service switched to gthread could not start after going back to an
  older release.** The switched service file started OpenAlgo only through
  `install/openalgo-gunicorn.sh`, which older releases do not have, so a
  rollback without `install/switch-worker.sh --restore` first left the service
  restarting in a loop. A service switched from now on starts OpenAlgo on
  eventlet exactly as before the switch when the launcher is missing, and says
  so in the service log. A service switched earlier gets this by running
  `--restore` and switching again.
- **WhatsApp logged out after every restart.** The paired session was saved
  once, at pairing, so each restart brought back the pairing-day copy and
  WhatsApp logged the device out a few seconds later. Alerts then failed with
  "WhatsApp is not paired or not connected" until you paired again. The bot now
  saves its session after each login, every 5 minutes and when OpenAlgo stops.
  A save never brings back a device you unlinked. When WhatsApp does log the
  device out, the /whatsapp page, alerts and Flow's WhatsApp node say so and
  ask you to pair again, and the bot no longer retries the rejected session on
  every start.
- **A smart order could double or reverse a position when the broker did not
  answer the position check.** A smart order reads your open position from the
  broker, compares it with the position size you asked for, and places the
  difference. On every supported broker, a read that failed (a network error,
  an expired session, the broker answering with an error, a reply that could
  not be read) was taken to mean "no position". The order was then sized as if
  you were flat: an entry or a flip placed its full quantity on top of the
  position you really held, and an exit reported "no open position" and closed
  nothing. Now a failed read sends no order and answers "OpenAlgo could not
  read your open position from your broker, so no order was sent. Check your
  positions and try again.", with your broker's name in it. An empty position
  book is still read as flat, and a read that works places exactly the order
  it placed before. An error from the broker is read as an empty book only
  on brokers that answer an empty book with an error message, and only from
  that message: on Dhan, Zerodha, Upstox, Angel One and Fyers, among others,
  an error always refuses. On IndMoney and Groww, an F&O read that
  fails refuses F&O smart orders while equity smart orders go ahead. On
  Alice Blue, "Failed to retrieve the position book" now refuses, the same as
  its code EC919. This covers `/api/v1/placesmartorder` and everything that
  calls it (TradingView and other alerts, the order nodes in Flow that place
  a smart order, Python strategies), and the close button on the Positions
  page. Sandbox mode is not affected: it reads positions from the sandbox.
  Not changed by this fix: a check that only reads your position and places
  nothing (`/api/v1/openposition`, and the Open Position and Position Check
  nodes in Flow) still reads a failed read as no position on most brokers, so
  do not let such a check decide an order while your broker is not answering.
  On CompositEdge, 5 Paisa (XTS), IIFL, Wisdom Capital and Groww the smart
  order reads every position as flat even when the read works, so on those
  brokers do not rely on a smart order to adjust or close a position you
  already hold until that is fixed separately. Nothing to do after pulling.

- **Ubuntu installs on 2.0.2.6 could not run OpenScript strategies or the
  agent.** `requirements-nginx.txt`, which `install.sh`, `install-multi.sh` and
  `update.sh` install from, was missing `openscript`, `litellm`, `agno` and
  `ddgs`. The OpenScript editor worked, but running a strategy on the server
  failed, and so did the first agent chat, while the site itself looked
  healthy. After pulling, run `update.sh` once more: it installs the four
  packages and changes no version you already have. Docker and the development
  server were not affected. `requirements.txt` gains the same four, and a CI
  test now fails whenever `pyproject.toml` has a library the requirements files
  lack.
- **Telegram /chart never drew a chart on most Ubuntu servers.** It answered
  "Failed to generate charts" every time. The images are drawn by a headless
  Chrome or Chromium running as the OpenAlgo service account, and the install
  scripts set up Ubuntu's `chromium-browser`, which installs a snap. A snap
  cannot start as a service account (it needs a home the account can write),
  so every render failed with "The browser seemed to close immediately after
  starting". `install.sh`, `install-multi.sh` and `update.sh` now install
  Google Chrome on amd64, or the distribution's own Chromium where it is a real
  package (Debian, Raspberry Pi OS, Fedora, EPEL, Arch), and never the snap.
  After pulling, run `update.sh` once: it installs a working browser if the
  server has none, and changes nothing if it already has one. On arm64 Ubuntu
  no packaged Chromium can run as a service, so /chart still cannot draw there;
  use Debian, Raspberry Pi OS or the Docker install. Docker installs were not
  affected.

### Brokers

- **Angel One:** an empty or unreadable order response is recovered from the
  order book by its order tag instead of being reported as a rejection, and is
  never resent; history requests use IST windows (#2176).
- **Kotak:** order tags for the September 2026 API (#2145), then a unique tag
  per order, since a fixed one rejected every order after the first (#2178,
  #2177).
- **Zerodha:** in-flight statuses such as `OPEN PENDING` and `TRIGGER PENDING`
  read as open instead of inheriting the previous order's final status (#2185);
  blank master contract names are filled from the trading symbol (#2123).
- **Fyers:** TBT 50-level depth indexed by level (#2122), the TBT socket's
  credentials and the published index names (#2139, #2140), index and
  government bond rows typed as EQ (#2124), and the existing symbols kept when
  a download fails (#2108).
- **Shoonya:** NSE stocks appear in symbol search again (#2164), and invalid
  history candles are repaired so intraday charts load (#2154).
- **Flattrade:** basket margin reported after hedging (#2156).
- **Groww:** position prices reported in the rupees Groww sent (#2173).
- **Feeds:** Firstock, Pocketful and RMoney subscriptions batched and a
  Pocketful watchdog (#2176), a data-stall watchdog for 5 Paisa XTS (#2155),
  and HDFC Securities publishing every subscribed mode (#2124).
- **Dhan sandbox:** well-formed candles so the chart loads, and an empty
  history instead of a crash (#2114, #2057).
- The navbar no longer overflows between the xl and 2xl breakpoints (#2119).

### Dependencies

Security updates for every open advisory. Nothing to do beyond the usual
update; no behaviour change is expected.

- `PyJWT` 2.13.0 to 2.15.1 (HMAC key validation, JWKS fetching, malformed and
  deeply nested tokens). OpenAlgo itself calls none of these: its remote MCP
  tokens are signed and checked with `joserfc`.
- `tornado` 6.5.8 to 6.5.10.
- `urllib3` 2.7.0 to 2.8.0.
- `axios` 1.18 to 1.20.0 in the frontend.
- `litellm` 1.99.0 to 1.104.0, for the Agent. See *Agent: newer models and
  four new providers* above.
- `Werkzeug` 3.1.8 to 3.1.9. On a Windows install, a request for a static file
  named after a Windows device with a trailing colon (`nul:`) got past the path
  check every file route relies on; 3.1.9 refuses it. Linux and Docker installs
  were not affected.
- `multidict` 6.7.1 to 6.9.1 (a memory reference leak in set operations on
  header views). It is now pinned in the requirements files, so an existing
  install upgrades it on the next update rather than keeping the old one.
- Frontend: `probe-image-size` 7.4.0 and `source-map-js` 1.2.2 (CPU
  exhaustion from crafted input), `postcss-selector-parser` 7.1.6, and `katex`
  0.18. KaTeX is a dependency of the chat UI library that OpenAlgo never loads,
  so no page changes.
- Frontend code editor: `@uiw/react-codemirror` and `@uiw/codemirror-themes`
  4.25.4 to 4.25.12, with the CodeMirror 6 core they sit on (`view` 6.43,
  `state` 6.7, `language` 6.13). These draw the strategy editor and log viewer
  at `/python`, and the JSON views in Playground, Analyzer, Logs, TradingView
  and GoCharting. Nothing changes on screen.
- **Not fixed:** `braces`, used only by the frontend test tools, has an open
  advisory (GHSA-vfj7-8cjw-p6xm) with no patched release yet. It never reaches
  a browser or the server.

### Contributors

- **@marketcalls (Rajandran R)** - release management; the gthread web server
  (#2117) and its audit, race fixes, refusals and guide; the charting terminal
  on openalgo-charts 2.6.0 and OpenScript 0.8.1 (#2162) and its bottom bar,
  drawings, data window, price scale, right-click actions, undo and backtest
  equity; the smart order position read fix; OpenScript Stop confirmation;
  install fixes (#2115, #2144, #2165, #2166); WhatsApp session persistence
  (#2167); agent fixes (#2081) and LiteLLM 1.104.0; dependency security
  updates.
- **@Kalaiviswa** - Angel One, Firstock, Pocketful and RMoney (#2176); Zerodha
  (#2185, #2123); Kotak order tags (#2145) and the 5 Paisa XTS watchdog
  (#2155); Shoonya (#2164, #2154); Flattrade basket margin (#2156); Fyers and
  HDFC Securities (#2139, #2140, #2124); the Historify gthread audit (#2142);
  Dhan sandbox candles (#2114).
- **@vibecoding-skills (Harsh Dattani)** - Groww position prices (#2173);
  Fyers symbols kept on a failed download (#2108).
- **@arsalanansari17** - a unique Kotak order tag per order (#2178).
- **@Azhagesan-dev (Azhagesan)** - Fyers TBT 50-level depth (#2122).
- **@samadarsh (Adarsh)** - the navbar overflow fix (#2119).

## [2.0.2.6] - 2026-09-23

### OpenScript and Chart Alerts Release

48 commits since 2.0.2.5, excluding automated frontend build commits. Full
notes: [version-2.0.2.6-released.md](releases/version-2.0.2.6-released.md).

**This release requires a database migration.** Run
`cd upgrade && uv run migrate_all.py` after pulling.

**Zerodha MCX quantity is now in units.** A script sending MCX orders through
`/api/v1/` on Zerodha must send 100 for one lot of CRUDEOIL, not 1, as on every
other broker. Re-download the master contract after upgrading (#1998).

### Highlights

- OpenScript arrives on `/trading`: a language for studies and strategies,
  written in a panel on the chart, compiled on every save, backtested in the
  browser beside the editor, and run on the server as one deployment per
  instrument and interval, with Pause, Stop and restart. A script can only name
  what the language gives it, so it has no way to make a network call or reach
  into the page.
- Chart alerts reach somebody who is not looking at the chart: a sound, a
  desktop notification, Telegram or WhatsApp chosen per alert, a log that
  survives the tab being closed, and firing when the price is reached rather
  than when the candle closes.
- The charting terminal moves from openalgo-charts 2.2.0 to 2.5.1, with chart
  arithmetic over instruments, saved workspaces, comparisons, replay and open
  interest studies.
- An unconfigured freeze quantity no longer refuses every scalping order on
  MCX, BFO and CDS, and five Noren-based feeds that could go silent while still
  answering heartbeats now reconnect.

### Added

- Scripts panel on the `/trading` right rail for writing OpenScript studies and
  strategies. Every save compiles and shows the diagnostic's code, line and fix
  against the line. Scripts live in `strategies/openscript/`, gitignored and
  inside the Docker volume, and are served as plain text, never as JavaScript.
  A study written here has its own section in the indicator picker, and its
  legend row opens its source.
- Backtest a strategy from the right rail, in the browser, on the chart's own
  instrument and interval, with equity and drawdown on one time axis.
- Run a compiled strategy on the server. Orders go through the platform's own
  order path, so the platform-wide analyzer setting decides where they go; a
  run whose destination changes while it holds a position stops and names what
  is open.
- Deploy one strategy on many instruments. Pause ends the process and leaves the
  position; Stop closes what the run holds and then ends it. A strategy left
  running comes back after a restart.
- Choose per alert how to be told: a sound and a desktop notification, both on
  by default and neither leaving the machine, and Telegram or WhatsApp, both off
  unless asked for. A channel that refuses names itself and the others still go.
- Fill values into an alert's message from the bar that fired it: `{{ticker}}`,
  `{{price}}`, `{{close}}`, `{{interval}}` and seven more. A placeholder spelled
  wrong is left as typed rather than blanked.
- Keep the alert log after the tab is closed. Each row names the channels that
  accepted the message; firings are kept for 90 days and Clear empties the log.
  Alerts are still evaluated by the chart that is open.
- Make an alert by right-clicking the chart at the price to watch: it is created
  there and then, once-only, on the instrument's tick. The toolbar's Alerts
  button opens the form for one that needs a condition, a trigger or an expiry.
- Chart arithmetic from the symbol search: `NIFTY/RELIANCE`,
  `2*CE25000 - CE25200` or a straddle as one live series. A computed chart is
  never tradeable.
- Saved chart workspaces, study templates, comparison symbols on price or
  percentage scales, replay across one chart or all of them, CSV export of the
  displayed bars and studies, and open interest studies (#2077).
- Delete or Backspace removes the drawing or alert under the pointer, taking an
  alert last because its line spans the pane.
- `average_price_basis` on a Kotak carried-forward position whose average is
  the overnight valuation rather than an entry price (#2061).
- A broker QA audit suite of 364 checks, run in sandbox and live modes (#2074,
  #2089).
- An `openscript` Claude Code skill that installs a script only after the
  pinned compiler accepts it, with three CI gates keeping it in step.
- `upgrade/migrate_alert_log.py`, idempotent and supporting `--status`.

### Changed

- Zerodha MCX quantity is counted in units, like every other broker, and the
  adapter converts to Kite's contracts at every boundary. A quantity that is not
  a whole number of contracts is refused rather than rounded (#1998).
- A new alert fires when the price is reached rather than at bar close. Bar
  close is still a field on the form, and an existing alert keeps its setting.
- A fired or expired alert's line is no longer drawn. Its row, state and record
  stay, so a once-only alert cannot fire again after a reload.
- An alert set on one timeframe is visible on the others for the same
  instrument, labelled with its interval and evaluated only there.
- The alert list moved from its modal to the right rail, with a Log tab.
- Dragging the chart pans through price as well as time; the choice is under
  Mouse drag in the Axes tab.
- Alert channels send at the same time rather than one after another.
- `/api/v1/whatsapp/notify` answers `"status": "error"` when a send reached
  nobody. The HTTP code is still 200.
- Historify and Strategy Builder charts are drawn with the OpenAlgo chart
  engine, with indicators, drawings and scroll-back history.
- Kotak history requests are paced at the measured 1 per second.
- OpenScript strategies run on engine 0.5.0, matching the browser compiler.
- Trader-facing wording follows the platform's vocabulary: the One-Click toggle
  says ON, an alert is Active, the trailing-stop readout on `/strategy` says
  trailing or pending. The vocabulary rules are written down in `CLAUDE.md`.

### Fixed

- An unconfigured freeze quantity returned a limit of 1, so the scalping
  terminal refused every order on MCX, BFO and CDS on every broker (#1998).
- The strategy wizard's underlying picker listed company names on cash and
  index exchanges, which resolved to nothing at run start (#1998).
- Zerodha close-all reported success when an exit was refused; it now names the
  symbols still held (#1998).
- Zerodha quotes left out best bid and ask size, so the option chain showed 0
  on every leg (#2045).
- Kotak valued a carried-forward position at the overnight settlement price
  rather than its cost where Kotak sends one (#2061).
- Kotak intraday charts failed with "History contains an invalid candle", and a
  lookback at the five-year horizon failed the whole pull (#2062, #2094).
- Flattrade, Shoonya, Zebu, Tradesmart and Definedge feeds could stay silently
  dead for a session while still answering heartbeats. Market data now has its
  own liveness clock (#2075, #2089, #2094).
- Delta Exchange read history dates as UTC and padded the future with flat
  synthetic bars (#2074).
- A deployment made where another was removed inherited its orders, fills and
  position (#2106).
- Every deployment showed the account's P&L as its own, and switching between
  live and analyzer mode silently stopped every idle strategy (#2103).
- A saved script did not appear in the indicator list until the page was
  reloaded.
- `BAJAJ-AUTO` and other hyphenated symbols could not be searched, picked or
  charted (#2091).
- A candle vanished for a few seconds after it closed.
- A dragged alert was stored at the pointer's raw price and kept a name quoting
  where it used to be.
- The paired WhatsApp owner was told their own username was not linked, and a
  send that reached nobody reported success.
- A chart alert refused by a channel showed a hardcoded guess instead of the
  server's reason.
- A position already squared off showed a Close button (#2064).
- A spoken approval window stayed open after its run was decided, cancelled or
  abandoned.
- `update.bat` misparsed on unescaped parentheses (#2080), and on Windows 11
  without WMIC reported a backup it had not made; `docker-run.bat` sized the
  container at its lowest tier.
- Historify charts crashed on monthly, quarterly and yearly intervals and opened
  empty on a store whose newest candle was days old.

### Dependencies

- `openalgo-charts` 2.2.0 to 2.5.1.
- `openalgo-script` 0.5.0 (npm, the OpenScript compiler), new.
- `openscript` 0.5.0 (PyPI, the OpenScript engine), new. Not yet in
  `requirements-nginx.txt`: on an Ubuntu server install it by hand after
  `update.sh`, as the release notes describe.
- The pinned `openalgo` SDK is unchanged at 2.0.5.

### Contributors

- **@marketcalls (Rajandran R)** - OpenScript on `/trading` end to end: the
  Scripts panel, the backtest panel, the server-side runner, deployments and
  deployment identity, engine 0.5.0 and the `openscript` skill; chart alerts:
  the stored log and its migration, per-alert channels, right-click creation,
  firing at the price and the fired-line option; openalgo-charts 2.2.1 through
  2.5.1; chart arithmetic, the chart workspace (#2077) and hyphenated symbols;
  Historify, Strategy Builder and agent charts on the OpenAlgo engine; Zerodha
  bid and ask size (#2045); Kotak carried-forward valuation (#2061); the
  WhatsApp notify fixes; the spoken approval window; the installer fixes; the
  wording sweep.
- **@Kalaiviswa** - Zerodha MCX quantity in units, with the freeze quantity and
  underlying picker fixes (#1998); Kotak history repair and pacing (#2094,
  #2062); the heartbeat-without-ticks watchdog for Flattrade (#2089, #2075),
  Shoonya, Zebu, Tradesmart and Definedge (#2094); Delta Exchange IST history
  (#2074); the broker QA audit suite (#2074, #2089).
- **@anishkun (Anish kunda)** - no Close button on a position already squared
  off (#2064).
- **@nimchand87** - escaped parentheses in `update.bat` (#2080).

## [2.0.2.5] - 2026-09-14

### Voice Agent Release

29 commits since 2.0.2.4, excluding automated frontend build commits. Full
notes: [version-2.0.2.5-released.md](releases/version-2.0.2.5-released.md).

**This release requires a database migration.** Run
`cd upgrade && uv run migrate_all.py` after pulling.

### Highlights

- The agent at `/agent` gains a third surface beside chat and chart: a spoken
  one. The speech model hears and speaks and decides nothing; every answer it
  reads out comes from the model configured at `/agent/config`, through the same
  toolkits, the same risk guard and the same audit rows a typed question goes
  through. No audio passes through the server.
- Order placement by the agent is now opt-in. It shipped on, so a fresh install
  could reach an order tool by typing a sentence with nobody having chosen that
  (#2036).
- The charting terminal moves from openalgo-charts 2.1.7 to 2.2.0, exposing all
  85 drawing tools.
- The 5paisa XTS, Tradejini and 5paisa feeds survive a full symbol book, and
  Kotak depth payloads stop the trading chart polling REST (#2038, #2042, #2044).

### Added

- Voice surface on `/agent` and `/agent/config`, configured per installation
  with the provider credential stored in the database. `Permissions-Policy`
  relaxes `microphone` to `self` only while voice is enabled; an operator who
  sets `PERMISSIONS_POLICY` explicitly still owns the whole string.
- Every finalised spoken line is recorded under a `transcript` phase and
  rendered in the thread beside the messages a delegated turn produces. The
  first line of a session opens the thread, so a spoken-only exchange is no
  longer unreachable once it ends.
- A voice session with nobody speaking for three minutes hangs up, since an open
  microphone is billed for as long as it is open. The interval is a setting.
- The agent's spoken name defaults to Vega, chosen to sit far from an order
  instruction phonetically. An operator's own name is left alone.
- `upgrade/migrate_agent_voice.py` and
  `upgrade/migrate_agent_voice_phrase_removal.py`, both idempotent and both
  supporting `--status`.

### Changed

- Upgrade `/trading` to openalgo-charts 2.2.0 and expose all 85 drawing tools,
  including advanced channels, pitchforks, Fibonacci and Gann geometry,
  wavefronts and manual patterns. Saved drawing IDs and version 2 documents
  remain compatible.
- Drawing menu labels and glyphs follow the installed package through generated
  metadata, keeping the drawing renderer lazy. Registry checks catch omitted
  tools and stale metadata during future upgrades.
- Notes, balloons, comments, signposts, price notes and tables use the existing
  content editor. Tables explain column separators and multiline row entry.
  Font colours reach the rendered letters; content edits preserve table grids
  and theme defaults. Editors show only controls supported by each tool.
- The TPO chart display defaults to letters rather than letters and blocks. A
  stored choice is kept.
- The Objects button on the `/trading` right rail is a glyph in the same 32px
  box as every other panel, instead of its label spelled down the rail.
- The spoken approval phrase is removed. An order is approved by answering a
  full read-back, decided server-side, rather than by a configured secret word
  that had to be remembered, was read aloud by the speech model, and was written
  to the audit trail in plaintext.
- Every message the voice surface can put in front of someone names the cause
  and the next action in plain words, on the browser half too. No status codes,
  no protocol terms. The rule is recorded in `CLAUDE.md` under Conventions.
- Refresh the custom chart indicator skill and generated API index for 2.2.0.

### Fixed

- Restore **Time Price Opportunity** and **Session Volume Profile** in the
  `/trading` chart-type menu. Both can be selected again, with their existing
  settings, saved layouts, live updates and intraday interval handling.
- A spoken order request resolved the contract and then announced the order
  without calling the tool, so no pause, no approval prompt and no order, while
  the trader had just been told one was on its way.
- The voice surface could not draw. A spoken turn renders on screen exactly as a
  typed one does, so withholding `render_ui` removed the half of the answer the
  surface was designed around. `render_ui` also draws figures the operator
  supplied in their own message, titled so they cannot be mistaken for an
  account.
- The thread sidebar only ever listed chat threads, making every past voice
  conversation unreachable, and a spoken thread rendered typed turns above
  earlier speech.
- 5paisa XTS sent one blocking HTTP POST per symbol, so a 1000-symbol startup
  was 1000 sequential round-trips and every reconnect replayed the book the same
  way. Subscriptions are batched into one request per mode; every LTP and depth
  unsubscribe had been targeting the quote feed, and the tick filter compared an
  int against a string so it dropped every depth tick (#2042).
- 5paisa XTS `unsubscribe()` called `disconnect()` on every invocation, so
  dropping one symbol killed the feed for every other subscribed symbol, with
  nothing able to bring it back (#2042).
- Kotak dropped `ltp` from quote and depth payloads when the price was zero, and
  suppressed the mode 2 publish entirely. The trading chart subscribes depth
  alone for tradeable symbols, so a payload without the key read as "keep
  polling" and nothing could ever clear the REST fallback (#2038).
- Tradejini re-sent the complete symbol list once per symbol change, since a
  subscribe replaces the server-side list rather than appending to it. Feed
  syncs are coalesced into one request per feed (part of #1350, #2044).
- The 5paisa `last_snapshot` cache was never pruned, so it grew for the life of
  the Gunicorn worker and resurfaced stale prices on re-subscribe and across the
  3 AM token rollover (#2044).
- Ctrl+C on the development server printed a scheduler traceback every five
  seconds and needed several presses. Six APScheduler instances were never
  stopped, the websocket proxy thread was non-daemon with its cleanup registered
  through `atexit`, and the health collector slept its whole sampling interval
  in one call.
- The LiteLLM pydantic serializer warning no longer prints on every `chatgpt/`
  plan turn.
- Replace the retired YouTube subscriber badge in the README, and sync SDK pin
  references to 2.0.5 across the API and MCP architecture documentation (#2050).

### Contributors

- **@marketcalls (Rajandran R)** - the voice surface and everything that
  followed it, including order placement made opt-in (#2036), the removal of the
  spoken approval phrase and its audit-trail leak, spoken orders that place
  rather than being announced, drawing from the voice surface, transcripts
  captured and threaded, the idle hangup, the plain-language voice errors and
  the two migrations; openalgo-charts 2.1.8, 2.1.9 and 2.2.0 with the generated
  drawing metadata; TPO and session volume profile restored, the TPO letters
  default and the Objects rail icon; the Ctrl+C shutdown fix; the LiteLLM
  warning filter.
- **@Kalaiviswa** - 5paisa XTS subscription batching and the unsubscribe
  teardown, Kotak `ltp` in quote and depth payloads (#2038), Tradejini feed sync
  coalescing (part of #1350) and the bounded 5paisa `last_snapshot` cache
  (#2042, #2044).
- **@Ayush7614** - SDK pin references synced to 2.0.5 in the documentation
  (#2050).

## [2.0.2.4] - 2026-09-11

### Charting Profiles and Broker Correctness Release

37 commits since 2.0.2.3, excluding automated frontend build commits. Full
notes: [version-2.0.2.4-released.md](releases/version-2.0.2.4-released.md).

### Highlights

- The charting terminal moves from openalgo-charts 2.0.2 to 2.1.7 across four
  engine upgrades, adding TPO and session volume profiles, a per-pane Objects
  panel and the engine's data loading controller.
- The Upstox V3 migration is complete, with CAS data, shared rate limiting and
  WebSocket leak fixes (#2028).
- Kotak market data now streams over SFeed with per-data-centre routing (#2016).
- GTT history appears in the order book, and sandbox GTT no longer reports 501.

### Changed

- `/trading` drawings extend into empty chart space: a trend line, rectangle or
  freehand stroke that reaches past the latest candle or before the first loaded
  bar keeps its preview and commits where it was drawn, instead of disappearing
  mid-gesture. Magnet snapping still requires an actual candle, and saved
  drawings load unchanged.
- Mouse and pen plot drags pan time and price by default. Horizontal-only
  panning remains optional and preserves price autoscale; existing saved
  preferences stay intact. Dragging the time axis left expands candle spacing
  and dragging right compresses it. The bottom controls include Reset view, and
  Axes settings retain the default visible-bar preference.
- The profile entries were removed from the chart type menu, where they did not
  belong, now that profiles are their own studies.

### Fixed

- Upstox reported tick size in paise rather than rupees, so every tick-derived
  value was off by a factor of a hundred (#2026).
- The Upstox synthetic daily candle was stamped in host local time rather than
  IST, placing it on the wrong day for anyone not running in IST (#2030).
- Upstox multiquotes never populated `prev_close`, breaking percentage-change
  reporting wherever it was displayed (#1725).
- Kotak holdings did not report `average_price` (#2001), and tradebook fills
  were keyed on `order_timestamp` instead of `fill_timestamp`, losing per-fill
  `trade_id` (#2007).
- Samco kept reconnecting after a rejected session token (#2035), and a
  Flattrade WebSocket close stalled the reconnect (#1965).
- Groww tradebook prices are reported in the rupees Groww actually sends (#1995).
- Holiday checks now apply the requested date range (#1938).
- The central CORS policy is applied to blueprint decorators, which were
  bypassing it (#1927).
- Ctrl+C on the development server stops the health collector and releases its
  sessions before exit, so a stopped instance no longer keeps writing to
  `health.db` (#2031).
- `/trading` keeps price and volume isolated during replay when a periodic
  history refresh or an older history page completes. Leaving replay restores
  the updated live session. A refresh from an earlier symbol, interval or load
  is discarded, and a destroyed terminal cannot restart its refresh timer.
- Symbol loads that finish after switching instruments or closing a pane no
  longer overwrite the active history or rebuild a destroyed chart.
- Older history pages discard obsolete symbol, interval and chart responses
  without exhausting the new session or releasing another page's loading state.
- Closing a pane during interval lookup no longer starts its WebSocket and
  polling timer after teardown.
- Custom indicators wait for concurrent registration to finish before they are
  added or restored, preventing missing indicators during pane startup.
- Negative Net GEX values are abbreviated with K/L/Cr suffixes (#1911); SIP
  inputs are validated before prices load (#1884); backtester controls are
  labelled for assistive technology (#1877); the Docker installer no longer
  starts a container from a failed build (#2005).

### Security

- Cleared every open Dependabot advisory on the lockfiles. `npm audit` and the
  Python resolve both report no known vulnerabilities.
- GitPython raised to 3.1.62 (advisories through 3.1.58 cover config-injection
  RCE, arbitrary file read and git-directory creation). It arrives transitively
  through streamlit in the opt-in `analysis` group, so it never reaches a
  production install; the floor in `pyproject.toml` keeps the lockfile clear.
- maplibre-gl forced to 6.9.0 for the `DOM.sanitize()` XSS bypass. It is pulled
  in only to satisfy the `plotly.js` peer dependency of `react-plotly.js`; the
  app renders through `plotly.js-dist-min`, so the vulnerable code was never in
  the shipped bundle and is still absent from it.
- svgo raised to 4.1.0 (`removeScripts` sanitizer bypasses), vitest and
  `@vitest/mocker` to 4.1.11 (path traversal via the mocker redirect), and
  colord to 2.10.0 (slow rejection of malformed colour strings). All four are
  build and test tooling, not runtime code.

### Dependencies

- `openalgo-charts`: 2.0.2 to 2.1.7
- The pinned `openalgo` SDK: 2.0.3 to 2.0.5, with `requirements-nginx.txt`
  realigned after it was left a version behind
- `docker/login-action`: 3 to 4.5.2 (#1719)

### Contributors

- **@marketcalls (Rajandran R)** - release management; the charting terminal
  through four engine upgrades, TPO and session volume profiles, the pane
  Objects panel, the data loading controller and replay isolation; GTT history
  in the order book; ordered shutdown on Ctrl+C (#2031); clearing every open
  Dependabot advisory; the `chart-indicator` skill regeneration and its CI gate.
- **@Kalaiviswa** - the Upstox V3 migration and the Flattrade reconnect stall
  (#2028, #1965); Kotak SFeed market data (#2016); the Upstox daily candle
  stamped in IST (#2030); the Samco reconnect loop (#2035).
- **@arsalanansari17** - tradebook fills keyed on `fill_timestamp` with per-fill
  `trade_id` preserved (#2007); Kotak average price on holdings (#2001).
- **@anishkun (Anish kunda)** - Upstox tick size normalized from paise to rupees
  (#2026), and the root-cause analysis on #2029.
- **@linuxsmiths** - Upstox multiquotes never populating `prev_close` (#1725).
- **@nightcityblade** - holiday checks applying the requested date range (#1938).
- **@WilliamK112 (Ching Wei Kang)** - central CORS policy applied to blueprint
  decorators (#1927).
- **@vibecoding-skills (Harsh Dattani)** - Groww tradebook prices in rupees
  (#1995).
- **@srajbr (Samiran Raj Boro)** - negative Net GEX abbreviations (#1911).
- **@siddharthg2309 (Siddharth Gouthaman)** - SIP input validation (#1884).
- **@hafzism (Hafeez)** - backtester control labelling (#1877).
- **@aravindgandavadi (Aravind Gandavadi)** - the Docker installer no longer
  starting a container from a failed build (#2005).
- **@Mr-Neutr0n (hari)** - frontend test coverage for the Footer (#1964).
- **@Pragitics (Pragit R V)** - the strategy-builder Greeks tab awaited rather
  than queried synchronously (#1903).
- **@santhiprakash (Santhi Prakash)** - README quick-contribution example
  aligned with Conventional Commits (#1935).

## [2.0.2.3] - 2026-09-06

### Strategy Module, Agent and Charting Release

217 commits since 2.0.2.2. Full notes: [version-2.0.2.3-released.md](releases/version-2.0.2.3-released.md).

---

### Highlights

- **Strategy Module and RMS at `/strategy`** - multi-leg options strategies with stop loss, target and trailing stop per leg and in aggregate, driven by the live tick feed. Two kinds share one engine: `batch` enters and exits every leg together, `signal` moves one leg per alert, so a TradingView alert can trade a single leg. Kill switch flattens, crash recovery and checkpointing survive a restart mid-run, and the books are served from the broker rather than from stored rows
- **A broker-agnostic risk core in `services/risk/`** - decides stops, targets, trailing and aggregate limits, and performs no I/O of any kind, so it is exercised by golden vectors rather than a running platform. The four defects in the evaluator it replaced are each pinned by a test marked `PORTED DEFECT`
- **Order-path safety** - a claim is written under the same lock that checks it and before dispatch, a fill is matched to its order rather than to its leg, and a caller that has already resolved the pipe says so, so an analyzer toggle mid-run cannot send live exits to the sandbox. A stop whose exits were refused leaves the run open and managed
- **The OpenAlgo Agent at `/agent`** - an LLM assistant wired to OpenAlgo's service layer, reading order book, positions, holdings, funds, quotes, history, indicators, Greeks and payoff diagrams, and placing orders only when the operator turns trading on. Runs on any LiteLLM provider, or on a ChatGPT Plus or Pro subscription by OAuth device flow (#1997)
- **Charting terminal on openalgo-charts 2.0.2** - a bottom dock for orders, positions, trades and GTT across every symbol; one-click trading as an explicit armed mode, off by default; watchlist and option chain side panels; and a chart-side agent panel
- **Kotak Neo historical data** - the plugin previously served none. Now 1m to 30m, 1h, D and W across NSE, BSE, NFO, BFO, NSE_INDEX and BSE_INDEX, as a direct REST integration. MCX and CDS are refused by the broker and error clearly rather than returning an empty series (#2008, #2010)
- **Broker fixes** - Fyers HSM authentication timeout (#1950), Shoonya socket and thread leak (#1988), mstock subscribe recovery (#1983, #1974), Upstox order-type price fields (#1966), Flattrade order socket evicting the feed (#1961)

---

### Charting Terminal

- **One-click trading is now an explicit armed mode, and it is off by default.**
  A click on the chart used to send a live market order with no confirmation and
  no way to switch that off. Disarmed, the same click opens an order ticket
  prefilled with what the chart would have sent. Arming gates new risk only:
  closing a position, cancelling an order and dragging one to a new price work
  either way.
- **A bottom dock shows orders, positions, trades and GTT across every symbol.**
  Working orders and the open position previously existed only as lines on the
  charted symbol. Rows update live from the account order stream and reconcile
  against the broker book. Cancel, modify and per-position close act on one row;
  cancel all and close all sit behind a confirmation. Every write refuses while a
  pane is replaying.
- **A drawing tool can stay armed.** A padlock beside the magnet keeps the tool
  after a drawing instead of returning to the cursor.
- **The Delete key removes the selected drawing**, and brings duplicate and
  arrow-key nudge with it. The host never asked the drawing tier what a key
  meant, so only the rail button worked.
- **Alt+V and Alt+H arm the vertical and horizontal line tools only.** Both were
  bound twice, so one press moved a grid line and armed a tool. The grid stays on
  the toolbar button and the right-click menu.
- **A double-click on the chart no longer resets the view.** Reset fits every
  loaded bar, which lands on the oldest one and woke the history loader, so the
  gesture quietly fetched another page. It now maximizes the pane under the
  pointer, and a second press puts the stack back. Reset stays on the toolbar
  button, the right-click menu and Home. Double-clicking a text drawing still
  opens its editor.
- **Upgraded to openalgo-charts 2.0.2** from 1.9.2. Drawings saved by the old
  version are upgraded on load, with their text, styling and Fibonacci ratios
  intact.
- **CRYPTO is treated as a derivative segment**, so a Delta Exchange contract is
  offered NRML rather than CNC and takes quantity in lots.
- **The user guide gains a chapter for the terminal**, covering one-click, the
  dock, drawing tools and every keyboard shortcut:
  [32 - Charting Terminal](userguide/32-charting-terminal/README.md).

### WebSocket Proxy

- **A depth subscription is read under either key.** The proxy read the requested
  book depth from `depth` only, while the chart library sent `depth_level`, so a
  client asking for 20, 30 or 50 levels was served 5 with no error.

### Brokers

- **Kotak Neo serves historical data.** `get_history` was a placeholder returning
  an empty frame and the interval lists were empty. Now 1m, 3m, 5m, 10m, 15m,
  30m, 1h, D and W across NSE, BSE, NFO, BFO, NSE_INDEX and BSE_INDEX, as a
  direct REST integration on the shared pooled client rather than an SDK wrapper.
  Paced at four requests per second against a measured ceiling of five, with an
  empty range recognised as a 400 fault rather than treated as a failure
  (#2008, #2010).
- **MCX and CDS have no Kotak historical data.** The broker refuses both segments
  outright, so the request errors clearly instead of returning an empty series
  that would read as a market holiday. Quotes, depth, orders and streaming are
  unaffected.
- **Kotak account data** - positions backfill LTP via batched multiquotes
  (#1973), realized P&L is reported for fully-closed positions (#1971),
  `availablecash` reports cash only (#1955), and the scripmaster fallback check
  uses a ranged GET instead of HEAD (#1730).
- **Fyers** HSM WebSocket authentication timeout resolved (#1950).
- **Shoonya** abandoned WebSocket clients no longer leak sockets and threads
  (#1988), and `get_history` raises on session errors instead of returning an
  empty success (#1952).
- **mstock** recovers dropped subscribes and stands down on dead tokens (#1983),
  with corrected order handling and the one-off quote socket closed on every exit
  path (#1974).
- **Upstox** sends price and trigger price only where the order type allows
  (#1966).
- **Flattrade** order socket no longer evicts the market-data feed (#1961).

### Dependencies

- **New**: `litellm==1.99.0`, `agno==3.0.5`, `ddgs>=9.16.0`, all for the Agent
- `openalgo-charts`: **1.8.2** to **2.0.2**
- Docker base images moved from EOL bullseye to trixie (#2004)
- npm and pip advisories flagged by Dependabot patched (#1968)
- The pinned `openalgo` SDK stays at **2.0.3**

### Contributors

- **@marketcalls (Rajandran R)** - release management; the Strategy Module and RMS including the risk core, signal mode, webhook, scheduler, crash recovery and order-path safety (#1976); the OpenAlgo Agent with ChatGPT subscription support (#1997); the charting terminal upgrade to openalgo-charts 2.0.2 with the bottom dock, armed one-click trading and side panels; Kotak Neo historical data (#2008, #2010); retirement of the legacy `/strategy` module
- **@Kalaiviswa** - Fyers HSM authentication timeout (#1950); Shoonya socket and thread leak (#1988) and `get_history` session errors (#1952); mstock subscribe recovery (#1983) and quote socket cleanup (#1974); Upstox order-type price fields (#1966); Flattrade order socket and Kotak multiquote batching (#1961); Flow strike offsets and QA fixture cleanup (#1953); underlying picker on cash exchanges (#1989); Kotak follow-ups (#1985); Dependabot advisory patches (#1968)
- **@arsalanansari17** - Kotak LTP backfill via batched multiquotes (#1973), realized P&L for closed positions (#1971), `availablecash` as cash only (#1955), ranged GET for the scripmaster check (#1730)
- **@aravindgandavadi (Aravind Gandavadi)** - Docker base images from EOL bullseye to trixie (#2004)

## [2.0.2.2] - 2026-08-29

### Stability and Security Release

143 commits since 2.0.2.1. Full notes: [version-2.0.2.2-released.md](releases/version-2.0.2.2-released.md).

---

### Highlights

- **The eventlet boundary closed** - the "first order works, next one hangs the app" reports (#1402, #1473, #1569) were four defects: a real thread contending on a green lock, a green logging handler lock, `PRAGMA busy_timeout` waiting inside C while holding the hub, and `run_coroutine_threadsafe` never waking its caller
- **Broker credentials swept out of the logs** - 73 bare `logging.getLogger()` call sites bypassing redaction across 30 plugins, credentials interpolated into messages in 12 plugins, 35 sites leaking a secret inside a URL, payload, headers dict or exception message, and a defect in the `Bearer` pattern itself
- **Dhan symbol mapping routed orders to the wrong instrument** - 8,642 security ids resolved to two contracts each, and equity symbols ignored `SEM_SERIES` so an order could reach a warrant (#1929, #1930)
- **User chart indicators, loaded at runtime** - drop a `.js` file in `strategies/indicators/` and it appears in the `/trading` picker. No build step, no Node.js, no restart (#1923)
- **Motilal Oswal repaired and modernised** - every endpoint on its documented version, smart orders that can see a position, and four WebSocket leaks closed (#1912)
- **GTT extended to Angel One, Fyers and Upstox** (#1922)
- **Flow nodes stop acting on data they do not have** - conditions answered on failed broker reads, an errored condition settled a gate into a real order, and `httpRequest` had two injection paths
- **A fresh install clones 20 MB instead of 276 MB** - 165 MB of committed compression artifacts removed and all clone paths made partial (#1896, #1897, #1898)

---

### New Features

- User chart indicators in `strategies/indicators/*.js`, served by `blueprints/custom_indicators.py` and loaded after the built-in tier, with in-browser validation (#1923)
- Charting terminal: market replay, a settings dialog rendered from the engine schema, chart sync groups, a warm-load history cache, drawing undo and redo, and an indicator browser with categories, favourites and recents
- GTT order support for Angel One, Fyers and Upstox, each registering itself by shipping `api/gtt_api.py` plus `mapping/gtt_data.py` (#1922)
- Every Flow order field accepts a `{{reference}}`, not just `symbol`
- Flow schedule trigger exposes its market-hours window and calendar exchange; interval schedules anchor to the clock with `FLOW_INTERVAL_ALIGN_OFFSET`
- Flow supports MCX commodity options and leg-by-leg multi-leg baskets (#1904)
- Flow defaults to NRML on NFO, BFO, CDS, BCD, MCX, NCDEX and NCO rather than storing MIS on every node (#1909)
- TradeSmart tags placed orders as `openalgo` and gives quotes their own 100/sec budget (#1928)
- Motilal Oswal order-update WebSocket adapter, bringing `_BROKER_FACTORIES` to 17 (#1912)
- `chart-indicator`, `flow-builder` and `verify` skills

### Stability Fixes

- Four eventlet boundary crossings fixed via `utils/real_threading`, `Handler.createLock` patching, a green-thread callback drain and a Python-side SQLite lock retry (#1402, #1473, #1569)
- Subscribe acks resolve immediately instead of waiting out a 12-second timeout; proxy error replies now echo `request_id`
- Motilal Oswal: market-data socket pooled per session, cold-start registration race, duplicate poll threads and unbounded tick caches (#1912)
- Dhan `unsubscribe()` reaches the broker instead of only clearing local tracking; `dhan_sandbox` stops sending the invalid `RequestCode: 0` (#1924)
- A silent feed logs at debug rather than warning every two minutes outside market hours
- Test suite database isolation no longer depends on module import order

### Security Fixes

- Broker loggers routed through `get_logger` so `SensitiveDataFilter` applies: 73 call sites in 60 files across 30 plugins
- Credential values removed from log messages in 12 plugins, and from URLs, payloads, headers dicts and exception messages at 35 sites in 15 plugins (#1854, #1855)
- `SensitiveDataFilter` Bearer pattern extended to composite credentials, `cookie` added to the key alternation, and `utils/logging.py` given its first tests
- `CORS_ENABLED=FALSE` disables CORS instead of falling through to the flask-cors `origins="*"` default; the enabled-but-unconfigured case fails closed (#1848)
- Client error reports no longer persist a reset-password token or broker OAuth code into `log/errors.jsonl`, sanitized on both boundaries (#1851)
- The frontend fails a mutating request rather than sending it with no CSRF token
- Password login clears the session before writing any authenticated value

### Platform Fixes

- Option resolver validates the strike interval and option type, so a `strike_int` of 0 or an option type of "CALL" is refused rather than returning the put strike (#1829)
- Sandbox position book, MIS square-off and T+1 settlement boundaries resolved in the database clock rather than naive local time (#1789, #1801)
- Sandbox serializes concurrent same-symbol position updates (#1808)
- An out-of-range `SESSION_EXPIRY_TIME` falls back rather than silently disabling the MIS square-off
- `get_history()` rejects an unsupported source at the entry point (#1826); market calendar helpers return 400 for a non-string date (#1824)
- Multi-option Greeks batch state keyed by leg index (#1819)
- Frontend rate limiter expires calls at the window boundary (#1830)
- Navigation links declare `aria-current="page"` (#1833)
- Frontend compression artifacts generated at startup rather than committed, and all install paths use `--filter=blob:none` (#1896, #1897, #1898)
- Ten routine startup log lines moved from INFO to debug
- CI runs `backend-test` on Python 3.12, 3.13 and 3.14 and the frontend jobs on Node 20, 22 and 24 (#1894)

### Flow Fixes

- `priceCondition`, `positionCheck` and `fundCheck` check the broker response status, so a 401 no longer reads as LTP 0.0 with `status: success`
- An errored condition leaves its gate pending instead of settling it to `False` and driving a real order
- A condition reachable by two paths runs once; gates honour `inputCount`
- `timeWindow` crosses midnight; `waitUntil` over 30 minutes points at a schedule trigger
- Websocket subscriptions are tracked per workflow and released on deactivate or delete; a specific-mode `unsubscribe` no longer falls through to `unsubscribe_all`
- `httpRequest` resolves its URL once and after parsing, closing two injection paths
- Broker rejections surface their real reason instead of "node failed"
- Import format docs corrected on gate wiring, `marketHoursOnly`, `days`, strike offset ranges and `optionsMultiOrder.strategy`

### Broker Fixes

- Dhan: master contract gated on `SEM_SEGMENT`, NSE segment M mapped to NCO, symbols built from `SEM_SERIES` and `SEM_STRIKE_PRICE`, `securityId`-first position matching, and the inverted INTRADAY reverse mapping. **Breaking: 7,190 NSE equity symbols gain a series suffix** (#1929, #1930, #1932)
- Shoonya: `GetQuotes` refuses a quote echoing a different instrument, measured at 9% of replies on the live API (#1904)
- Angel and Zerodha: holdings return LTP and average price, and one null row no longer fails the whole call (#1917, #1919)
- Flattrade: pledged holdings reported as collateral from the `collateral` field rather than `brkcollamt` (#1936)
- Motilal Oswal: endpoints on their documented versions, correct API key and secret convention, client code persisted from the TOTP page, smart orders matching on `symboltoken` (#1912)

### Documentation

- Broker plugin counts synchronised to 36 across 17 files, the FAQ, the devsprint guide and the design docs (#1844, #1906, #1910)
- Documentation-only contribution workflow (#1846), completed CONTRIBUTING table of contents (#1883), contributor test commands aligned with CI (#1841), corrected frontend build and Node guidance (#1842), obsolete `/react` routes replaced (#1840)
- The eventlet boundary rules recorded in CLAUDE.md, both directions, with the threads that are genuinely real named
- Sandbox margin PRD states that short options are not SPAN margined (#1795)

### Dependencies

- `openalgo-charts`: **1.6.0** to **1.8.2**, pinned exactly rather than with a caret
- `zmq==0.0.0` removed from all three dependency lists: a placeholder package shipping no code, with `pyzmq` already pinned (#1895)
- No other Python dependencies changed; the pinned `openalgo` SDK stays at 2.0.3

### Contributors

- **@marketcalls (Rajandran)** - release management; eventlet boundary sweep and regression suites (#1402, #1473, #1569); broker credential redaction across 30 plugins; Dhan master contract, symbol construction, NCO and unsubscribe (#1929, #1930, #1932, #1934); runtime-loaded chart indicators (#1923); charting terminal 1.6.0 to 1.8.2 with replay, settings, sync, history cache and the indicator browser; Flow node-contract audit, payload-driven order fields and clock-anchored schedules; sandbox clock boundaries; Flattrade collateral (#1936); repository size work (#1896, #1897, #1898); Motilal Oswal WebSocket pooling; CI version matrix (#1894); test isolation; three new skills
- **@Kalaiviswa** - Motilal Oswal plugin repair (#1912); GTT for Angel One, Fyers and Upstox (#1922); Angel and Zerodha holdings (#1917, #1919); Dhan PRs (#1932, #1934); TradeSmart tagging and quote budget (#1928); Flow MCX options, multi-leg baskets and NRML defaults (#1904, #1909); Shoonya wrong-instrument quote guard
- **@santhiprakash (Santhi Prakash)** - sandbox position-book session boundary (#1789), MIS square-off boundary (#1801), concurrent position updates (#1808), Historify index cleanup (#1803)
- **@siddharthg2309 (Siddharth Gouthaman)** - history source allowlist (#1875), client error URL sanitization (#1886), `aria-current` navigation (#1880), option chain view mode coverage (#1876)
- **@solstxce** - API key redaction in core service logs (#1914), credential removal from broker logs (#1916)
- **@nightcityblade** - client errors for invalid calendar dates (#1861), CONTRIBUTING table of contents (#1883)
- **@WilliamK112 (Ching Wei Kang)** - documentation-only contribution workflow (#1907), rate limiter window boundary (#1868)
- **@ANONYMOUSZED-beep (Arun)** - `CORS_ENABLED=FALSE` honoured (#1860)
- **@Narasimha722 (NarasimhaReddy)** - option resolver strike interval and option type validation (#1829)
- **@Pragitics (Pragit R V)** - multi-option Greeks batch state by leg index (#1885)
- **@Meraj-08 (Md Meraj Alam)** - contradictory broker plugin counts eliminated (#1906)
- **@K-PRAGALATHAN (PRAGALATHAN K)** - history format script converted to pytest coverage (#1887)
- **@NavadeepDj (NavadeepDJ)** - type hints for the data schema validators (#1864)
- **@suhaslord (Suhas)** - contributor test commands aligned with CI (#1889)
- **@thaildhe172591 (Luu Thai)** - frontend build-artifact and Node guidance (#1863)
- **@yiheng-kkk** - obsolete frontend routes replaced (#1867)
- **@PadmaBalajiL (Padma Balaji Leelavinodhan)** - devsprint participants (#1814)
- **@cracker314** - devsprint participants (#1817)

---

## [2.0.2.1] - 2026-08-21

### Flow Release

25 commits since 2.0.2.0. Full notes: [version-2.0.2.1-released.md](releases/version-2.0.2.1-released.md).

---

### Highlights

- **Flow QA audit remediation** - one production QA audit and three re-audits validated finding by finding against source, then closed across triggers, the scheduler lifecycle, execution reporting, node contracts, the editor, the import format and the generated documentation
- **Logic gates repaired** - a `False` input never reached an AND/OR/NOT gate, so OR behaved like AND, NOT could never fire, and the result depended on traversal order
- **The editor stopped losing work** - a failed fetch rendered a blank canvas that the next save wrote over the real graph, clicking Activate discarded unsaved edits, and a save race let Run Now execute a revision the user was no longer looking at
- **Typed fields replace hand-written JSON** on the Indicator and Margin Calculator nodes, with Margin gaining a leg editor and lot-based quantity
- **Order nodes fail on unresolved variables** instead of placing a successful order for the wrong size at the wrong price type
- **Charting terminal: 20 to 91 built-in indicators** across `openalgo-charts` 1.1.0 and 1.2.0, with search in the indicator menu
- **The endless "Loading new version" reload loop** ended, along with the unsafe `Vary`-less asset representations behind it
- **Migrations got the app's 15-second SQLite lock timeout**, which they had never had

---

### New Features

- Flow Indicator node renders each indicator's real parameters as typed fields, generated from the `openalgo.ta` signatures
- Flow Margin Calculator gains a repeatable leg editor with lot-based quantity for NFO and BFO, backed by a batched `POST /flow/api/symbol-lotsizes`
- Flow execution history is bounded by `FLOW_EXECUTION_RETENTION_COUNT` (500) and `FLOW_EXECUTION_RETENTION_DAYS` (30)
- `reconcile_scheduler_jobs()` and `restore_price_alerts()` run at startup, so Flow triggers survive a restart and stale jobs are cleared
- Charting terminal indicator menu has a search box, filtering on display name and id
- `GET /python/api/exchanges` serves session windows from the market calendar DB
- Home page "One platform, many desks" section, with counts read from the code
- Devsprint contributor prep guide (#1804)

### Flow Fixes

- Price Alert node evaluates the editor's own condition vocabulary; a monitor-fired run carries the trigger price rather than re-fetching a quote
- Condition results are delivered into logic gates instead of being filtered by the branch taken
- Condition nodes return an error rather than a substituted `false`; `timeCondition` keeps its seconds
- Order-defining fields are checked for unresolved `{{references}}` before the broker call
- Modify Order reads the live order and changes only what was supplied; its editor default no longer ships exchange and action
- Close Positions honours its symbol/exchange/product filter; HTTP Request parses headers, supports PATCH, reads a millisecond timeout capped at 60s and refuses non-http(s), loopback, private, link-local and reserved destinations
- Fund Check and Position Check fail closed; Delay is capped at 300s
- One-shot triggers are spent only when the workflow actually ran, and clear `is_active` when consumed
- Duplicate-run guard is an atomic try-acquire; a node returning error stops its branch and marks the run failed
- Activation persists before registering and rolls back on failure; the API key is no longer pickled into the jobstore
- Output variable names on nine node types are persisted rather than shown as a fallback
- Basket Order and Margin node subtitles count the fields the editor actually writes
- `flow_workflows.api_key` migration ships for existing installations; `create_execution` stamps `started_at` and history orders by id
- Both Flow monitors release their pools, threads and bus subscription at exit
- Webhook lookups cache the workflow id rather than a detached ORM instance; secret rotation evicts the cache

### Platform Fixes

- Endless "Loading new version" reload loop, and `/assets/<file>` serving three representations of one URL with no `Vary` header (#1807)
- Forced upgrade header removed from `change-domain.sh` and the Ubuntu server design doc sample (#1807)
- Migrations use the same `PRAGMA busy_timeout=15000` as the app, via `upgrade/_pragmas.py` (#1726)
- `/api/v1/telegram` write endpoints repaired and `/notify` gated (#1577)
- MCP loopback health probe honours `MCP_LOOPBACK_URL` (#1441)
- Order latency recorded for routes outside the RESTX API (#1805)
- `/python` schedule prefill no longer cuts NFO and BFO strategies off ten minutes early

### Broker Fixes

- TradeSmart: WebSocket lifecycle aligned with its Noren siblings, interruptible heartbeat, close frames told from faults, rate limits corrected to 10/sec and 120/min, bulk quotes served from the WebSocket feed (#1805, #1802)
- Delta Exchange: the pooled feed stays alive after the last unsubscribe, so an option chain keeps delivering ticks across an expiry or strike change (#1799)

### Dependencies

- `openalgo-charts`: **1.0.29** to **1.2.0** (20 to 91 built-in indicators, VWAP and CPR session anchoring, frontend only)
- No Python dependencies changed

---

## [2.0.2.0] - 2026-08-14

### Brokers and Options Release

58 commits since 2.0.1.9. Full notes: [version-2.0.2.0-released.md](releases/version-2.0.2.0-released.md).

---

### Highlights

- **HDFC Securities InvestRight** - new broker plugin covering auth, funds, master contract, orders, quotes, depth, WebSocket streaming and the option tools
- **AliceBlue rebuild** - order-update feed repaired, market-data reconnect storm ended, session-long socket reuse, documented rate limits enforced, index symbology and daily history boundaries corrected
- **Option Chain live Greeks** - client-side Black-76 recomputed on every tick, with a Price/Greeks view mode (shortcut G) and `with_greeks` on `POST /api/v1/optionchain`
- **Strategy Builder repair** - valuation aligned with Black-76, exact listed-contract resolution, live-market freshness, and a run of payoff and forward-curve corrections
- **MCP hardening** - tool annotations, a single structured error shape, a trust envelope, and toolset/read-only filtering on both transports
- **Samco Trade API v3.2**, **Tradejini CubePlus v2**, and **Delta Exchange** market data moved to the public WebSocket endpoint
- **Derivative underlying normalized once** on the shared master-contract path, fixing options orders, expiry lists and the underlying dropdown for every broker

---

### New Features

- HDFC Securities InvestRight broker integration (#1784)
- Option Chain streams live Greeks with a Price/Greeks column-preset toggle
- `POST /api/v1/optionchain` accepts `with_greeks` and `interest_rate`, and returns `expiry_ts` and `server_ts`
- HalfTrend added to the charting terminal as the 20th built-in indicator
- MCP tool annotations, structured errors, trust envelope, and `OPENALGO_MCP_TOOLSETS` / `OPENALGO_MCP_READ_ONLY` filtering
- AliceBlue EC error codes expand into readable messages
- PnL Tracker splits PnL and drawdown into 3:1 panes

### Broker Fixes

- AliceBlue: order-update WebSocket token host, market-data reconnect storm, session-long socket reuse, 1800 req / 15 min rate limit, bounded symbol-lock registry, integer master-contract tokens, BSE historical data, daily history day boundary at midnight IST, index symbology and `::index` history routing
- Samco: migrated to Trade API v3.2; a stalled streaming worker is now always replaced on reconnect (#1783)
- Tradejini: realigned to the refreshed CubePlus v2 API docs (#1787)
- Delta Exchange: market data moved to the public WebSocket endpoint with batched subscriptions; expiry dropdown fixed - requires a master contract re-download (#1790)
- Definedge: no longer loses a full trading day at each history chunk boundary (#1790)
- All brokers: the derivative underlying root is normalized once on the shared master-contract path, fixing Fyers and any broker that ships a contract description in `name`

### Platform Fixes

- 23 unregistered React routes were feeding `Error404Tracker` and pushing logged-out users toward an automatic IP ban; Flask rules added
- Strategy Builder: Black-76 scenario valuation, aggregate horizons, exact listed-contract resolution, stale margin invalidation, WebSocket-bound freshness, closed-leg exclusion, and exact tick rounding (#1786)
- Strategy Builder payoff charts: one carry curve per strategy, forward converging to spot at expiry, no breakeven at an underlying of zero, x-axis no longer collapsing, and zoom preserved
- Flow: option lot size resolved without trusting `SymToken.name`; open strategy legs sort ahead of flat ones
- Greeks: parsed option expiry kept naive
- Charting terminal: screenshots include the readout and exclude the order buttons
- Option Chain: a hidden column now hides on both sides in one toggle

### Documentation

- WebSocket client connection limits clarified (#1764, #1788)
- Option Chain `with_greeks` documented, examples moved to 25AUG26

### Dependencies

- `openalgo-charts`: **1.0.28** to **1.0.29** (HalfTrend indicator, frontend only)
- No Python dependencies changed

---

## [2.0.0.0] - 2026-01-22

### Major Release: Complete Frontend Rewrite & Feature Expansion

This is a major release featuring a complete rewrite of the frontend from Flask/Jinja2 templates to a modern React 19 Single Page Application (SPA). This release includes **212 commits** representing months of development work, introducing new features like Flow Visual Builder, Historify, and enhanced real-time capabilities.

---

## Highlights

- **React 19 Frontend** - Complete migration of 77 templates to modern React with TypeScript
- **Flow Visual Builder** - Node-based visual workflow builder for trading automation
- **Historify** - Historical market data management with DuckDB storage
- **Real-Time WebSocket** - Native WebSocket integration for live market data
- **Sandbox Mode** - Enhanced sandbox testing environment with sandbox capital
- **API Playground** - Bruno-style API testing with WebSocket support
- **Python Strategies** - Enhanced scheduler with real-time status and resource limits
- **Telegram Bot** - Fixed callbacks and improved status display
- **Enhanced Security** - Multiple security improvements and vulnerability fixes

---

## New Features

### React 19 Frontend Migration (77 Templates)

**Phase 1 - Foundation**
- Initialized React frontend with Vite, TypeScript, TanStack Query
- Added Flask blueprint to serve React frontend
- Pre-built frontend dist included for community use

**Phase 2 - Core Authentication & Trading**
- Login, Dashboard, Profile pages
- Orders, Positions, Holdings pages
- Order placement and management

**Phase 3 - Search & Symbol Management**
- FNO Discovery with performance optimization
- Symbol search and watchlist
- Bulk watchlist operations

**Phase 4 - Charts, WebSocket & Sandbox**
- TradingView charts integration
- WebSocket Test Console
- Sandbox/Analyzer mode interface

**Phase 5 - Platform Integrations**
- TradingView webhook page
- GoCharting integration
- Amibroker integration
- ChartInk integration

**Phase 6 - Strategy & Automation**
- Python Strategies management
- Strategy scheduler with SSE
- Strategy logs viewer

**Phase 7 - Monitoring & Administration**
- Logs, Latency Monitor, Traffic Logs
- Profile & Security settings
- Action Center for order approval
- Admin & Telegram modules

**Frontend Tech Stack**
- React 19 with TypeScript
- Vite 6 build system with code splitting
- TanStack Query v5 for server state
- shadcn/ui + Tailwind CSS 4 + DaisyUI
- Biome.js (replaced ESLint)
- Vitest unit tests + Playwright E2E tests
- Responsive mobile bottom navigation
- Accessibility testing (jest-axe)

---

### Flow Visual Builder

- **Node-based visual workflow builder** for trading strategies
- **Order Nodes**: Market Order, Limit Order, Smart Order, Basket Order
- **Options Order Node**: ATM/ITM/OTM offset resolution for F&O
- **Modify Order Node**: Live order management within workflows
- **Cancel Order Node**: Cancel single or all orders
- **Close Position Node**: Square off positions
- **WebSocket Streaming Nodes**: Real-time data within workflows
- **Telegram Alert Node**: Send notifications from workflows
- **Webhook Integration**: Trigger flows from external systems
- **Multi-leg Options Strategy**: Execute complex option strategies
- **Keyboard Shortcuts**: Efficient workflow creation
- Service integration for order execution

---

### Historify - Historical Data Management

- **DuckDB-powered storage** for historical market data
- **Multi-timeframe support**: 1m, 5m, 15m, 30m, 1h, Daily
- **Computed timeframes**: Weekly (W), Monthly (MO), Quarterly (Q), Yearly (Y)
- **Aggregation from daily data** for higher timeframes
- **Bulk export** with inline symbol selection
- **Multi-timeframe export** in single operation
- **Parquet import support** for external data sources
- **TradingView-style charts** with IST timezone
- **Styled crosshair tooltips** with IST timestamps
- **Job management**: Pause, resume, cancel operations
- **Broker badge display** and theme toggle
- **Date selector improvements** with Calendar component
- **Exchange market open time alignment** for candle boundaries

---

### Real-Time WebSocket Integration

- **Native WebSocket** for Holdings and Positions pages
- **Unified WebSocket proxy server** on port 8765
- **ZeroMQ message bus** for high-performance data distribution (port 5555)
- **Connection pooling**: MAX_SYMBOLS_PER_WEBSOCKET (1000) x MAX_WEBSOCKET_CONNECTIONS (3)
- **MultiQuotes API fallback** when WebSocket unavailable
- **Market timing awareness** for automatic data source switching
- **Real-time P&L calculation** using live LTP data
- **WebSocket templates** in Playground with Bruno-style collections
- **Multi-client subscribe/unsubscribe** support
- **Callback-based data retrieval** for Flow nodes
- **Pong message display** for manual ping testing

---

### Sandbox Mode (Sandbox Testing)

- **Isolated sandbox trading** with Rs. 1 Crore sandbox capital
- **Realistic margin system** with leverage
- **Auto square-off** at exchange timings for F&O contracts
- **Complete isolation** from live trading
- **Separate database** (sandbox.db) for sandbox trades
- **Real-time P&L** using WebSocket data
- **Session-based position filtering** for expired contracts
- **Expired F&O contract cleanup** on app startup
- **Sandbox logs** with date filter and Calendar icons
- **Wide dialog display** (98vw) for better visibility

---

### API Playground

- **Bruno-style API collection browser**
- **WebSocket testing console** with comprehensive controls
- **CodeMirror JSON editor** with syntax highlighting
- **Theme support** matching application theme
- **Manual ping/pong testing** for WebSocket connections
- **Multiple tabs** for endpoints with same path but different names
- **Nested braces handling** in body:json parsing
- **Source parameter** for History API collections

---

### Python Strategies

- **Enhanced scheduler** with mandatory scheduling
- **Real-time status updates** via SSE (Server-Sent Events)
- **Resource limits** to prevent runaway strategies
- **Python Strategy Guide page** with comprehensive help
- **FAQ for installing libraries** (TA-Lib, pandas-ta, etc.)
- **Log management** with configurable retention
- **Reverse chronological logs** with auto-scroll
- **Schedule box theme** with opacity-based dark mode colors
- **Holiday enforcement** for market-aware scheduling
- **Environment Variables feature removed** (security)

---

### Telegram Bot

- **Fixed /menu callbacks** for command navigation
- **Fixed /status display** for current position status
- **Flow Telegram alert integration** using existing send_alert_sync
- **Admin & Telegram modules** migrated to React

---

### Email & SMTP

- **Fixed SMTP email delivery**
- **Updated email templates**
- **Email icon centering** using table-based layout

---

### Action Center

- **Order approval workflow** for managed accounts
- **Semi-Auto mode** for manual approval
- **Auto mode** for direct execution
- **Complete migration** to React interface
- **Documentation** added (Module 42)

---

## Improvements

### User Interface
- Profile menu with mode controls on all pages
- Theme consistency across broker and public pages
- Theme sensitivity for dark/light mode switching
- Broker badge display across pages
- Chart icons in watchlist for smart navigation
- Responsive dialogs with optimized widths
- Mobile bottom navigation
- Accessible icon buttons with aria-labels

### Performance
- FNO Discovery performance optimization
- Historify storage optimization
- Code splitting and lazy loading
- Bulk watchlist add optimization
- Connection pooling for WebSocket

### Order Management
- P&L % calculation for flat positions using implied investment
- Show dash for P&L % on closed positions
- Preserved realized P&L for closed positions
- Position filtering for session boundaries
- Show closed positions that were traded today
- Expired F&O contract cleanup on startup
- Order field names aligned with OpenAlgo schema

### Broker Integrations
- AliceBlue holdings symbol field fix
- OAuth broker redirect improvements (AJAX vs browser detection)
- Broker login migrated to React JSON responses
- Updated lot sizes and expiry dates in Bruno collections
- Broker credentials GUI for easy configuration

### Charts
- TradingView-style x-axis labels for daily+ timeframes
- IST timezone correction for W/MO/Q/Y timeframes
- Dates instead of time for daily+ timeframes
- CodeMirror JSON editor on TradingView and GoCharting pages

---

## Security

- Fixed critical frontend vulnerabilities
- Removed environment variables feature from Python strategies
- Added resource limits for strategy execution
- Enhanced CSRF protection
- Security audit documentation added
- Dependency updates for known vulnerabilities

---

## Documentation

### User Guide (30 Modules)
- What is OpenAlgo, Key Concepts, System Requirements
- Installation Guide, First-Time Setup
- Broker Connection, Dashboard Overview
- Understanding Interface, API Key Management
- Order Types, Smart Orders, Basket Orders
- Positions & Holdings, Analyzer Mode
- Symbol Format Guide
- TradingView, Amibroker, ChartInk, GoCharting Integration
- Python Strategies, Flow Visual Builder
- Action Center, Telegram Bot
- PnL Tracker, Latency Monitor, Traffic Logs
- Security Settings, Two-Factor Authentication
- Troubleshooting, FAQs

### Architecture Documentation
- Frontend and Backend Architecture
- Login and Broker Login Flow (Module 03)
- Cache Architecture (Module 04)
- Security Architecture (Module 05)
- WebSockets Architecture (Module 06)
- Sandbox Architecture (Module 07)
- REST API Documentation (Module 09)
- Flow Architecture (Module 10)
- MCP Architecture (Module 41)
- Action Center (Module 42)

### API Documentation
- All REST endpoints documented
- OpenAlgo symbol format reference
- Manual testing guide
- Bruno collections for all APIs

### PRD Documents
- Sandbox PRD
- Python Strategies PRD
- Historify PRD
- Broker Factory Design
- WebSocket Guide
- Latency Audit

### Other Documentation
- Why Build with OpenAlgo guide
- Ubuntu Server deployment
- Docker deployment guide
- Security Policy
- Contributor guidelines for /frontend/dist

---

## Infrastructure

### Database Architecture (5 Databases)
- `db/openalgo.db` - Main database (users, orders, settings)
- `db/logs.db` - Traffic and API logs
- `db/latency.db` - Latency monitoring data
- `db/sandbox.db` - Analyzer/sandbox mode (isolated)
- `db/historify.duckdb` - Historical market data (DuckDB)

### Server Configuration
- React frontend served via Flask blueprint
- Pre-built frontend dist for community use
- System permissions monitoring for db directories
- Ngrok ERR_NGROK_108 fix in debug mode
- Prevented duplicate startup messages
- Password reset fixed for React migration
- Startup log noise reduced (DEBUG level)

### Docker
- Updated .dockerignore for React frontend
- Added db directory to permission commands
- Frontend documentation included

---

## Dependencies

### Python
- DuckDB 1.4.3
- PyArrow 22.0.0
- FastParquet 2025.12.0
- simple-websocket 1.1.0
- Python 3.12+ required

### Frontend
- React 19
- TypeScript 5.6
- Vite 6
- TanStack Query v5
- shadcn/ui components
- Tailwind CSS 4 + DaisyUI
- Biome.js
- Vitest + Playwright
- CodeMirror 6
- Socket.IO Client

---

## Breaking Changes

- Frontend routes served from React SPA
- Old Jinja2 templates removed completely
- Static folder cleaned up (React has all assets)
- API responses updated for React JSON format
- Broker login returns JSON instead of HTML redirects
- Environment variables feature removed from Python strategies

---

## Migration Guide

For users upgrading from v1.0.0.41:

1. **Backup your data**
   - Export databases before upgrading
   - Backup .env configuration

2. **Update environment**
   - Python 3.12+ required
   - Node.js 20+ for frontend development

3. **Install dependencies**
   ```bash
   uv sync                    # Python dependencies
   cd frontend && npm install # Frontend (for development only)
   ```

4. **Database migration**
   - Existing databases are compatible
   - New sandbox.db created automatically
   - New historify.duckdb created automatically

5. **Clear browser cache**
   - React frontend requires fresh load
   - Clear all cookies and cache for the domain

6. **Review breaking changes**
   - Update any custom integrations using old template routes
   - Update broker login handling if using custom flows

---

## Contributors

Special thanks to all contributors who made this release possible:
- @Kalaiviswa - Flow Visual Builder, React migration
- @akhandhediya - WebSocket Playground
- Community contributors and testers

---

## Previous Releases

### [1.0.0.41] and earlier

See [GitHub Releases](https://github.com/marketcalls/openalgo/releases) for previous version history.

---

## Links

- **Repository**: https://github.com/marketcalls/openalgo
- **Documentation**: https://docs.openalgo.in
- **Discord**: https://www.openalgo.in/discord
- **YouTube**: https://www.youtube.com/@openalgo
