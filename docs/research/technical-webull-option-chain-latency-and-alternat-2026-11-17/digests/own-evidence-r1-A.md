# Own-evidence digest, round 1, assistant A
Question: why are Webull option-snapshot requests slow, and why do they time out in US market hours, measured from this machine?
Measured 2026-11-17, 14:51-14:58 ET (host clock), on the live bot machine. Read-only. No credentials read.

Abbreviations. SDK = `.venv/lib/python3.12/site-packages/webull/` (package `webull_openapi_python_sdk` 3.0.0). ERR = `logs/tbot.err.log` in the repo. HW = `~/.trading-bot/held_watch/*.jsonl`. CSV = `/Users/tejaraognadra/tbot-wt/webull-quality/2026-11-17.csv`. Class: measured (a number I computed from a file or a probe), code-read (read in source), derived (arithmetic on measured values), inference (my reasoning from the above), unverified (belief, no evidence this run).

## Summary in six lines
1. Every snapshot failure since 2026-11-03 is a READ timeout at 3.0 s. No connect timeouts. The TCP+TLS connection came up; the server then sent no bytes for 3 s.
2. Read timeouts are a session-hours problem: 245-428 per session day since 2026-11-10, against 0-9 per day outside 09:00-16:00 ET. Step change between 2026-11-09 (78) and 2026-11-10 (330).
3. Today about 1.1 read timeouts per minute, about 10% of option-snapshot requests. Same rate before and after the test-load window ended at 14:25.
4. The SDK opens a new `requests.Session` per call, so a new TCP+TLS connection per request. That cost measured about 61 ms to the CDN edge. It cannot explain 3 s waits.
5. `api.webull.com` is behind CloudFront. The slow part is beyond the edge and is not visible from our side with the data we hold.
6. The host is under real memory pressure (swap 97.6% used, pressure level 2, load about 12 on 8 cores). It is a plausible contributor. It is not shown to be the cause.

## Q1. Latency profile

C1.1. HW covers market hours only. Ticks exist for hours 09-15 ET and nothing outside. An off-session latency profile cannot be built from HW.
- Source: python tally of every `latency_ms` by hour, all 11 HW files (hours seen: 09-15 only). Class: measured. Confidence: high.

C1.2. HW `latency_ms` is the whole `builder.refresh` call for one option request plus one stock request, not one request.
- Source: `src/tbot/app.py:2510-2516` (clock read before and after `hw.builder.refresh(...)`); tick field `"requests":{"option":1,"stock":1}` in `2026-10-23.jsonl`. Class: code-read. Confidence: high.

C1.3. HW latency by day, ms for the 2-symbol watch (option+stock). The day-by-day rise is visible, not monotonic.

| day | n | p50 | p90 | p99 | max |
|---|---|---|---|---|---|
| 10-23 (13:57-15:00 only) | 431 | 403 | 552 | 1477 | 1921 |
| 10-28 | 619 | 226 | 1005 | 2188 | 3869 |
| 10-29 | 44 | 230 | 1157 | 1366 | 1374 |
| 11-04 | 1190 | 653 | 1549 | 3026 | 7627 |
| 11-05 (09:30-09:43 only) | 50 | 250 | 363 | 571 | 595 |
| 11-06 | 1521 | 415 | 682 | 1959 | 3580 |
| 11-09 | 2059 | 396 | 1792 | 3485 | 8445 |
| 11-10 | 1383 | 529 | 1969 | 3714 | 6958 |
| 11-12 | 1285 | 558 | 2037 | 3670 | 5510 |
| 11-16 (13:55-15:59 only) | 603 | 403 | 1677 | 3073 | 3733 |
| 11-17 (09:30-14:51) | 873 | 747 | 3501 | 7690 | 15535 |

- Source: `~/.trading-bot/held_watch/<day>.jsonl`, script run at `nice -n 19`. Class: measured. Confidence: high for the numbers. Medium for "worse over time": days cover different hours and different run lengths, and 11-05, 10-29 are tiny.
- Same-hour comparison: 14:00 hour p50 is 723 ms on 11-17, 413 on 11-16, 590 on 11-12, 337 on 11-06, 360 on 11-09. Today is the slowest of the five at the median. Class: measured.
- The p90 rises from 0.55-1.2 s in October to 1.7-2.0 s on 11-09..11-16, and to 3.5 s today. Today's p90 passes the 3.0 s read timeout.

C1.4. By hour of day, HW shows no consistent pattern. 11-04 p50 climbs through the day (410, 613, 734, 1039 at hours 12-15). 11-09, 11-10, 11-12, 11-16 are flat across hours (p50 within about 330-670 ms). Today the opening hour is the worst (09:30-09:50 p50 942-1691 ms) and p50 is 550-1270 ms in every 10-minute bucket after that.
- Source: HW hourly tally and 10-minute buckets for 11-17. Class: measured. Confidence: medium (one-day hourly curves are noisy).

C1.5. Read timeouts in ERR, per day. The step is 2026-11-09 to 2026-11-10.

| period | snapshot-failed lines (all are read timeouts) |
|---|---|
| 10-01..11-02 | 0-51 a day, median about 7; spikes 10-07 (36), 10-28 (47), 10-30 (51, mostly non-timeout) |
| 11-03..11-06 | 29, 32, 37, 37 |
| 11-09 | 78 |
| 11-10, 11, 12, 13 | 330, 245, 273, 342 |
| 11-16, 11-17 (to 14:53) | 428, 365 |
| weekend 11-07/08, 11-14/15 | 1, 0, 4, 0 |

- Failed symbols per day: 11-10 6,556; 11-13 6,795; 11-16 8,536; 11-17 7,281. A line is one 20-symbol batch.
- Source: streamed `logs/tbot.err.log` with a python tally (lines containing "snapshot failed for N symbol(s)" and "Read timed out"). Class: measured. Confidence: high. The same scan found no day on or after 11-03 with a non-timeout snapshot failure, and none labelled a connect timeout.
- Earlier single-day spikes (10-07, 10-28) returned to the low level the next day. The current level has held for six sessions (11-10, 11, 12, 13, 16, 17). Class: derived.

C1.6. The `read timeout=` value in the failed lines is 3.0 s in all but a handful (11-16: 425 of 428 lines carry `read timeout=3.0`, 3 carry 2.0; 11-17: 4 lines carry 2.0, three of them pre-market at 05:xx, the rest 3.0).
- Source: second ERR scan, hours 09-15 on 11-16 and 11-17. Class: measured. Confidence: high.

C1.7. Session against off-session by count. Since 11-10 each session day carries about 22-92 timeouts in each hour from 10:00 to 15:59 ET. Hours before 09:00 and after 16:00 carry 0-3, in total fewer than 10 a day.
- Source: ERR hourly tally, 11-10..11-17. Class: measured. Confidence: high for the counts. Confound: this is a count, not a rate. The off-session request rate is not known from my evidence (CSV starts 09:27). I cannot say the off-session timeout rate is lower per request.
- A related fact: from about 05:00 to 07:30 ET the chain is refused for coverage almost every cycle (`hot coverage` lines, 30-60 per hour) with no read timeouts. So refusals are not the same event as timeouts. Class: measured. Whether requests were dispatched in those hours: not checked.

C1.8. 2-symbol watch against 20-symbol batches. The log holds only failures, never the latency of successful batches. So no latency comparison is possible from the log. What I have is a tail comparison:
- Today about 10% of option-snapshot requests time out at 3.0 s (CSV: 362 snapshot failures in 3,424 option-snapshot requests, 09:27-14:53; the request count may include the watch's own requests, so the ratio is approximate). Class: derived. Confidence: medium.
- Today the 2-symbol watch p90 is 3.5 s, so about 10% of watch ticks also take 3 s or more.
- The two tails are of the same size. Medium-low confidence inference: the delay does not scale with the number of symbols (1-2 against 20). It looks like a per-request wait on the server side, not payload size. Class: inference.

C1.9. Rate limit is not the cause today. CSV `rate_limit_lines` is 0 in every minute 09:27-14:53. A recent held tick shows `option window 18/60` (ERR, 14:53:41). Class: measured. Confidence: high.

## Q2. The SDK and the client (all paths under `SDK` unless stated)

C2.1. A new `requests.Session` is made for every request, so a new TCP connection and a new TLS handshake for every request. There is no keep-alive reuse and no connection pool kept between calls.
- Source: `core/http/response.py:126` (`with Session() as s:`), `:140-158` (prepare, then `s.send(..., timeout=(connect, read), allow_redirects=False, ...)`). The `with` block closes the session and its pool at exit. The bot's own docstring says the same: `src/tbot/data/webull_quotes.py:438` ("`requests.Session` per call"). Class: code-read. Confidence: high.
- Cost measured to the edge: see C3.2. About 61 ms cumulative (DNS 4 ms, TCP 25 ms, TLS done at 61 ms). Class: measured, n=1.

C2.2. Every request is signed, on the calling thread. HMAC-SHA256 over the composed string plus a SHA-256 hex digest and a random UUID nonce.
- Source: `core/client.py:256` (`headers = signer.sign(request)`); `core/auth/composer/default_signature_composer.py:62` (signer spec `sha_hmac256_new`), `:66` (nonce `common.get_uuid()`), `:79` (`common.sha256_hex`); `core/auth/algorithm/sha_hmac256_new.py:50` (`hmac.new(..., hashlib.sha256)`). Class: code-read.
- Cost: sign-like operations (SHA-256 of 600 bytes, HMAC-SHA256, uuid4) ran at 13.8 microseconds a call on this machine (20,000 loops, 2026-11-17). Signing is not a contributor. Class: measured. Confidence: high.

C2.3. The SDK does not retry by default. `auto_retry=False` gives `NO_RETRY_POLICY`. The bot pins `auto_retry=False` explicitly. If it were on: 3 retries by default with 100 ms base backoff, 500 ms when throttled, 20 s maximum.
- Source: `core/client.py:91` (`auto_retry=False` default), `:118-121` (policy choice), `:301-317` (retry loop with `time.sleep`); `core/retry/retry_condition.py:203` (`DEFAULT_MAX_RETRY_TIMES = 3`); `core/retry/backoff_strategy.py:81-83`; bot `src/tbot/data/webull_quotes.py:2238`. Class: code-read. Confidence: high.
- So a timeout is one single attempt, with no hidden retry multiplying the wait.

C2.4. SDK default timeouts are 5 s connect, 10 s read, port 443. The bot overrides them to 2.0 s connect and 3.0 s read. The read timeout of `requests` is the wait for the next bytes from the socket, not a limit on the whole transfer.
- Source: `core/client.py:69-71`; bot `webull_quotes.py:399-400`, passed in at `:2224-2226`; the timeout tuple at `core/http/response.py:157`. Class: code-read. The "per socket read" meaning of `requests` timeouts is library behaviour I did not re-verify this run (unverified, from training data). Confidence for the file:line facts: high.
- Combined with C1.5: a "Read timed out" at 3.0 s means TCP and TLS were up and the server sent no byte for 3 s. Class: inference. Confidence: medium-high.

C2.5. Host and region. The SDK default for region `us`: trade API `api.webull.com`, quotes API `data-api.webull.com`, events API `events-api.webull.com`. The bot overrides the host with `client.add_endpoint(region, endpoint)`, endpoint from env `WEBULL_DATA_ENDPOINT` (default in code is `api.sandbox.webull.com`), region default `us`. I did not read `.env`. The ERR log shows the live host as `api.webull.com`: 2,649 `HTTPSConnectionPool(host='api.webull.com', port=443)` lines against 684 for `api.sandbox.webull.com`. From 2026-11-03 on, all timeout lines name `api.webull.com`.
- Source: `core/data/endpoints.json:6-8`; bot `webull_quotes.py:306`, `:2151-2152`, `:2169`, `:2239`; ERR host tally by date. Class: code-read plus measured. Confidence: high.
- The bot's own docstring records that `data-api.webull.com` "does not respond" (`webull_quotes.py:63`). My probes agree (C3.3).

C2.6. The bot builds the SDK client once and caches it. It does not build a client per call. (The SDK still opens a new connection per call, see C2.1.)
- Source: `src/tbot/data/webull_quotes.py:2205-2254` (`_build_data_client` returns the cached `self._sdk_data` at `:2213-2214`); `_client`, `_instrument_client`, `_market_client` at `:2173-2203`. Class: code-read. Confidence: high.

C2.7. The `DataClient` constructor makes a network call (token step), per the bot's own comment. A pending token once held a cycle 300 s. I did not read the SDK's token manager.
- Source: `webull_quotes.py:2247-2253` (comment). Class: code-read of a comment. Confidence: low-medium; not verified in SDK source.

C2.8. The SDK also ships a streaming (push) quotes client. It is MQTT-style, with a connect/loop and a "Connection limit exceeded" ack code. I did not test it, and I did not check entitlement or whether it serves option quotes.
- Source: `data/data_streaming_client.py` and `data/quotes/subscribe/` exist; `data/internal/quotes_client.py:189-203` (`connect_and_loop_forever`); `data/common/connect_ack.py:20-29`. Class: code-read (existence only). Confidence: high for existence, none for usability.

## Q3. Network (probes made 2026-11-17 14:52-14:53 ET, neutral User-Agent, no auth, path `/`)

My probe budget was five in total. I read that as including the control. I spent two on `data-api.webull.com` because the SDK default points there, and that host does not answer. That left one probe of `api.webull.com`. The numbers below are n=1 for the live host. Treat them as one sample.

C3.1. DNS. `api.webull.com` is a CNAME to `d26tnk5qng45jc.cloudfront.net` (TTL 148 s), which answers with four A records `3.170.73.57, 3.170.73.6, 3.170.73.65, 3.170.73.36`. So a CDN (Amazon CloudFront) is in front. `data-api.webull.com` is a CNAME to `us-openapi-push-91f88465de3504e4.elb.us-east-1.amazonaws.com` (one A record, 52.20.72.130), an AWS load balancer in us-east-1 whose name contains "push".
- Source: `dig +noall +answer api.webull.com A` and `data-api.webull.com A`, 14:52 ET. Class: measured. Confidence: high.

C3.2. `api.webull.com`, one probe at 14:52:59 ET: `dns=0.004474 tcp=0.025215 tls=0.061297 ttfb=0.107398 total=0.107580 http=404 ip=3.170.73.36`.
- So TCP connect 25 ms, TLS handshake about 36 ms (61-25), server wait about 46 ms (107-61). A new connection plus one request costs about 108 ms to the CDN edge from here.
- Control `www.cloudflare.com`, 2 probes (14:53:09, 14:53:19): probe 1 `dns=0.057923 tcp=0.081039 tls=0.213728 ttfb=0.291957 total=0.394007 http=200`; probe 2 `dns=0.006056 tcp=0.028681 tls=0.061790 ttfb=0.225711 total=0.341522 http=200`. So the local network path is healthy and fast to two CDNs. Class: measured, n=1 and n=2. Confidence: medium for the network claim, low for any rate or distribution.
- Limit: path `/` is answered at or near the edge (HTTP 404). It says nothing about the option-snapshot path, which must reach an origin behind the CDN. The edge-to-origin leg is hidden. I did not capture response headers (cache status, edge location), so I cannot say whether the edge passed the request on.

C3.3. `data-api.webull.com` (the SDK's default quotes host): both probes failed to complete a TCP connect in 15 s. `dns=0.031227 tcp=0.000000 ... total=15.006801 http=000` at 14:52:08 and `dns=0.216705 ... total=15.006187 http=000` at 14:52:34. Class: measured, n=2. Confidence: medium. It matches the bot's own docstring (`webull_quotes.py:63`). It is not the host the bot uses.

C3.4. Arithmetic on the local part of one request: DNS 4 ms + TCP 25 ms + TLS 36 ms + signing 0.014 ms is about 65 ms. HW p50 for two requests is 750 ms today (about 375 ms each) and the p90 is 3.5 s. Two requests carry about 130 ms of local cost, which is about 17% of the 750 ms median. So about 83% of the median, and nearly all of the multi-second tail, is time spent after the connection is up, in the server or CDN path. Class: derived from n=1 probe and HW. Confidence: medium. Inference, not a direct measure: neither HW nor the log splits connect time from first-byte time on the real endpoint.

## Q4. Local causes

C4.1. Memory. At 14:51 swap used 22,193 MB of 23,552 MB; at 14:54, 22,977 MB used, 575 MB free (97.6%), still rising. RAM 17.2 GB (`hw.memsize` 17179869184), 8 CPUs. `kern.memorystatus_vm_pressure_level` = 2 (warn). Compressor holds 3.2 M pages. Cumulative swapins 138.9 M and swapouts 155.4 M pages (since boot, 56 days; not a rate).
- Source: `sysctl vm.swapusage hw.memsize hw.ncpu kern.memorystatus_vm_pressure_level`, `vm_stat`, 14:51 and 14:54 ET. Class: measured. Confidence: high for the state. A current swap rate was not measured.

C4.2. CPU. Load averages 11.92 / 11.96 / 11.47 (1, 5, 15 min) at 14:54 on 8 cores. The window 14:25-14:54 was NOT quiet. Top processes: Antigravity `language_server` 224.6% CPU, Brave Browser 110.6%, `FSEvents` 86.8%, WindowServer 28.1%, VS Code and Claude helpers 10-17%, the bot's python (PID 31724, up 8 h 55 min) 11.5%.
- Source: `uptime`, `ps -Ao pid,pcpu,pmem,etime,comm -r`, 14:54 ET. Class: measured. Confidence: high.

C4.3. Timeouts do not follow the test-load window. CSV, read timeouts per minute: 10:00 hour 1.27, 11:00 hour 1.43, 12:00 hour 1.17, 13:00 hour 0.97, 14:00-14:25 1.12 (28 in 25 min), 14:25-14:53 1.07 (31 in 29 min). Coverage refusals and breaker lines the same. HW p50/p90 before 14:20 is 759/3635 ms (n=761); from 14:30 it is 574/2663 ms (n=95), about 25% lower, and the 14:50 bucket is back at 641/2865.
- Source: `2026-11-17.csv` (327 rows, 09:27-14:53; it ends now, not at 16:06), HW 10-minute buckets. Class: measured. Confidence: medium. The CSV shows no change in timeout rate. HW shows a small improvement after the test load, in a window where the load average stayed near 12 for other reasons, so the contrast is weak. Local load may add some tail. It does not explain the timeouts: they were present on 11-10 to 11-16 on days I cannot align with test runs, and the step on 11-10 is a day-level change.

C4.4. No reader code change explains the step. The last commits to `webull_chain.py` / `webull_quotes.py` are 11-04 19:57, 11-04 10:32, 11-03 19:52 (BUDGET_S 9.0 to 10.0), then 10-28 (cap 48 to 60). Nothing after 11-04 19:57. The step is 11-09/11-10.
- Source: `git log -n 6 -- src/tbot/data/webull_chain.py src/tbot/data/webull_quotes.py`. Class: measured on the repo. Confidence: medium: other code could change what is asked (symbol set, cadence) without touching these two files, and the running process may not equal HEAD. Request volume per minute before 11-10 is not in my evidence.

## What I think the evidence supports (ranked, with the gaps)
1. The slow part is after the connection is established, at the server or CDN origin path, and it is worse in session hours and has grown since 11-09/10. Basis: all failures are 3.0 s read timeouts (C1.5, C1.6); local connection cost is about 65 ms (C3.4); session-hour concentration (C1.7). Missing: a first-byte time on the real authenticated endpoint. Confidence: medium.
2. The delay looks per-request and not per-symbol (C1.8). Confidence: low-medium.
3. Local host pressure (C4.1, C4.2) is a contributing tail effect at most. Confidence: low-medium.
4. Connection setup per request (C2.1) costs little on this network. A fix that adds connection reuse would save about 65 ms a request, not seconds. Class: derived. Confidence: medium.

## Leads worth chasing
1. Measure time-to-first-byte against connect time on the real snapshot path (authenticated, so outside this run's rules). One extra timestamp in the bot (response headers plus `elapsed`) would split origin wait from network. Also record CloudFront response headers (cache status, edge location, request id) on slow calls.
2. Pull the request volume per minute for days before 11-10 (older CSVs in `/Users/tejaraognadra/tbot-wt/webull-quality/`, if they exist) and compare timeouts per request, not per day.
3. Check whether the 11-09/11-10 step matches a vendor-side change (status page, release notes, plan or entitlement change). That is a web question for a later round.
4. Test the SDK's streaming (MQTT) quote client (`data/quotes/subscribe`, `data_streaming_client.py`): a long-lived connection has no per-request TLS and no per-request server wait. Entitlement and option coverage unknown.
5. Test `data-api.webull.com`: reachability from a different network (it may be IP-restricted or push-only). It did not answer here.
6. Stagger or reduce concurrent 20-symbol batches only if evidence shows server queueing by batch count. The HW 2-symbol tail suggests this may not help.
7. Re-run the load split on a day when the machine is genuinely idle (stop Antigravity `language_server`, Brave, and reduce swap) and compare per-minute timeouts. Today's split is confounded by a load average near 12 all afternoon.

## What I looked for and could not find
- Off-session latency: HW has no ticks outside 09-15 ET.
- Latency of successful 20-symbol batches: the log records failures and counters only.
- A first-byte against connect split on the real authenticated path (none logged). Probe of `/` only reaches the CDN edge.
- Request counts per minute before today.
- A history of load average or swap, so no alignment with timeouts on earlier days.
- Any non-timeout failure kind in ERR since 11-03 (none: no connect timeouts, no 429 in CSV, no 5xx counted).
- Why a few HW ticks last 10-15 s when two requests have a 2 s connect plus 3 s read cap each: not explained (thread starvation, token step, or slow-trickle reads are untested guesses).
- The SDK's token manager (extra requests on first use or refresh): not read.
- Whether `.env` sets `WEBULL_DATA_ENDPOINT` to `api.webull.com` (not read, by rule). The log host tally is my substitute.

## Method notes
- Scripts ran at `nice -n 19`: `hw.py`, `errlog.py`, `hosts.py`, `csvhw.py` in the session scratchpad. One pass of the 221 MB ERR file per script, no full load.
- Probes: 5 total on 2026-11-17, 14:52:08-14:53:19 ET, User-Agent `Mozilla/5.0 (compatible; research-check)`. Two to `data-api.webull.com`, one to `api.webull.com`, two to `www.cloudflare.com`. If the caller meant five against Webull plus two control, I did not use the extra two.
- No pytest, no write under `~/.trading-bot`, `.env` not read, no authenticated Webull request.
