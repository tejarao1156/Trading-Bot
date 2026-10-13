# Real-time feed probe (REALTIME-FEED, step 0)

The operator's requirement (13 Oct 2026): "everything has to be real time ... it
has to understand where the price is and should be able to exit if something
goes wrong." Polling REST every 5 seconds is the most this account's request
budget can fund. Sub-second data needs a PUSH feed, and the one candidate that
costs nothing extra is the stream built into the Webull SDK the repository
already installs (`webull/data/data_streaming_client.py`, MQTT, categories
`US_STOCK` and `US_OPTION`). The repository has never used it: its only
connection, on 18 Sep, was refused with `rc 104 Invalid AppKey` on a placeholder
key.

Three facts decide everything and none of them is in a document:

1. Is this account's DATA key **entitled** to push quotes for `US_STOCK` and
   `US_OPTION`, on the sandbox and on the production data host?
2. What is the **session limit**: does a second session displace another?
3. What is the real **message rate** for TSLA and for one option contract, and
   how old is a message when it arrives?

`scripts/webull_stream_probe.py` answers them in one run and prints one JSON
object. It is run by the operator, never by an agent. It places no order,
imports no order client and writes nothing but stdout and the optional `--out`
file.

## The command

From the repository root, after 16:05 ET (or on a weekend or holiday):

```
./.venv/bin/python scripts/webull_stream_probe.py --option TSLA261014C00380000 --seconds 60 --out /tmp/webull-stream-probe.json
```

* `--option` is one contract in compact OCC form: the root, `YYMMDD`, `C` or
  `P`, and the strike times 1000 as eight digits (`380.00` is `00380000`). Pick
  one near the money on the nearest expiry; a far-out-of-the-money contract may
  genuinely not tick for a minute and the probe will say so rather than guess.
  Without `--option` only the stock leg is tested, and the summary says that is
  not enough to build on.
* `--seconds` is the listening window: default 60, at most 300.
* `--out FILE` also writes the same JSON. An existing file there must itself be
  JSON (a previous result), so `--out .env` cannot destroy the credentials.
* `--dry-run` prints the plan and whether the run would be refused, reads no
  credential and opens no connection.
* `--connect-timeout S`: how long to wait for the stream to accept the
  connection (default 30). The SDK's own HTTP configuration and token requests
  run inside that deadline, each bounded at 5 s to connect and 10 s to read, so a
  timeout can be the token step and not the stream; the report says so.
* `--mqtt-host HOST`, `--mqtt-port PORT`, `--no-tls`: the SDK's own defaults are
  used unless given (region host, port 1883, TLS). See "If it cannot connect".
* `--token-dir DIR`: where the SDK keeps its access token (see "Side effects").

**Run it twice, to settle the sandbox against production.** The credentials and
host are read exactly as the bot's quotes reader reads them: the bot's own
`.env` loader, then `WebullQuotes.from_env`, so the variable NAMES are
`WEBULL_DATA_APP_KEY`, `WEBULL_DATA_APP_SECRET`, `WEBULL_DATA_ENDPOINT` (default
`api.sandbox.webull.com`) and `WEBULL_DATA_REGION` (default `us`). A name set in
the shell wins over the file, so the production run is:

```
WEBULL_DATA_ENDPOINT=api.webull.com ./.venv/bin/python scripts/webull_stream_probe.py --option TSLA261014C00380000 --out /tmp/webull-stream-probe-prod.json
```

The trading keys are never read: the loader adds every name in `.env` to the
process environment and the probe removes every name it added beyond the four
above, before anything else runs. The output carries only the NAMES of the
variables that were present or missing.

## What an after-hours run can and cannot settle

Options trade 09:30 to 16:00 ET and TSLA's stock trades in extended hours. So:

* **After the close** the run still answers: does the stream accept this key on
  this host (`AUTH_FAILED` or not), is the subscribe call refused with a
  permission answer (`CONNECTED_BUT_NOT_ENTITLED`), is there a session limit.
  The option leg will usually report no data and the verdict
  `CONNECTED_NO_DATA_MARKET_CLOSED`: that is "nothing to judge", not a failure.
* **The message rate and the lag of an option contract can only be measured
  while the session is open.** That run needs `--allow-market-hours`, and the
  probe refuses without it, whenever the regular session is open or would open
  during the run's worst-case window (a run started at 09:29:30 is refused).
  Pass the flag knowingly: the bot is trading, the probe shares the key's
  request quota (about five REST calls: configuration, token, two subscribes, one
  unsubscribe), and a second streaming session on the same key could displace
  another consumer. Keep `--seconds` short (60).

## Measuring the session limit

One probe holds one session. To see whether a second session displaces the first,
or is refused, run two against the same key, after the close: start the first
with `--seconds 120 --out /tmp/probe-a.json`, and about 30 seconds later the
second with `--seconds 60 --out /tmp/probe-b.json`, from another terminal.

* The second is refused with `connect.rc` 105 (`connection limit exceeded`):
  the limit is per key and the first keeps its session.
* The first shows `messages.notices.preempted: true`, or ends early with
  `connection_lost_after_s` set while the second streams: the newer session
  takes the permission and the older loses it.
* Both stream: more than one session is allowed; the number of sessions the
  watch can use is then bounded by something else, and this probe has not
  measured it.

## Reading the JSON

| field | meaning |
|---|---|
| `verdict`, `cause` | one of the five verdicts below, and the reason, in words |
| `exit_code` | 0 verdict reached, 1 `ERROR`, 2 refused or bad usage (nothing sent), 3 verdict reached but `--out` could not be written |
| `market` | the exchange-calendar state at the start and end; `closed_throughout` is what makes "no data" a non-finding |
| `config` | venue (`sandbox`, `production`, `custom`), hosts, port, the names of the variables present and missing, never their values |
| `connect` | `connected`, `refused` (with the SDK's code and its plain meaning), `timeout`, or `error`; milliseconds to CONNACK |
| `subscribe` | per leg: `accepted`, `refused` (HTTP status, venue error code, kind `auth` or `entitlement` or `other`), `error`, `unconfirmed` or `not_attempted` |
| `legs.US_STOCK`, `legs.US_OPTION` | per leg: message counts by payload type, first and last message times (America/New_York), the exchange stamps of the first and last, `gap_ms` (median and nearest-rank p90 between arrivals), `messages_per_second`, `lag_ms` (receive clock minus the payload's own timestamp; `negative` counts future-stamped payloads, a clock-skew warning), `bid_ask` (distinct bids, asks and pairs, top-of-book changes, whether sizes were present), and the leg's own `verdict` |
| `messages` | totals, symbols that matched no subscription, decode failures by type, and `notices`: type 1001 status (`rtt`, `drop`, `sent`) and type 1002 permission preemption |
| `teardown` | whether it unsubscribed, disconnected, and the stream thread stopped |
| `stream_end` | how the SDK's loop ended, named and scrubbed |

With both legs the overall `verdict` is the WEAKEST leg; each leg's verdict is in
`legs`. A leg is "streaming" at 3 or more data messages; fewer than that with the
session open is silence.

## The five verdicts and what to do next

### `ENTITLED_AND_STREAMING`

Every requested leg was accepted and delivered at least 3 data messages, and the
data was not delayed (median lag under 60 s while the market was open). If the
summary says `US_OPTION was NOT tested`, it is not this verdict's evidence for
options: rerun with `--option`.

**Next: the build plan for a push-fed watch.** Not built; this probe is its
step 0, and the numbers it printed are the inputs.

1. One stream session owned by the app, off the cycle thread, with one session
   id per process and an `atexit` unsubscribe. Subscribe only what it needs:
   the held contracts, the contracts an entry is being sized on, and the
   underlying. Size the subscription to the rate the probe measured and to the
   session limit it found.
2. A latest-quote store written by the stream thread and read by the cycle and
   the exit watch: `(bid, ask, sizes, exchange stamp, receipt time, source)` per
   contract under one lock, nothing else shared.
3. The exit watch and the entry pricing read the push quote **only when it is
   fresh** (age against its own measured gap, per the cadence rule: 90th
   percentile, never the median) and fall back to the 5 s REST poll when it is
   not. Never mix the two sources inside one snapshot; the provenance tag says
   which one priced a decision.
4. A defined degraded mode: stream down, preempted, or silent is a capability
   ladder level, reconnect with backoff behind a per-host breaker, and the
   trading loop never waits on the stream.
5. Sizes are `None`, never zero, when the venue sends none (`bid_ask` in the
   output says whether it does).
6. Guard each of these with a test named after the mistake, and run it against
   the live stream before believing it.

### `CONNECTED_BUT_NOT_ENTITLED`

Connected, but this key is not permitted push data for the leg named in `cause`:
the subscribe was refused with an entitlement answer (HTTP 403, or a code naming
stream data, a subscription or a permission), or it was accepted and nothing
arrived while the market was open (silent), or the data was delayed.

The repository's earlier research (`docs/REALTIME-coverage-and-sourcing.md`,
`docs/REPORT-data-sources-2026-09-18.md`, not re-verified by this probe) already
read Webull's own text: market-data subscriptions bought in the mobile app or
the desktop platform "are independent of OpenAPI" and "you need a separate
subscription specifically enabled for OpenAPI usage"; US options need "OPRA
Real-Time Non-display". The probe shows which half of that is true for this key.

What to ask Webull, in one message:

* Does OpenAPI market data honour the consumer OPRA subscription on this
  account, or does API access carry its own entitlement ("OPRA Real-Time
  Non-display")? What does it cost?
* Does the entitlement apply to the sandbox host, or to production only?
* How is it enabled for the data app, and is the stream host the same as the
  REST host for this key?

Alternatives the earlier research named, if Webull will not or cannot:

* **Tradier**, brokerage account: real-time OPRA with no vendor fee on the Lite
  plan, per-side quote timestamps. Open items from that research: professional
  status for an automated non-display bot is unaddressed in their public
  documents, streaming permits one market session at a time, and the sandbox is
  15-minute delayed.
* **Interactive Brokers**: OPRA L1 at about $1.50 a month non-professional,
  100 concurrent market-data lines by default. That is about 4% of the chain,
  which ruled it out for the chain, and is ample for a push-fed watch of the
  held contracts plus a few candidates, which is exactly this use.

### `CONNECTED_NO_DATA_MARKET_CLOSED`

Connected, subscribed, accepted, fewer than 3 data messages, and the regular
session was closed for the whole run. **Not a failure and not a finding about
entitlement.** Rerun while the session is open (see above) with a near-the-money
contract. If the subscribe had been refused you would have seen
`CONNECTED_BUT_NOT_ENTITLED` even now.

### `AUTH_FAILED`

The key could not be authenticated, at one of three steps: the stream refused
the connection (code 3 blank key, 103 authentication failed, 104 invalid app
key); the SDK's HTTP configuration or token request, which runs before the stream
is dialled, was refused with a 401 (`connect.result` is `http_refused`); or the
subscribe call answered 401 `UNAUTHORIZED` ("invalid credentials, or the key is
for another environment"). Code 104 is what 18 Sep returned.

If `connect.result` is `token_failed` the key itself was accepted but its access
token is not verified: a two-factor approval is probably waiting in the Webull
app. Approve it and run again. The SDK's own text for that error carries the
first and last six characters of the token, so the probe prints a plain-words
meaning instead and never the SDK's message.

* A sandbox key is refused by the production stream and the reverse. Check
  `config.venue` and `config.mqtt_host_sdk_default`: the SDK resolves its stream
  host from the region alone, so a sandbox run goes to the production stream
  host unless you pass `--mqtt-host` with the sandbox stream host from Webull's
  developer portal. This script does not guess one.
* Confirm the pair is the DATA key (`WEBULL_DATA_APP_KEY`), not the trading key,
  and that `WEBULL_DATA_ENDPOINT` is a bare hostname (the loader keeps an inline
  `#` comment as part of the value; the probe refuses it by name).
* Do not retry in a loop: each attempt is a request against the key's quota.

### `ERROR`

The probe could not judge. `cause` says why. The common ones:

* `no CONNACK from the stream before the deadline`, or a DNS, TLS or socket
  error: the host or port is wrong, or a network path is blocked. The SDK
  defaults to port 1883 with TLS; try `--mqtt-port 8883`, and `--no-tls` only if
  Webull's documentation says the port is plain. Nothing in this repository
  verified either.
* `connection limit exceeded` (code 105): another session holds this key's
  limit. That is the session-limit answer; find the other session before
  anything else.
* a permission-preemption notice (type 1002): another session took this key's
  quote permission while the probe was listening.
* a refusal that is neither an auth nor an entitlement answer (a 417 for a
  malformed contract symbol, a 429, a 5xx): fix the cause and rerun.
* messages arrived for a symbol that matches no subscription: the venue names
  the contract in a form the probe does not map. The unmatched symbols are
  listed under `messages.unmatched_symbols`.
* the run was interrupted.

## Side effects, stated

* **Request quota.** About five REST calls on the key's quota (configuration,
  token, one subscribe per leg, one unsubscribe), plus one MQTT session.
* **The SDK's token file.** The stream client creates or reuses an access token
  and writes it to `conf/token.txt` under the working directory: the same file
  the bot's quotes reader and the other Webull scripts use, git-ignored. The
  probe cannot prevent that without skipping the SDK's own token step. Run it
  from the repository root so it shares the bot's token rather than creating a
  second; `--token-dir DIR` points it elsewhere at the cost of a fresh token and
  possibly a two-factor approval.
* **No log file.** The SDK's own thread helpers ignore their `logger_enable`
  argument and attach a stdout handler and `webull_data_streaming_sdk.log`; the
  probe runs the loop itself with logging off and detaches the SDK's loggers.
* **No identity.** The probe builds no header, user agent or URL. The SDK's own
  signed request headers carry the app key and are never logged here.

## Pre-registered criteria (`stream-probe-criteria/1`)

| criterion | value |
|---|---|
| streaming | at least 3 data messages (quote, snapshot or tick) on the leg |
| delayed | median of (receive clock minus the payload's own timestamp) of 60 s or more, judged only while the market was open the whole run |
| gap and lag percentiles | nearest rank |
| overall verdict | the weakest leg |
| market closed | the exchange calendar has no regular session at the start or the end of the run |
| refused to run | the regular session is open or touches the run's worst-case window, without `--allow-market-hours` |

## Not verified by whoever built this

* **No network was used to build or test the probe.** Every test runs against a
  fake client whose signatures are checked against the installed SDK, and the
  SDK's own decoders are driven on constructed protobuf bytes. It has not been
  run against a venue.
* The defaults (the SDK's region host, port 1883, TLS) are the SDK's, untested
  here; the sandbox stream host is unknown and is not guessed.
* The meaning of notice types 1001 and 1002 comes from the SDK's own
  docstring; the venue's error code names come from the earlier research notes
  cited above. Neither was re-measured.
* Whether a second session displaces the first, or only the second is refused
  (code 105), is exactly what the probe exists to observe; it is not assumed.
