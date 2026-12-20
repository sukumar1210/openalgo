# Runs: strategies trading together with their own money (fork)

A Run is a scenario to trade in the Sandbox: several Python strategies trading
together there, with a capital, a mode, a P&L policy and a limit of
their own. Runs are built on Sandbox accounts (`design/62-sandbox-accounts`)
and need `SANDBOX_ACCOUNTS_ENABLED=true`.

Code: `services/run_service.py` (defining, starting, the daily open and
close), `sandbox/copy_engine.py` (copying a source's trades into members'
accounts), `portfolio/run_capital.py` (the money rules, no I/O), `portfolio/run_sim.py`
(a Run backtested over replayed fills by the same rules, no I/O),
`blueprints/runs.py` (the JSON the pages call), `add_source` and
`remove_source` in `blueprints/python_strategy.py`. Tests:
`test/research/test_runs.py`, `test/sandbox/test_copy_engine.py`,
`test/test_run_capital.py`, `test/test_run_sources_host.py`, `test/test_run_sim.py`,
`frontend/src/pages/runs/*.test.tsx`.

## A Run's definition

| Setting | Choices |
| --- | --- |
| Capital | The Run's capital, in rupees. |
| Mode | **Isolated**: each member trades an account of its own. **Shared**: the Run has one account; members' positions net in it, and each member's share is read from the orders carrying its name. Fixed for the Run's life. |
| P&L policy | What a member starts each day with. **Reset**: its allocation again; a profit is swept out and a loss topped up. **Own**: it keeps its own result, so a winner grows and a loser shrinks without touching the other. **Pooled**: the members' balances are added up and shared out again by allocation. Own is for Isolated Runs only. |
| Limit | The most a member may hold, as total exposure across every symbol. **Capital**: its capital that day, so it grows with profits. **Fixed**: its allocation, whatever it holds. |
| Daily loss limit | Optional, a % of capital. Each morning every account of the Run is given that share of the capital it opened the day with: each member's own in an Isolated Run, the whole Run's in a Shared one. Past it, the account's intraday positions are squared off and its copies are refused for the rest of the day. The Sandbox's own loss limit still applies; the nearer one decides. |
| Members | Python strategies at /python, each with an allocation (an amount, or a share of the Run's capital; they need not add up to 100%) and a sizing: **platform** (copies scale with capital) or **self** (the strategy's own quantity, within the limit). |

Each member is frozen when the Run is defined: the version of its script that
Research keeps (by file hash), its schedule, exchange and symbols. Editing the
script at /python does not change a Run.

A **launcher** is a script that only hands over to an installed module with
`runpy.run_module("...")` (algo-trading's Alpha A and RES-1 files, from 0.3.10),
so its bytes never change while what it runs changes with every release. Its
version is therefore the release as well: Research records the installed
distribution and version (`research.script_replay.launcher_release`, read from
package metadata, nothing imported) as the version's `dist_version`, so each
release is a version of its own. When another release is installed, a Run's
member takes it at the day's open if what is compared is the same there,
recording a `release_adopted` event; the member runs the installed release, in
the same account and host entry. Compared (`services/run_release.py`): the
launcher's entry module, its row in the package's `paper/paper_runs.json`
(except `monitors_from` and `limits_from`), its model's artifact hash, feature
version and columns hash in `paper/RELEASE.json`, and for d2 the modules
`d2_rule`, `d2_filter` and `d2_sizing`; code without comments and docstrings.
Other imported code is not compared, so a release that changes a strategy there
must change the row. A difference, or a side that is not known, is refused,
saying so on the Run's page ("Edit the Run and save it to take the installed
release"). A member records what is compared when it is defined, or at its next
open on its own release (`release_recorded`); for members defined on 0.3.25 or
0.3.26 before this, `services/run_release_known.py` holds it, computed from the
published wheels. A
backtest replay of an older release's version still refuses, rather than
running a different release under the old version's name. An edit to the Run adds a version
that applies from the next trading day; the day that is trading finishes on
the version it started with. Versions cannot be changed once written.

Worked example (Rs 5 lakh, Isolated; A is allocated Rs 3 lakh, B 40%). Day
one A nets +10,000 and B -20,000. Day two opens with:

| Policy | A | B |
| --- | --- | --- |
| Reset | 3,00,000 | 2,00,000 |
| Own | 3,10,000 | 1,80,000 |
| Pooled (4,90,000 shared out) | 2,94,000 | 1,96,000 |

## One process per configuration

Members whose configurations are identical (the same version, schedule,
exchange, symbols and sizing; not the capital) share one **source**, even
across Runs. The source is an entry in the strategy host, `src_<12 hex>`,
running a pinned copy of the version in a Sandbox account of its own at a
reference capital: at least Rs 1 crore, so members scale down from it. It is
handed `OPENALGO_STRATEGY_CAPITAL` (the reference capital),
`OPENALGO_STATE_DIR` (a directory of its own, since two sources of one script
can run at once), `OPENALGO_SYMBOLS` (its frozen symbols) and an account key.
Its `STRATEGY_NAME` is `<name> #<6 hex>` and never changes during a day.
Sources do not appear in /python and its routes refuse them.

A strategy uploaded at /python is saved stopped (`manually_stopped`): it keeps
its schedule, as upstream's mandatory scheduler requires, but nothing starts it
until Start is pressed on its page. A Run never starts a library entry; it runs
its own pinned copies, so an upload must not start by itself either.

After every fill in a source's account, each member's account gets one MARKET
order for the difference between the position it should hold (the source's,
scaled to its capital and rounded toward zero, within its limit) and the one
it holds. The order is placed with the source's fill price as its quote, so
it fills at once at that price, through the normal Sandbox checks, and is
charged on the member's own quantity. A member whose share rounds to zero
holds nothing. A refused copy is caught up by the next fill. Each source trade
is copied once per member, whoever asks. The source's own square-off is not
copied: every account is squared off on its own.

## Days

At 09:05 every active Run's day opens: each seat's capital is decided by the
policy and recorded as the day's rows, then moved as transfers that carry a
reference (so a restart part-way repeats nothing), each member's copy is
pointed at that day's scale and limit, and each account is given that day's
loss limit. At 15:40 the day is booked from each
account: its closing value, its charges and its net. Sources no Run trades the
next day are stopped. Both run again after a restart if they were missed.

## A Run's life

- **Start**: from now if today is trading; sources inside their window start
  at once.
- **Pause**: no new copies; what the accounts hold stays until the
  square-off. Start again to resume.
- **Kill**: pause and close everything the Run's accounts hold, now.
- **Stop**: for good; the accounts keep their history.
- **Delete**: any Run that never placed an order, whatever its status. Its
  members are stopped and their host entries and pinned copies removed, its
  follows end, the sources only it copied stop, its Sandbox accounts are
  closed (so no capital total counts them), every row of it goes and its name
  is free again. A member that will not stop leaves the Run stopped and not
  deleted; delete it again. A Run with any order in any of its accounts, of
  any status, keeps its record and is refused.

API: `GET/POST /runs/api/runs`, `GET/PUT/DELETE /runs/api/runs/<id>`,
`POST /runs/api/runs/<id>/start|pause|kill|stop`.

## P&L

`GET /runs/api/pnl` answers the P&L page: one daily series per thing asked
for, each with its totals, and all of them added up by day.

| Parameter | Series |
| --- | --- |
| `runs=1,2` | Each Run as a whole: its seats summed by day. |
| `members=1:<seat>` | One strategy within its Run, also one since removed from it. Isolated: its own account. Shared: its own orders in the Run's account and its share of the square-off, charged by the same schedule the account is, and its share of the Run's opening capital by the allocations that day traded on. |
| `main=1` | The main Sandbox account: everything it traded, as one book, strategies outside Runs and manual orders alike. |
| `strategies=python:<id>,...` | A strategy outside Runs, as the Strategy Dashboard names it. |
| `from`, `to` | Inclusive dates. |

Each day carries its opening capital, the transfer at the open, gross,
charges, net, trades, the running total and `account`: what the account's
balance moved by, the net when the account paid its charges and the gross when
it did not. A booked day comes from the day's row; today, before the 15:40
close, is read live from the account. Totals and drawdown are
`services/strategy_performance_service.daily_summary`, measured on the opening
capital of the first day shown. Each series also carries `basis`,
`account_pnl` and `capital_now` (the last day's opening plus that day's
`account`), and `charged`.

**One capital per account.** The main account and every strategy outside Runs
trade one account, so they share its one capital: each strategy is measured on
the account's capital, and its opening on a day is that capital plus what it
made earlier in the window. The main account is never charged, so its charges
are modelled (`charged` false) and its balance moves by the gross. A Run's
accounts pay their charges (`charged` true).

**What the page shows.** A filter lists every Run, the main account and each
strategy outside Runs; the page asks `/runs/api/pnl` for the selected ones
only, so the combined figures are worked out from them alone. What is
unselected is kept on the server as `pnl_hidden` (the keys hidden, so a line
that appears later is shown) by `GET` and `PUT /runs/api/preferences`, in
`strategy_run_page_preferences`, with `pnl_page_hidden`, which takes the page
off the Runs tabs. Both are presentation only: the P&L API answers the same.

**Combined, each thing once.** The combined series counts each account's
capital once: the main account's strategies together open with its capital,
not with it once per strategy; a Run's strategies open with their shares of
the Run's capital. A series that is part of another one asked for (a strategy
outside Runs asked for with the main account, a strategy of a Run asked for
with the Run) is left out of the combined series, or its P&L would count twice,
and the answer's `note` names it.

## Backtests

`POST /runs/api/runs/<id>/backtests {from, to}` backtests the Run as it is
defined now, an edit from tomorrow included, over past days.
`GET /runs/api/runs/<id>/backtests` lists them, newest first, and
`GET /runs/api/runs/<id>/backtests/<bid>` returns one with its days in the P&L
API's shape, the whole Run and each member, for the Compare page.

- **One replay per configuration.** Each configuration among the members is
  replayed once (`research.script_replay`) as an ordinary Research backtest of
  the pinned version, on its own schedule, exchange and symbols, at its
  source's reference capital, handed that same capital every day as a live
  source is (`ScriptSettings.fixed_capital`). Another Run sharing the
  configuration and the days reuses the replay, and so does a second backtest
  of the same days. The replays are listed with the script's own Research
  backtests, named "(Run source)".
- **Then the Run, simulated.** When every replay is done,
  `portfolio/run_sim.py` trades the Run over their fills by the Sandbox's own
  rules: scaling and rounding, the exposure limit at cost, Shared netting,
  charges, the P&L policy and its transfers, the daily loss limit and the
  15:15 square-off. It books as the Sandbox books, an average kept to the
  paise, and `test_a_simulated_day_books_as_the_sandbox_does` holds the two to
  the paise on the same fills, Isolated and Shared.
- **Every trading day** of the window opens and closes, a day without fills
  too, so a backtest's days line up with the Run's Sandbox days.
- A replay that fails fails the backtest with its reason; one waiting on bars
  the broker is downloading keeps it waiting. A backtest is settled when it is
  next read.

Not modelled in a backtest: the daily loss limit is checked at each fill, not
each minute, as the replay's minute bars stay with its worker; a copy lands at
its source's price with no delay, as the Sandbox prices it; margin, which the
exposure limit keeps within capital.

## Runs of a strategy with an account of its own

The other kind of run: one Python strategy trading a Sandbox account of its own
(`design/62-sandbox-accounts`, bound from its Schedule tab or its run page).
`/runs` lands on these, one row each. Code:
`services/strategy_runs_service.py`, read-only, behind four session routes in
`blueprints/runs.py`:

| Route | Answers |
| --- | --- |
| `GET /runs/api/overview` | Every run: status, account, money, open positions, trades today, last session, equity curve; totals; the main book for comparison; accounts that could not be read; closed accounts. |
| `GET /runs/api/strategy/<id>` | One run: the above plus its settings (own, inherited from `.env`, or not set), the ledger run name (`ALGO_PAPER_RUN`), positions at live prices, today's orderbook and tradebook, and its money events. Without an account, only its identity and `account_state: none`. |
| `GET /runs/api/strategy/<id>/trades?page=` | Its trade history, newest first, 100 a page. |
| `GET /runs/api/strategy/<id>/days` | Its days: gross, charges, net, trades, cumulative, and whether it ended the day flat. |

- **Every number is the account's own,** read on the server by its principal.
  No answer carries the account's key or principal; the owner never holds one.
- **Gross, charges and net, always apart.** Charges are what the account paid
  (its `charges` events). Totals are worth against capital put in, so they
  include open P&L; today is today's closed trades plus open P&L.
- **Intraday days.** A day's result is its closed trades. A day that ended
  holding a position is flagged, not valued: its open P&L at that close was
  never recorded. No snapshot table, no migration.
- **Last session** is the latest start's day: its net and how it ended
  (running, an error with the host's message, ended early with an exit code,
  ended by itself, stopped by hand, stopped on schedule). The host now records
  `last_exited` and `last_exit_code` when a process ends without a stop.
  Today is told apart: ran, not yet, no session today (a scheduled day past
  its start that never started), or not scheduled.

## Pages

All under `/runs` (**Runs** in the top bar), with tabs Runs, P&L calendar,
Compare runs and Accounts (`/runs/scenarios` now opens `/runs`). Code:
`frontend/src/pages/runs/`, `frontend/src/api/runs.ts`, and
`components/portfolio/DailyPnlCalendar.tsx`.

| Page | What it shows |
| --- | --- |
| `/runs` | Every Run first: how it trades (Direct or Copied, Isolated or Shared), status, initial and current capital over every account it opened, net today and in all, open positions, and the worst Health its launchers report. Tick Runs to Start, Pause, Stop or Delete them together: a dialog names them first, each is acted on in turn, a refusal on one does not stop the others, and each gets its own line saying what happened. Tick two to compare. Then the sources trading for Runs and the strategies outside Runs. Below, under **Strategy accounts** and only while any exist or they could not be read, the strategies still trading an account of their own from before Runs: status, capital, equity, today and in all (gross, charges, net), open positions (one click to them), trades today, last session, sortable, with totals, the main book for comparison and each one's equity curve. A row opens it. |
| `/runs/strategy/<id>` | One strategy account: identity, order tag and ledger run name, money, last session, equity curve (gross and net, days not flat marked), settings, and tabs for positions, orders today, trades today, trade history, daily P&L and money. Add money, take it out, close the account. Without an account it points at a Run: no new strategy account can be opened from the pages. |
| `/runs/new`, `/runs/<id>/edit` | The definition, with the allocation total and two previews worked out by the Run's own rules: day one's capital, limit and copy scale per strategy, and day two's capital by each policy for a day-one result the trader can change. |
| `/runs/<id>` | Its initial and current capital. Today: capital, net and charges so far, holdings against the limit, a loss limit reached, each strategy's copies (filled and refused, with the reason), what each account holds, the sources copied and today's events. Then its days (the P&L report), its backtests beside its Sandbox days, and its definition and history. Edit, Start or Resume, Pause, Stop, Kill switch (asks first), Delete (refused for a Run that placed an order). A Shared direct Run also splits today by strategy: each one's gross, charges, net, holdings and fills from the trades carrying its name, and **Not attributed** for the rest of the account's figure, with a note naming any strategy that ran but named none of the trades. |
| `/runs/pnl` | The P&L report for any mix of Runs, one strategy within a Run, the main account and the strategies outside Runs, over Today to All or custom days, each on its own or combined: headline figures, cumulative net, each day's net, drawdown, who made it, by month, a calendar of days with the chosen day's figures beside it, and every day as a table with its CSV. |
| `/runs/compare` | Runs over the days they all traded, as a share of what each opened with: return and drawdown, side by side, each strategy's share, and a backtest of one beside its Sandbox days. |
| `/runs/accounts` | The main account and every scenario account: what it started with, what it is worth now, charges today, its daily loss limit, and what moved its money. A strategy's own account is on its run page instead. |

The Strategy Dashboard (`/strategy-dashboard`) stays: its per-strategy
ledgers have no place on the P&L page, which links to it.

## Direct Runs

A Run's version has `execution`: `copy` (everything above, and every Run made
before direct Runs) or `direct`. It is fixed for the Run's life: an edit that
changes it is refused ("A Run cannot change between Direct and Copied. Create a
new Run instead.").

In a direct Run each member trades the Run's own Sandbox account itself, with
that account's key: no source, no follow, no copy, no scaling. The Run still
opens its accounts at its first open (one per member if Isolated, one for the
Run if Shared), funded with its capital, and they are charged, margined, loss
limited and squared off as any account is. The Run organises; the Sandbox
executes.

| Field | Direct Run |
| --- | --- |
| P&L policy | Keep results: stored as `own` (Isolated) or `pooled` (Shared); with one account per seat, both move no money at the open. |
| Limit, sizing, capital dependent | Not used: stored as `capital`, `self` and 0. |
| Allocation | Isolated: per member, what its account opens with. Shared: equal fixed shares adding up to the capital. |
| Schedule | Per member, set on the Run. |
| Settings (`ALGO_*`) | Per member, checked by the rules for strategy settings. |
| Order name | The member's label, which is unique in the Run. |

**Member host entries.** Each member is a host entry of kind `run_member`,
`mbr_` plus a hash of the Run and the member's seat, the same across versions
while the label stays. `blueprints/python_strategy.add_source` puts it in
place: a pinned copy of the version (rewritten whenever its bytes differ), the
member's schedule and settings, the account's token, and `run_day`, the ISO
date its Run last let it in. It is handed the account's key, its value as
`OPENALGO_STRATEGY_CAPITAL` and a state directory of its own. /python neither
lists it nor acts on it.

**One gate.** The host's key step refuses a member whose `run_day` is not
today ("Its Run has not let this strategy in today. ..."), so no start path
(the scheduled start, the market-hours enforcer, the restore pass, the pending
pass) can start a member its Run has not let in.

| Event | What happens |
| --- | --- |
| The open records today | The Run is read again (a Pause during the open wins). Each member is checked (the owner's API key, a launcher's release), put in place, cleared of a refused start's error and stamped; it starts at once if inside its window. A refused member, or one whose setting-up fails, is left unstamped with a `member_not_let_in` event. Entries of members no longer in the version are removed. |
| The open runs again the same day | Nothing changes: a member stopped by hand, from Telegram or by its own exit stays stopped. |
| Start on a paused Run | On a trading day before 15:40, the members are let in again. |
| Pause, Kill switch, Stop | The status is saved first, then every stamp is cleared, then each process is stopped. Stop then removes the entries that stopped. A process that did not stop keeps its entry, gets a `member_did_not_stop` event and is named in the answer's `did_not_stop`. |
| Pause on a paused Run, Stop on a stopped Run | The hold runs again, so a process that did not stop is asked again. |

**Member schedules**, checked when the Run is saved (a field not sent is the
library entry's):

| Rule | Refusal (A is the label) |
| --- | --- |
| Start not `HH:MM` | "Give A a start time as HH:MM, for example 09:15." |
| Start before 09:15 | "Start A at 09:15 or later. A Run's strategies trade from the session's open at 09:15, after the Run has opened for the day." |
| No stop, not `HH:MM`, or after 15:30 | "Give A a stop time, 15:30 or earlier." |
| Stop not after start | "Stop A after its start time." |
| No days, or a Saturday or Sunday | "Pick at least one day from Monday to Friday for A." |

09:15 because a scheduled start fires once a day, the host starts an entry let
in late only inside the 09:15-15:30 session, and the 09:05 open may run five
minutes late. A stop after the 15:15 square-off is allowed: the account is
squared off whatever the member does.

**Ledger names.** A launcher member (its version records an installed release)
writes algo-trading's ledger and status file named by its `ALGO_PAPER_RUN`, its
own value else the one in `.env`. That name must match `[A-Za-z0-9_-]{1,64}`
and be unique among the launcher members of the owner's direct Runs that are
not stopped (the version in force and any to come). Plain scripts are not
compared and have no Health. Copied Runs' sources are not compared.

**Member states**, on the Run page, the first that holds:

| Condition | `state` | `state_message` |
| --- | --- | --- |
| Its process is running | `running` | "Running" |
| No entry, or a stamp that is not today's | `not_let_in` | Today's refusal, else: the Run not started, paused or stopped; not a trading day; not opened yet (it opens at 09:05); or "Today's open did not finish setting this strategy up. Pause the Run, then Start it, to try again." |
| The host recorded an error | `error` | "A stopped with an error. Its log on the server has the details. It is let in again at the next open." |
| Started today, not running | `stopped` | "Ran today and has stopped. It is let in again at the next open." |
| Otherwise | `waiting` | "Starts at 09:20." |

A launcher member also has `runtime_status` (see "Runtime status"). Direct Runs
have no backtests yet: each strategy can be backtested from Research.

**Known gaps of direct Runs:**
- An account is created in the Sandbox database and linked to its Run in the
  research database: two databases, so no one transaction covers both. If the
  app dies between the two commits, the account exists unlinked and the next
  open opens another for that seat; the unlinked one holds its money and
  trades nothing. A recovery pass that links or closes such an account at the
  next open is future work.
- Ledger names are compared among direct Runs' launcher members only. A
  /python strategy or a copied Run's source that inherits the same
  `ALGO_PAPER_RUN` from `.env` can share a ledger with a direct member: give
  each runtime its own.
- Every strategy process, a member's included, inherits the container's
  environment, `API_KEY_PEPPER` among it, as every /python strategy always has.
- The market calendar decides trading days. A year with no holiday rows reads
  every weekday as a trading day, so the 09:05 open logs a warning when the
  current year, or from December the next, has none.
- An account whose balance cannot be read at the open puts that day's open off
  with a `not_opened` event, rather than recording an allocation it does not
  hold.
`GET /runs/api/form-options` gives the Run form the setting names and which
strategies are launchers.

## Runtime status

An algo-trading runtime reports its own health in a small file, and OpenAlgo
only reads it (`services/run_status.py`). A runtime is never healthy by
default: anything the reader cannot vouch for reads as unknown, with the
reason. Nothing reads processes, because a process that is running is not a
session that is healthy.

**The file.** `runs_status/<ALGO_PAPER_RUN>.json`, written whole and put in
place with `os.replace`: as the session's stage changes (refreshed while it
holds a position and while it waits for a mark), and once more when the session
ends. A killed writer leaves a `.tmp` file beside it, never a cut-off status
file, so a malformed file is a fault worth a warning.

**Where it is.** A strategy in a Run writes it in its own state directory,
`strategies/state/<host id>/`, as it does its ledger. `run_status.read_strategy`
reads there first. A strategy with no `ALGO_PAPER_RUN` of its own keeps its
script's name, which OpenAlgo does not know: the newest file in its directory is
its report, and the last by name of two written at once. Only when there is no
file of its own is the older shared directory read, `paper_data/runs_status`
(`/app/paper_data/runs_status` in the container), and the Run page then says so. `source` in the answer is `own`, `shared`, or
null with no report at all. A directory of its own that cannot be read, or a
file in it that cannot be vouched for, reads as unknown and never sends the
reader to the shared one, whose file may be months old. Stopping a Run leaves
the directory, so a stopped Run shows what its strategies last reported.

**Limit.** A strategy keeps its directory when an edit of the Run gives its seat
another script. Unless the new script has an `ALGO_PAPER_RUN` the earlier one
did not, the earlier one's last report is shown as its own until it first
reports, or until that report expires: normally 09:17 on the next trading day.

| Field | Type | Required | Meaning |
| --- | --- | --- | --- |
| `schema` | integer | yes | 1 |
| `run` | string | yes | Equals the file name without `.json` |
| `written_at` | ISO 8601 time with offset | yes | When the file was written |
| `valid_until` | ISO 8601 time with offset | yes | Live: `written_at` + 180 s. Final: 09:17 IST on the next NSE trading day. |
| `health` | `ok`, `warning` or `fault` | yes | The runtime's own verdict |
| `message` | string | yes | One sentence for a trader, written by algo-trading. A final file's names the date. |
| `since` | ISO 8601 time with offset | no | When the current health began; ignored if after `written_at` |

**What the reader answers**, `read(name, now)` returning
`{state, reason, message, as_of}`:

| Condition | State, reason | Shown |
| --- | --- | --- |
| No file | unknown, `absent` | "Unknown: no status reported" |
| Not a regular file (a directory, a FIFO, a device), or no permission | unknown, `unreadable` | "Unknown: the status file could not be read" |
| Over 4 KB | unknown, `too_large` | "Unknown: the status file is not in the expected form" |
| A name outside `[A-Za-z0-9_-]{1,64}` (checked before any path is built), not JSON, not an object, a required field missing or of the wrong type, a time without an offset or out of range, `health` not one of the three | unknown, `malformed` | "Unknown: the status file is not in the expected form" |
| `schema` not 1 | unknown, `wrong_schema` | "Unknown: the status file is in a format this OpenAlgo does not read" |
| `run` not the file name | unknown, `run_mismatch` | "Unknown: the status file names a different run" |
| `written_at` later than now | unknown, `future` | "Unknown: the status file is dated later than now" |
| `valid_until` more than 7 days after `written_at` | unknown, `over_long` | "Unknown: the status file claims to be valid for more than a week" |
| `valid_until` earlier than now | unknown, `late` | "Unknown: last report 10:15", or "Unknown: last report 8 Dec 15:10" when written on an earlier day |
| Otherwise `ok` | healthy, `reported` | "Healthy: <message>" |
| Otherwise `warning` or `fault` | warning or fault, `reported` | "Warning since 10:02: <message>" (or "Fault ..."); "Warning: <message>" without a usable `since` |

- Times are shown in IST. A report is current up to and including its
  `valid_until`.
- The message is shown as one line of plain text: control characters, terminal
  escapes and the bidirectional overrides are removed, runs of white space
  become one space, and over 200 characters it is cut to 197 and ends "...". An
  empty message shows the state alone ("Healthy").
- The 7-day cap guards against a writer fault: a Friday final file is valid for
  about 65 hours, longer over a holiday.
- A missing or late file is expected and not logged. Every other
  unknown is logged as a warning once an hour for each run and reason, so a new
  schema or a broken writer shows in the log without repeating on every
  refresh.
- A bad file never raises: no file can make the Runs pages fail.
- A Run's row shows the worst of its members' states: fault, then warning,
  then unknown, then healthy (`worst`).

## Over the API and MCP

An assistant, or any program holding the API key, can read Runs, start one and
pause one. Code: `restx_api/runs.py`, the `runs` toolset in `mcp/mcpserver.py`
and `services/notifier.py`.

| `POST /api/v1/runs` | MCP tool | Scope over HTTP | Answer |
| --- | --- | --- | --- |
| `/` | `runs_list` | `read:runs` | `id`, `name` and `state` of every Run |
| `/state` with `run_id` | `run_get` | `read:runs` | also `execution`, and each strategy's label, state and message |
| `/start` with `run_id` | `run_start` | `write:runs` | the state after it, and `notification` |
| `/pause` with `run_id` | `run_pause` | `write:runs` | also `did_not_stop` |

The key goes in the body as `apikey`. An answer never carries an account's key
or a strategy's settings.

**Stop, the Kill switch, create, edit and delete are not offered.** Stop ends a
Run for good and the Kill switch closes what it holds, so they stay on the Runs
page with a person in front of them. If either is ever added here, it must
first be confirmed explicitly by the operator, naming the Run, for that one
call. Start and Pause undo each other and need no such step.

| Refusal | `error_type` | Status |
| --- | --- | --- |
| No Run with that id | `not_found` | 404 |
| Starting a Run already trading, or pausing one that is not | `unchanged` | 409 |
| A Run's own rule, such as starting a stopped Run | `refused` | 400 |
| One Run started, or paused, too often | `rate_limited` | 429 |
| The state could not be read, or the change did not finish | `unavailable` | 503 |

`unavailable` is never an empty list or a Run shown as stopped. After a start
or pause it means part of the change may have been made, so read the Run before
trying again. A paused Run with a strategy that did not stop can be paused
again: that asks the strategy again.

**The operator is told of every start and pause**, by the endpoint and so
whoever called it: the action, the Run, who asked and through what, the result
and the time. An MCP client is named as it named itself (`over "MCP client
ChatGPT"`); a program calling the endpoint can name itself with `source`, and is
`API` if it does not. A name is plain letters, digits, spaces and hyphens, 40 at
most, and in quotes, so it cannot format the message or put a link in it. The
API key has no label to show.

`services/notifier.py` is the one door. `notify(text)` knows no channel; a
channel is a class with `send` and a line in `NOTIFIERS`. WhatsApp, through the
paired device, is the only one, and there is no fallback. A message that did not
go out leaves the change in place and comes back as `notification.sent` false
with the reason, and a `warning`.

**A change that did not finish is told too.** The state is saved before the day
is opened or the strategies are stopped, so a failure after that can leave a Run
trading, or a strategy running in a paused one. The message then starts
`CRITICAL: Run start did not finish` and gives the state as it is now, or
`unknown`, and the caller gets `unavailable`. Only a refusal that changed nothing
is told to the caller alone.

**The chat cannot be flooded**, because an account that sends too many messages
can be banned from WhatsApp and this is the operator's only alert channel. One
Run can be started 3 times a minute and 10 an hour, and paused as often, counted
apart so that a loop of starts cannot use up the pause (`RUN_CHANGE_RATE_LIMIT`).
Past that the call is refused, nothing is done and no message is sent. A call
that leaves the state as it was and would only repeat the last message about that
Run, such as asking a strategy that will not stop again, sends none for 15
minutes. A state that did change is always told. Both are kept in memory, so a
restart of OpenAlgo starts them afresh.

**Scopes.** `write:runs` is granted like `write:orders`: only while
`MCP_OAUTH_WRITE_SCOPE_ENABLED` is on, with a fresh 2FA code when the admin asks
for one for MCP, and under the write rate limit. A client connected before this
has neither scope until it is connected again.

### What the Runs did, over MCP

Six more tools read the files a Run leaves on the server. Code:
`mcp/run_state.py`, ported from algo-trading's `ops_mcp`. All are read only,
need `read:runs`, and stay in `OPENALGO_MCP_READ_ONLY=1`.

| MCP tool | Read from |
| --- | --- |
| `runs_status` | each strategy's status file (see "Runtime status") and newest `paper_audit/` file |
| `run_ledger` | `paper_ledger_<ledger name>.jsonl` |
| `run_audit` | `paper_audit/<day>-*.jsonl` |
| `run_events` | `strategy_run_events`: `day_opened`, `member_not_let_in`, `release_adopted` |
| `deploy_status` | `paper_data/deploy_status.json`, which algo-trading's deploy pipeline writes |
| `snapshot_status` | `paper_data/d2_closes_1514.csv`, and each D2 Run's `UNIVERSE_READY` event of today |

- **Whose Runs.** The tools ask `POST /api/v1/runs` for the Runs of the API
  key's owner and answer only for those. A name is unique to an owner, so it is
  never ambiguous. With OpenAlgo not answering within 10 seconds, all but
  `deploy_status` are unavailable.
- **Whose file it is.** A Run's strategies are the `run_member` entries in
  `strategy_configs.json` with its id, and each keeps its records in
  `strategies/state/<entry id>/`. A stopped Run has no entries, so its records
  are unavailable: a ledger of the same name in `paper_data/` is from before
  Runs. So are those of a Run with several strategies, which has no one ledger.
- **Under which name.** A strategy writes its records as its `ALGO_PAPER_RUN`,
  which need not be the Run's name; one that sets none is known by its newest
  status file. An audit file with events, none of them under that name, is
  unavailable and not an empty day.
- **Health has one reader.** `run_state.py` loads `services/run_status.py`, the
  one the Runs pages use, so the two cannot differ. Both files load on first
  use: without the reader only health is unavailable, and without `run_state.py`
  only these six tools are.
- **Secrets.** Every answer passes one redaction: a value under a name such as
  `APP_KEY`, `api-key`, `Authorization` or `pwd`, and inside a text `NAME=value`,
  JSON, `--api-key value`, a cookie line, a bearer token, `user:password@` in an
  address, and `key=`, `code=` and signatures in a query. **Not recognised:** a
  secret with no such name beside it, a PEM block, a name spelled with
  look-alike letters, and the names `auth`, `pin` and `sessionid`. Nor is every
  harmless value spared: `tokens: 12` and `pass: 3` are hidden.
- A D2 Run is told by its name starting with `d2`. Nothing on the host records
  it, so `snapshot_status` says in its answer that it assumes this.
- **Unavailable is never empty.** A source that cannot be read is an error
  naming the file and the first directory missing, which in the container is the
  mount it does not have. In `runs_status` and `snapshot_status` only the part
  that lacks it says so.
- **Not included:** whether a Run is set up correctly, which algo-trading's
  `make runs` and `make run-setup` check, and whether the deploy window is open.
- The stdio server is a process of its own and must not import
  `utils/logging.py`, which would rewrite the running app's `log/errors.jsonl`.
  So `run_state.py` and `services/run_status.py` use the standard library only.

## Not yet

- Members trade NSE and BSE equity intraday only.
- A source's own orders are not held to a limit; the members' copies are.
- In a Shared Run, two strategies holding opposite sides of one symbol at the
  15:15 square-off net in the account, and the square-off closes only the
  difference. Each strategy's own figures leave that netted part out for the
  day; the Run's total, read from the account, is exact.
- A strategy whose decisions depend on its capital gets a source per member,
  at that member's allocation; under Own or Pooled its capital moves from
  there, and its copies are scaled from the allocation.
