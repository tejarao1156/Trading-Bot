# SKEPTIC re-derivation — dimension "book-venue" — 2026-09-27

Role: refute, not corroborate on trust. Everything below was re-derived independently:
live read-only API call, direct `mode=ro` SQLite queries, `grep` over the actual log
file, and reading the actual source at the cited line numbers. No prior finding's
evidence was taken on faith.

## Finding under review

> A naive sum of every fill row ever recorded does not reproduce the $930.79 cash
> figure, but this is a pre-existing, already-documented replay rule (3 legacy
> cross-venue simulator fills from 2026-09-22 are correctly excluded), not a new
> discrepancy. Severity: COSMETIC.

## Re-derivation

**1. Live cash figure — read fresh, not copied from the report.**

```
$ curl -s http://127.0.0.1:8787/api/account
"cash":930.7900551999999, "equity":930.7900551999999, ...
"realised_by_venue":[
  {"venue":"webull","trips":30,...},
  {"venue":"simulator","trips":1,...}]
```

Confirms the $930.79 figure independently, right now (2026-09-27), from the live
read-only API — not from a document.

**2. Ledger fills — read directly, `mode=ro`.**

`~/.trading-bot/tbot.sqlite3`, table `fill`: **65 rows total** (fill_id 1..65). Fetched
every row's `fill_id, qty, price, fees, venue, filled_at`.

fill_id 33/34/35, exact rows:
```
33 sim-20dd24f8197d5f49 contract_id=59 qty=-1 price=0.62 fees=0.0620672  2026-09-22T13:32:41 venue=simulator
34 sim-bea170287ffbe176 contract_id=61 qty=-2 price=0.80 fees=0.1248760  2026-09-22T13:32:41 venue=simulator
35 sim-595f0867a163670e contract_id=70 qty=-3 price=1.01  fees=0.1886118 2026-09-22T13:32:41 venue=simulator
```
All three are sells, all `venue=simulator`, all timestamped the same instant
2026-09-22T13:32:41 ET-equivalent, against contract_ids (59, 61, 70) that fill_id
27/28-29/30-32 show were bought at `venue=webull` on 2026-09-21. This is exactly a
book held at Webull receiving a phantom simulator-side close — a cross-venue fill,
not an ordinary trade.

**3. Recomputed the cash-flow formula from the actual code, not assumed.**

`src/tbot/risk/portfolio.py:820`: `cash=book.cash - price * 100.0 * qty - fill.fees`
(contract multiplier 100, confirmed at `portfolio.py:221/226/436` too). Starting
cash `$1000.0` confirmed via the live `/api/account` `"float":1000.0` field.

Ran this formula over the ledger myself (script below), two ways:

| computation | result |
|---|---|
| naive sum, **all 65 fills** | **$1455.41** |
| sum **excluding fill_id 33/34/35** | **$930.7900552000001** |
| live API `cash` right now | **$930.7900551999999** |

The excluded-fills figure matches the live API to 1 part in ~10¹³ — the residual
is a floating-point summation-order artifact, not a real difference. The all-fills
figure matches the claim's cited $1455.41 exactly, and $1455.41 − $930.79 =
**$524.62**, matching the claim's cited gap exactly.

```python
import sqlite3, os
con = sqlite3.connect("file:%s?mode=ro" % os.path.expanduser("~/.trading-bot/tbot.sqlite3"), uri=True)
con.row_factory = sqlite3.Row
rows = con.execute("SELECT fill_id, qty, price, fees FROM fill ORDER BY fill_id").fetchall()
cash_all = cash_excl = 1000.0
for r in rows:
    d = -(r["price"] * 100.0 * r["qty"]) - r["fees"]
    cash_all += d
    if r["fill_id"] not in (33, 34, 35):
        cash_excl += d
# cash_all  -> 1455.41...
# cash_excl -> 930.7900552000001
```

**4. Is the exclusion "correct" (by design) or a bug that happens to net out?**
Read `src/tbot/storage/trades.py:1017-1058` (`rebuild_portfolio`) and
`src/tbot/risk/portfolio.py:606-674` (`Portfolio.apply_fill`) directly:

- `apply_fill` raises `VenueMismatch` when a fill's venue disagrees with the venue
  already holding the position (`portfolio.py:653-674`), specifically so a sell
  reported by the wrong venue is never absorbed into the book (would either
  weighted-average across two venues or falsely realise/flatten a position Webull
  still holds).
- `rebuild_portfolio` catches exactly that exception and **skips** the fill rather
  than raising, with an explicit, dated comment: "the ledger permanently contains
  2026-09-22's three phantom sells... this replays every fill ever written, so
  letting the raise escape turns one historical contradiction into a process that
  cannot start" (`trades.py:1029-1036`). This is a deliberate, commented design
  choice, not an accidental omission that happens to balance.

**5. Is it actually already documented, and not new?** Grepped `logs/tbot.err.log`
for the exact log line the code emits on this skip: **15 occurrences**, one per
boot, identical three refused fills, from `2026-09-22 13:27:08 ET` through
`2026-09-27 07:28:51 ET` (today) — i.e. it has fired on every single boot for five
straight days, never a different count, never different contracts. This is the
opposite of a new discrepancy.

`release_gate.py`'s `KNOWN_ERROR_ALLOWLIST` (its own copy at
`workflows/scripts/release_gate.py:81-87`) matches this exact log line by regex
(`replay skipped \d+ cross-venue fill\(s\)`) and its reason text says this is
"already reconciled by hand; not a new or ongoing issue" — confirmed, this
allowlist entry exists and functionally matches the live log line (verified the
regex against the real line, not assumed). One caveat for the record: the
allowlist's prose says "one legacy... simulator fill" (singular) while the actual
count is three fill rows in one batch; the regex is `\d+`-general so it still
matches "3" correctly — a wording imprecision in that comment, immaterial to
whether the skip itself is correct or already known.
`docs/audit/BEFORE-AFTER-REPLAY.md:85` independently corroborates "simulator 3" on
2026-09-22 (from a different analysis, the OLD-vs-NEW replay), though it does not
itself walk through the $930.79/$1455.41 cash reconciliation — that reconciliation
lives in the code comment and the allowlist reasoning, not in that doc. Minor
citation looseness, does not change the conclusion.

## Verdict

**CONFIRMED, severity COSMETIC — stands as reported.** Every number in the
original claim reproduces independently (exact match on $1455.41 and $524.62, cash
match to float-precision on $930.79), the exclusion is a deliberate, commented
design decision in `apply_fill`/`rebuild_portfolio` (not an accident), and the same
skip has fired identically on every boot for five days with a matching, pre-existing
allowlist entry. No traced decision moved cash or a position the wrong way — the
live, authoritative cash figure is correct; only a naive audit methodology (summing
every fill row blind to venue) disagrees with it, and that disagreement is already
understood. This does not meet the bar for MONEY or OPERATIONAL.

## Evidence index
- Live read: `GET http://127.0.0.1:8787/api/account` (2026-09-27, this session) → `cash: 930.7900551999999`
- `~/.trading-bot/tbot.sqlite3` (`mode=ro`), table `fill`: 65 rows; fill_id 33/34/35 = simulator sells, 2026-09-22T13:32:41
- `src/tbot/risk/portfolio.py:606-674` (`apply_fill`, `VenueMismatch`), `:820` (cash formula), `:221/226/436` (×100 multiplier)
- `src/tbot/storage/trades.py:1017-1058` (`rebuild_portfolio` skip + comment "2026-09-22's three phantom sells")
- `logs/tbot.err.log`: 15 matches for `replay skipped 3 cross-venue fill(s)`, 2026-09-22 13:27:08 ET → 2026-09-27 07:28:51 ET, all identical
- `workflows/scripts/release_gate.py:73-88` (`KNOWN_ERROR_ALLOWLIST`)
- `docs/audit/BEFORE-AFTER-REPLAY.md:85` ("simulator 3" on 2026-09-22)
