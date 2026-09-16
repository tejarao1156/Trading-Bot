# Setting it up, and where to run it

Rewritten 2026-09-09 against the code that exists. Every claim below was read
out of `src/` rather than recalled, and the ones that turned out to be false are
named as such — this file spent five days telling the operator that an Alpaca
key would unlock five years of bars, the option chain and paper execution, and
none of the three is true.

Everything is free. Partial is fine, and the honest headline is that the bot
runs today with **no credentials at all**: the live process on
`http://127.0.0.1:8787` reports capability level **L0** with none set.

---

## 1. Credentials: what each one actually does

Copy the template and fill in what you have. It is already in `.gitignore`.

```bash
cp .env.example .env
chmod 600 .env
```

`.env` is read once at startup by `load_dotenv` (`src/tbot/storage/postgres.py:74`,
called from `src/tbot/app.py:1300`) and never overwrites a variable already in
the environment.

| Key | State | What it really does |
|---|---|---|
| `OPENROUTER_API_KEY` | **live** | The only credential the bot spends. `src/tbot/app.py:738`. Without it the agent layer is skipped and the deterministic path decides alone — a supported configuration, not a degraded one. |
| `SUPABASE_DB_URL` | **live** | The Postgres mirror's DSN, `src/tbot/storage/postgres.py:173`. Without it: "no SUPABASE_DB_URL; running on local storage only". |
| `TBOT_ALLOW_YAHOO` | **live** | Not a credential, and the most consequential switch in the file. See below. |
| `ALPACA_API_KEY`, `ALPACA_API_SECRET`, `SUPABASE_SERVICE_KEY` | **redaction only** | Read at `src/tbot/app.py:773-774` and passed to the model client as `secrets=`, so their literal values are scrubbed from every prompt. An Alpaca secret has no recognisable shape, so the patterns at `src/tbot/llm/client.py:52` would miss it. Nothing else reads them. |
| `SUPABASE_URL`, `ALPACA_PAPER` | **dead** | No reader anywhere in `src/`. |
| `FRED_API_KEY`, `REDDIT_CLIENT_ID`, `REDDIT_CLIENT_SECRET` | **dead** | `src/tbot/data/sources.py:7` says Reddit and FRED "are declared here but disabled until credentials arrive". No `SourceSpec` for either exists. There is nothing for a key to enable. |

### Correcting what this file used to say about Alpaca

It said Alpaca was "the single most valuable item" and unlocked five years of
5-minute bars, the option chain, real-time underlying prices and paper
execution. Measured against the source on 2026-09-09:

- **No Alpaca client, fetcher or broker adapter exists.** `SimulatedBroker`
  (`src/tbot/broker/simulator.py:76`) is the only concrete subclass of `Broker`
  (`src/tbot/broker/base.py:97`), whose own docstring still promises "three
  implementations". There is one.
- **No `SourceSpec` points at an Alpaca host** (`src/tbot/data/sources.py`).
  `"alpaca_news": 0.80` in `src/tbot/data/news.py:132` is a reliability prior
  for items that never arrive.
- Bars come from Yahoo (`src/tbot/data/bars.py`), the chain from Cboe and
  Nasdaq (`CHAIN_SOURCES`), execution from the internal simulator.
- The old claim that without Alpaca "the ladder holds it in a defensive state"
  is false: the running bot is at L0 with no Alpaca key set.

Send the keys anyway if you have them — a scrubbed value cannot leak into a
free-tier prompt that trains on its input — but they unlock no feed today.
Wiring an Alpaca adapter is real remaining work, and the historical event study
is still blocked on it (`src/tbot/web/api.py:167`, the one `PLANNED` row).

### The switch that matters: `TBOT_ALLOW_YAHOO`

Yahoo's API and feed hosts both publish `User-agent: * / Disallow: /`, verified
2026-09-04, so every Yahoo source ships **off** (`src/tbot/data/sources.py:74`,
`src/tbot/data/bars.py:308`). Yahoo is currently the only source of five-minute
bars, so with it off, MACD, RSI, the regime read, the opening drive and the
realised-volatility baseline all go quiet. Turning it on is a terms-of-service
decision the operator makes; the code states the position and does not make it.

### OpenRouter quota, honestly

Free models allow 20 requests a minute and **50 a day**. A one-time purchase of
about $10 in credits raises that to 1,000 a day, and the credits are never spent
because `:free` calls still cost nothing. Measured TSLA news volume is 25 to 40
items a day, and the daily call cap ships at 45
(`llm_daily_call_cap`, `src/tbot/config.py:283`), so 50 is workable. Extra
accounts do not help; the quota is governed per person.

---

## 2. Where to run it

The old version of this file asked one question — *"Will this Mac stay awake and
online 09:30 to 16:00 Eastern?"* — and offered no alternative. There are now two
paths, and the question is still the right one for the first.

### Path A — on this Mac, under launchd

`tbot --install-service` writes a LaunchAgent
(`src/tbot/ops/service.py`, label `ai.wybe.tbot`). `RunAtLoad` starts it at
login; `KeepAlive` with `SuccessfulExit` false restarts it whenever it exits
non-zero; `ThrottleInterval` stops a job that fails instantly from spinning. It
is a LaunchAgent and not a system daemon on purpose: it runs as the user, needs
no root, and a bot that needed `sudo` to install would be the worse trade.

The plist is written at mode 0600, because `--install-service` copies every
`TBOT_`, `ALPACA_`, `OPENROUTER_` and `SUPABASE_` variable into
`EnvironmentVariables` — launchd reads no shell profile — so the file holds the
OpenRouter key and the Supabase password.

**What this path does not survive:** the machine sleeping. launchd restarts a
dead process, not a suspended one, and a laptop that sleeps at 11:00 Eastern
simply has no cycles between then and when it wakes. So the question stands:

> **Will this Mac stay awake and online 09:30 to 16:00 Eastern?**

If the answer is no, `caffeinate -dimsu` for the session, or `pmset` on a
schedule, or move to path B on a machine that does not sleep.

Be precise about what a sleep costs, because this file used to overstate the
handling. There is **no session-truncation detector.** What exists is:

- an in-process watchdog and supervisor that catch a *stalled* loop and name it
  a stall rather than reporting a clean exit (`src/tbot/ops/supervisor.py`);
- `heartbeat_age_s` on `/api/status`, which is how anything outside the process
  can tell the loop stopped;
- impairment on the reflection, which excludes a lesson taken while the
  capability ladder was below L3 (`src/tbot/learning/reflection.py:168`).

A sleep produces no decisions, so there is nothing to mark impaired. It leaves a
hole in the record, and the honest statement is that the hole is visible in the
cycle count and the heartbeat, not labelled.

### Path B — in Docker

`Dockerfile` and `docker-compose.yml` are in the repo root.

```bash
docker compose build
docker compose up -d
docker compose logs -f
```

What it gets right, and why each is deliberate:

- **`python:3.12-slim`, not alpine.** pandas, numpy, scipy, pyarrow and lxml all
  ship manylinux wheels and none ships a musl wheel.
- **`tzdata` reinstalled, and verified present in the base first.**
  `ZoneInfo("America/New_York")` is on the path of every price, expiry and
  session boundary in this system.
- **`TZ=UTC` inside the container, on purpose.** The code names Eastern
  explicitly wherever the market's date matters, so setting `TZ` to Eastern
  would only hide any place that forgot to.
- **`TBOT_DRY_RUN=true` baked into the image.** Live trading is a decision the
  operator makes per deployment, never a property of the artefact.
- **`TBOT_BIND_HOST=0.0.0.0` inside, published to `127.0.0.1:8787` outside.**
  uvicorn otherwise binds the container's own loopback and `-p 8787:8787`
  publishes a port nothing listens on — measured 2026-09-08: 000 from the host,
  200 from inside the same container. The dashboard has no authentication, so it
  is not published on every interface.
- **A healthcheck that reads `heartbeat_age_s`, not the port.** A dashboard
  answering 200 while the trading loop has stopped is a failure this repository
  has already shipped once.
- **`restart: unless-stopped`, not `always`.** `always` restarts on daemon start
  even after you deliberately stopped it, which is how a bot you switched off
  comes back trading on a reboot.
- **A named volume, not a bind mount.** The ledger is SQLite in WAL mode, and
  Docker Desktop's VirtioFS bind mounts are the one class where WAL is
  unreliable — SQLite downgrades to `delete` mode silently rather than failing.

#### What containerising does NOT solve

Four things, stated plainly because the image looks like it solves all of them.

1. **It does not keep the Mac awake.** Docker Desktop runs a Linux VM *on this
   laptop*. The VM sleeps when the laptop sleeps. Path B answers the uptime
   question only when the host is a machine that does not sleep. Running it in
   Docker on the same Mac changes the supervisor, not the availability.

2. **IP reputation from a datacentre address.** Moving to a VPS or a cloud host
   changes the source address of every request, and this bot's entire data
   supply is free public endpoints reached without a key: Cboe's delayed-quote
   CDN, Nasdaq's chain API, StockTwits (rate-limited per IP, 200 requests an
   hour, `src/tbot/data/sources.py:318`), and a dozen RSS feeds. Residential
   addresses and datacentre ranges are not treated alike by CDNs, bot filters or
   rate limiters. This has **not been measured from a datacentre address** —
   nobody has run this image outside this Mac — so the correct statement is that
   it is an untested risk, not a known cost. The failure mode to watch for is a
   401/403/429 that a healthy source never returned here, and the health panel
   will show it as a source going unhealthy on request success rather than on
   content age.

3. **Nothing enforces one instance.** There is no lock file, no `flock`, no
   pidfile and no advisory lock anywhere in `src/` — grep for `fcntl`, `flock`,
   `lockfile` and `pidfile` returns nothing. Two containers, or a container and
   the launchd job, will both run the loop, both write to their own `/data`, and
   both place orders once `TBOT_DRY_RUN=false`. Writes are idempotent on a
   natural key *within one store*, which does not help across two stores. Run
   one, and `launchctl unload` the LaunchAgent before you `docker compose up`.

4. **A volume is not a backup.** `tbot-data` holds everything irreplaceable —
   the trade ledger, the lessons, the trial registry, the lab journal, the LLM
   spend ledger. `docker volume rm`, a stray `--rm`, or a host disk failure
   loses all of it, and `lessons.json` has already been destroyed once on this
   machine. Take an off-host copy on a schedule, with the container stopped
   because a live WAL makes the tar inconsistent:

   ```bash
   docker compose stop tbot
   docker run --rm -v tbot-data:/data:ro -v "$PWD":/out busybox \
     tar czf /out/tbot-$(date +%Y%m%dT%H%M%S).tgz -C /data .
   docker compose start tbot
   ```

One more, smaller: **Docker does nothing with an unhealthy container.** It marks
it and moves on. The escalation is the process exiting non-zero, which the
restart policy then acts on.

---

## 3. The one decision that is not a credential

**Cash or margin?** `account_type` defaults to `margin`
(`src/tbot/config.py:39`). A cash account cannot hold spreads at all, which
would leave only single legs; margin needs a $2,000 minimum, and the capital
default of $5,000 clears it. Margin is recommended.

Note that `day_trade_policy` is on the dead list — declared in `DEFAULTS` and
consulted by nothing (`tests/test_config.py:167`). Setting it changes no
behaviour today.

---

## 4. Storage

Local SQLite is the primary store by design and the bot runs indefinitely
without Supabase. What you lose without it is the shared view and access from
another machine.

Two Supabase limits worth knowing: the free tier is 500 MB and pauses after
seven days of inactivity. Raw option snapshots go to local Parquet because they
would fill 500 MB in under two days.

`parquet_dir` was on the dead list for the whole life of the project — derived
inside `load_config` and read by nothing, with no parquet file ever written.
It now has a writer: `src/tbot/storage/option_book.py`, called every cycle from
`Application._record_history`, which records a bounded research band of the
per-contract book (|delta| 0.02–0.70, dte ≤ 60 — 602 of 4,720 contracts on the
captured 2026-09-03 book) partitioned by the **Eastern** trading date.

Measured: 45,161 bytes for one snapshot written alone, at 6.9 ms; modelled over
a 390-cycle session, 6.34 MB at the default merge setting, at a 5 ms median and
5.4 ms p90 per cycle — on a stage that runs after the trading decision and
outside the 15-second ingest deadline. `tbot --status` prints what is on disk, and
`tbot.storage.option_book.load_option_book(parquet_dir, start, end)` loads a
date range back into a DataFrame. Turn it off with
`TBOT_OPTION_BOOK_ENABLED=false`.

---

## 5. The day-one probes, and how they came out

Five assumptions were load-bearing. Recording the answers rather than leaving
the questions is the point of this section.

| # | Probe | Outcome |
|---|---|---|
| 1 | Do paper keys return consolidated 5-minute bars? | **Never run.** No Alpaca integration was built; bars come from Yahoo, capped at ~85 days of 5-minute history. |
| 2 | Do free option snapshots carry usable greeks and IV? | **Answered elsewhere.** Nasdaq publishes neither; both are solved locally. Cross-checked against Cboe over 2,348 shared contracts: median mid difference $0.000, IV within 0.3 percentage points. |
| 3 | Does the Cboe endpoint survive a day of polite polling? | **Yes.** It is the critical chain source, `critical=True`, polled at most once a minute, 93% two-sided quotes measured live. |
| 4 | Does a paper limit order fill near the repriced estimate? | **Not yet answerable** — no venue is connected. The internal simulator is pessimistic by construction. |
| 5 | Do writes stay inside the Supabase storage budget? | **Not measured**; the mirror runs behind a local queue and SQLite remains the system of record. |
