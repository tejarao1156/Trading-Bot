# DRIVE-TRIGGER (13 Oct 2026): an earlier trigger, and no thirty-minute wait

**Status: paper account only, enforced. A decision, not a finding. No edge is claimed.**

## 1. What was asked

The operator, on the trigger, 13 Oct 2026 (Eastern, about 20:50): "That 0.3% is too much, right?
That will make you a lot of money. You have to understand where will that move. Before it moves,
you have to buy." and "I don't want it to move after it moved."

Then, on the wait between one fire and the next, he asked that the thirty-minute gap be removed
(the transcript is speech to text, and the word for gap came out as another word; the key is
`drive_refire_min_gap_min`).

## 2. What changed

| key | paper | prod | bounds | way back (ONE row to SET) |
|---|---|---|---|---|
| `opening_drive_move_threshold` | **0.0015** (0.15%), was 0.0030 | 0.0030, a **floor** | 0.0005 to 0.05 | `opening_drive_move_threshold` 0.0030 |
| `drive_refire_min_gap_min` | **1.0**, was 30.0 | 30.0, a **floor** | 1.0 to 375.0 | `drive_refire_min_gap_min` 30.0 |
| `signal_desk_refire_min_gap_min` (NEW) | 30.0 | 30.0, a floor | 1.0 to 375.0 | (it is the old value already) |

The gap is **1.0, never 0**. `OpeningDriveLog.blocked` tests `min_gap_min > 0` before it measures
anything, so a zero deletes the time half of the guard and re-opens the 15 Sep 2026 defect:
consecutive one-minute cycles firing on one reading, the first trade in double size. One minute is
one fresh one-minute bar. Zero is outside the bounds at both doors (a settings row, a `TBOT_*`
line); the environment had no range for these keys before this change.

The move half of the guard is untouched: a re-entry needs the move from the open to have changed by
`drive_refire_min_move_change` (0.30%; 0.15% when the chart gate is on and agrees,
`drive_refire_min_move_change_when_chart_agrees`), one-sided on paper (`drive_refire_directional`).

### What removing the gap lets happen

A second, third and later lot can be bought on each new 0.15% extension of the move, in the same
direction as the first, in a steady rally: a pyramid into strength. It is the same
buys-after-it-moved shape as two lots in one rally, and the operator's own sentence about moving
after it moved applies to it. The clock no longer bounds it. What does, unchanged: five position
slots (R15), the 40% per-position share (R2, paper), the total exposure cap, R7's daily friction
budget (about five round trips a day on a $304 float) and R16's 15 trades a day.

## 3. The measured fact

On 13 Oct the 0.30% trigger was crossed by the first five-minute bar and the first order came at
12:59, because the contract funnel found no contract (`docs/audit/research/live-no-contract-2026-10-13.md`).
An earlier trigger moves a fire by minutes at most, and may add noise entries. The boot line says
so, in these words.

**A nuance, recorded because the sentence is read loosely.** On the recorded Webull one-minute
tape for 13 Oct (open 372.17), the first five-minute bar's *range* crossed 0.30% (its high was
+0.40%, reached in the 09:31 minute) but its *close* was +0.05%. The drive reads prints, not
ranges: the first one-minute close at +0.30% was the 09:37 minute and the 0.30% drive's first
reading was 09:38. So "crossed by the first five-minute bar" is true of the bar's range and not of
its close or of the drive's reading. At 0.15% the drive would first have read +0.17% at 09:31
(seven minutes earlier; the chart vetoed it), and with the chart gate on the first fire was a
DOWN fire at 09:33 on the 0.15% trigger and an UP fire at 09:40 on the 0.30% one.

## 4. Evidence: a description, below the floor, in-sample

**A description, not a finding.** Every sample here is under the 30-window floor (11 and 14
sessions, one market regime, in-sample), and nothing is measured out of sample. The replay runs the
REAL `read_drive` and the REAL `OpeningDriveLog`, one cycle a minute from 09:31:10 to 15:30, with
the five-minute chart built from the recorded minutes by the bar book's own aggregator and its own
five-session history limit (`tests/drive_trigger_replay.py`). The contract search, the risk rules,
the cost gate and the account's cash are **not modelled**: these are fires the DRIVE would have
proposed, not fills. On 13 Oct the contract funnel is what held the first order to 12:59.

Two tiers, **never pooled**:

* **Recorded**: the bar book's own recording (`bars/webull-<date>.jsonl`, final one-minute
  versions only), 11 sessions, 29 Sep to 13 Oct, the 09:30 bar's own open. The chart gate can read
  the chart (200 closed five-minute bars) from 2 Oct; 29 and 30 Sep and the morning of 1 Oct are
  *unreadable*, which the gate treats as a refusal.
* **Derived**: the underlying derived from option put-call parity (NOT recorded bars), cached by
  the CHART-GATE study, 14 sessions, 15 Sep to 9 Oct, opens from the ledger.

"Noise" is one stated definition: the one-minute close 30 minutes after the fire, against the
print it fired on, went the other way from the fire's direction. It says nothing about money.

### 4.1 The first fire minute at 0.30%, 0.20%, 0.15% and 0.10%

What it says, in sentences. On the recorded tier the 0.30% trigger already fires on the very first
cycle (09:31) on 7 of 11 sessions, at 09:33 on 2 and at 09:38 on 2. Lowering it to 0.15% moves the
first fire earlier on **3 of 11 sessions, by 6, 2 and 7 minutes** (median 6, p90 7), and on none of
the other 8. Its first fire is a noise fire on 4 of 11 sessions against 5 of 11 at 0.30%; on one
session (8 Oct) the earlier trigger fired DOWN at 09:32 where the 0.30% one fired UP at 09:38, and
the 30 minutes after went the way of the earlier one. On the derived tier, 5 of 14 sessions move,
by 1, 14, 1, 1 and 2 minutes (median 1, p90 9), and 7 of 14 first fires are noise at both
triggers. The trigger moves a fire by minutes, on a minority of sessions; it adds no session on
which the 0.30% trigger would not have fired at all (0 of 11, 0 of 14).

The chart gate is the second filter, and it takes more than the trigger does: with the gate on,
the 0.30% first fire is 12:57 on 1 Oct and 11:36 on 9 Oct (recorded), and never on the two
unreadable sessions.

#### Recorded tier (11 sessions)

#### First fire minute, gate OFF (the trigger by itself)

| session | 0.30% | 0.20% | 0.15% | 0.10% |
|---|---|---|---|---|
| 09-29 | 09:31 d0.56% | 09:31 d0.56% | 09:31 d0.56% | 09:31 d0.56% |
| 09-30 | 09:31 d0.49% | 09:31 d0.49% | 09:31 d0.49% | 09:31 d0.49% |
| 10-01 | 09:33 u0.52% N | 09:33 u0.52% N | 09:33 u0.52% N | 09:31 u0.11% N |
| 10-02 | 09:31 u0.60% | 09:31 u0.60% | 09:31 u0.60% | 09:31 u0.60% |
| 10-05 | 09:31 d0.54% N | 09:31 d0.54% N | 09:31 d0.54% N | 09:31 d0.54% N |
| 10-06 | 09:31 d0.61% N | 09:31 d0.61% N | 09:31 d0.61% N | 09:31 d0.61% N |
| 10-07 | 09:31 u0.45% N | 09:31 u0.45% N | 09:31 u0.45% N | 09:31 u0.45% N |
| 10-08 | 09:38 u0.32% N | 09:32 d0.21% | 09:32 d0.21% | 09:32 d0.21% |
| 10-09 | 09:33 u0.81% | 09:31 u0.24% | 09:31 u0.24% | 09:31 u0.24% |
| 10-12 | 09:31 d0.42% | 09:31 d0.42% | 09:31 d0.42% | 09:31 d0.42% |
| 10-13 | 09:38 u0.34% | 09:32 u0.21% | 09:31 u0.17% | 09:31 u0.17% |

(N = noise: the 30 minutes after the fire moved against its direction)

| trigger | sessions that fire | earlier than 0.30% | minutes earlier (median / p90 / max) | fired where 0.30% did not | noise fires (of those with 30 min recorded) | opposite direction to the 0.30% fire |
|---|---|---|---|---|---|---|
| 0.30% | 11 | 0 | - | 0 | 5 of 11 | 0 |
| 0.20% | 11 | 3 | 6 / 6 / 6 | 0 | 4 of 11 | 1 |
| 0.15% | 11 | 3 | 6 / 7 / 7 | 0 | 4 of 11 | 1 |
| 0.10% | 11 | 4 | 4 / 7 / 7 | 0 | 4 of 11 | 1 |

#### First fire minute, gate ON, chart from closed bars (the shipped second filter)

| session | 0.30% | 0.20% | 0.15% | 0.10% |
|---|---|---|---|---|
| 09-29 | none | none | none | none |
| 09-30 | none | none | none | none |
| 10-01 | 12:57 d0.36% N | 12:42 d0.21% N | 12:42 d0.21% N | 12:40 d0.14% N |
| 10-02 | 09:35 u2.07% | 09:35 u2.07% | 09:35 u2.07% | 09:35 u2.07% |
| 10-05 | 09:31 d0.54% N | 09:31 d0.54% N | 09:31 d0.54% N | 09:31 d0.54% N |
| 10-06 | 09:31 d0.61% N | 09:31 d0.61% N | 09:31 d0.61% N | 09:31 d0.61% N |
| 10-07 | 09:35 u0.39% N | 09:35 u0.39% N | 09:35 u0.39% N | 09:35 u0.39% N |
| 10-08 | 09:40 u0.35% N | 09:35 d0.21% | 09:35 d0.21% | 09:35 d0.21% |
| 10-09 | 11:36 d0.34% N | 11:35 d0.22% N | 11:31 d0.16% N | 11:31 d0.16% N |
| 10-12 | 09:31 d0.42% | 09:31 d0.42% | 09:31 d0.42% | 09:31 d0.42% |
| 10-13 | 09:40 u0.36% | 09:40 u0.36% | 09:33 d0.17% N | 09:33 d0.17% N |

(N = noise: the 30 minutes after the fire moved against its direction)

| trigger | sessions that fire | earlier than 0.30% | minutes earlier (median / p90 / max) | fired where 0.30% did not | noise fires (of those with 30 min recorded) | opposite direction to the 0.30% fire |
|---|---|---|---|---|---|---|
| 0.30% | 9 | 0 | - | 0 | 6 of 9 | 0 |
| 0.20% | 9 | 3 | 5 / 13 / 15 | 0 | 5 of 9 | 1 |
| 0.15% | 9 | 4 | 6 / 13 / 15 | 0 | 6 of 9 | 2 |
| 0.10% | 9 | 4 | 6 / 14 / 17 | 0 | 6 of 9 | 2 |

#### Fires the lower trigger adds EARLIER than the 0.30% one (gate OFF), and the chart

| trigger | session | fire (ET) | 0.30% fire (ET) | minutes earlier | direction | next 30 min against it | chart at the fire |
|---|---|---|---|---|---|---|---|
| 0.20% | 10-08 | 09:32 down -0.21% | 09:38 | 6 | down | no | veto |
| 0.20% | 10-09 | 09:31 up 0.24% | 09:33 | 2 | up | no | veto |
| 0.20% | 10-13 | 09:32 up 0.21% | 09:38 | 6 | up | no | veto |
| 0.15% | 10-08 | 09:32 down -0.21% | 09:38 | 6 | down | no | veto |
| 0.15% | 10-09 | 09:31 up 0.24% | 09:33 | 2 | up | no | veto |
| 0.15% | 10-13 | 09:31 up 0.17% | 09:38 | 7 | up | no | veto |
| 0.10% | 10-01 | 09:31 up 0.11% | 09:33 | 2 | up | yes | unreadable |
| 0.10% | 10-08 | 09:32 down -0.21% | 09:38 | 6 | down | no | veto |
| 0.10% | 10-09 | 09:31 up 0.24% | 09:33 | 2 | up | no | veto |
| 0.10% | 10-13 | 09:31 up 0.17% | 09:38 | 7 | up | no | veto |

#### Derived tier (14 sessions; NOT recorded bars)

#### First fire minute, gate OFF (the trigger by itself)

| session | 0.30% | 0.20% | 0.15% | 0.10% |
|---|---|---|---|---|
| 09-15 | 09:31 u0.52% N | 09:31 u0.52% N | 09:31 u0.52% N | 09:31 u0.52% N |
| 09-17 | 09:31 u0.72% N | 09:31 u0.72% N | 09:31 u0.72% N | 09:31 u0.72% N |
| 09-18 | 09:32 d0.57% | 09:32 d0.57% | 09:31 d0.16% | 09:31 d0.16% |
| 09-21 | 09:31 u0.87% | 09:31 u0.87% | 09:31 u0.87% | 09:31 u0.87% |
| 09-22 | 09:31 d0.42% | 09:31 d0.42% | 09:31 d0.42% | 09:31 d0.42% |
| 09-24 | 09:46 u0.37% N | 09:34 u0.24% | 09:32 u0.19% | 09:32 u0.19% |
| 09-25 | 09:32 d0.98% | 09:31 u0.21% N | 09:31 u0.21% N | 09:31 u0.21% N |
| 09-28 | 09:32 d0.52% | 09:32 d0.52% | 09:31 d0.16% | 09:31 d0.16% |
| 09-29 | 09:31 d0.49% | 09:31 d0.49% | 09:31 d0.49% | 09:31 d0.49% |
| 10-01 | 09:33 u0.32% N | 09:33 u0.32% N | 09:33 u0.32% N | 09:33 u0.32% N |
| 10-05 | 09:31 d0.53% N | 09:31 d0.53% N | 09:31 d0.53% N | 09:31 d0.53% N |
| 10-06 | 09:31 d0.61% N | 09:31 d0.61% N | 09:31 d0.61% N | 09:31 d0.61% N |
| 10-07 | 09:31 u0.48% N | 09:31 u0.48% N | 09:31 u0.48% N | 09:31 u0.48% N |
| 10-09 | 09:33 u0.79% | 09:31 u0.23% | 09:31 u0.23% | 09:31 u0.23% |

(N = noise: the 30 minutes after the fire moved against its direction)

| trigger | sessions that fire | earlier than 0.30% | minutes earlier (median / p90 / max) | fired where 0.30% did not | noise fires (of those with 30 min recorded) | opposite direction to the 0.30% fire |
|---|---|---|---|---|---|---|
| 0.30% | 14 | 0 | - | 0 | 7 of 14 | 0 |
| 0.20% | 14 | 3 | 2 / 10 / 12 | 0 | 7 of 14 | 1 |
| 0.15% | 14 | 5 | 1 / 9 / 14 | 0 | 7 of 14 | 1 |
| 0.10% | 14 | 5 | 1 / 9 / 14 | 0 | 7 of 14 | 1 |

#### First fire minute, gate ON, chart from closed bars (the shipped second filter)

| session | 0.30% | 0.20% | 0.15% | 0.10% |
|---|---|---|---|---|
| 09-15 | none | none | none | none |
| 09-17 | 09:31 u0.72% N | 09:31 u0.72% N | 09:31 u0.72% N | 09:31 u0.72% N |
| 09-18 | 09:32 d0.57% | 09:32 d0.57% | 09:31 d0.16% | 09:31 d0.16% |
| 09-21 | 09:31 u0.87% | 09:31 u0.87% | 09:31 u0.87% | 09:31 u0.87% |
| 09-22 | 09:35 d1.08% N | 09:35 d1.08% N | 09:35 d1.08% N | 09:35 d1.08% N |
| 09-24 | 09:46 u0.37% N | 09:39 u0.22% | 09:39 u0.22% | 09:39 u0.22% |
| 09-25 | 09:32 d0.98% | 09:32 d0.98% | 09:32 d0.98% | 09:32 d0.98% |
| 09-28 | 09:35 d0.65% | 09:35 d0.65% | 09:35 d0.65% | 09:35 d0.65% |
| 09-29 | 09:31 d0.49% | 09:31 d0.49% | 09:31 d0.49% | 09:31 d0.49% |
| 10-01 | 09:33 u0.32% N | 09:33 u0.32% N | 09:33 u0.32% N | 09:33 u0.32% N |
| 10-05 | 09:31 d0.53% N | 09:31 d0.53% N | 09:31 d0.53% N | 09:31 d0.53% N |
| 10-06 | 09:31 d0.61% N | 09:31 d0.61% N | 09:31 d0.61% N | 09:31 d0.61% N |
| 10-07 | 09:47 d0.38% | 09:46 d0.22% | 09:46 d0.22% | 09:46 d0.22% |
| 10-09 | 10:30 u1.53% N | 10:30 u1.53% N | 10:30 u1.53% N | 10:30 u1.53% N |

(N = noise: the 30 minutes after the fire moved against its direction)

| trigger | sessions that fire | earlier than 0.30% | minutes earlier (median / p90 / max) | fired where 0.30% did not | noise fires (of those with 30 min recorded) | opposite direction to the 0.30% fire |
|---|---|---|---|---|---|---|
| 0.30% | 13 | 0 | - | 0 | 7 of 13 | 0 |
| 0.20% | 13 | 2 | 4 / 6 / 7 | 0 | 6 of 13 | 0 |
| 0.15% | 13 | 3 | 1 / 6 / 7 | 0 | 6 of 13 | 0 |
| 0.10% | 13 | 3 | 1 / 6 / 7 | 0 | 6 of 13 | 0 |

#### Fires the lower trigger adds EARLIER than the 0.30% one (gate OFF), and the chart

| trigger | session | fire (ET) | 0.30% fire (ET) | minutes earlier | direction | next 30 min against it | chart at the fire |
|---|---|---|---|---|---|---|---|
| 0.20% | 09-24 | 09:34 up 0.24% | 09:46 | 12 | up | no | veto |
| 0.20% | 09-25 | 09:31 up 0.21% | 09:32 | 1 | up | yes | veto |
| 0.20% | 10-09 | 09:31 up 0.23% | 09:33 | 2 | up | no | veto |
| 0.15% | 09-18 | 09:31 down -0.16% | 09:32 | 1 | down | no | pass |
| 0.15% | 09-24 | 09:32 up 0.19% | 09:46 | 14 | up | no | veto |
| 0.15% | 09-25 | 09:31 up 0.21% | 09:32 | 1 | up | yes | veto |
| 0.15% | 09-28 | 09:31 down -0.16% | 09:32 | 1 | down | no | veto |
| 0.15% | 10-09 | 09:31 up 0.23% | 09:33 | 2 | up | no | veto |
| 0.10% | 09-18 | 09:31 down -0.16% | 09:32 | 1 | down | no | pass |
| 0.10% | 09-24 | 09:32 up 0.19% | 09:46 | 14 | up | no | veto |
| 0.10% | 09-25 | 09:31 up 0.21% | 09:32 | 1 | up | yes | veto |
| 0.10% | 09-28 | 09:31 down -0.16% | 09:32 | 1 | down | no | veto |
| 0.10% | 10-09 | 09:31 up 0.23% | 09:33 | 2 | up | no | veto |

### 4.2 The re-fire count per session, at gaps of 30, 10 and 1 minute and move changes of 0.30% and 0.15%

Columns are `T` trigger %, `G` re-entry gap in minutes, `C` the move change a re-entry needs (the
chart-agrees change is set to the same number, so the effective change is `C`). 15 fires a day.
**The shipped paper rule is `T0.15 G1 C0.15` with the gate on; yesterday's was `T0.30 G10 C0.15`.**

What it says, in sentences. With the chart gate on and one-sided (the shipped rule), the recorded
tier proposes **38 fires in 11 sessions (3.5 a session) under yesterday's numbers and 51 (4.6) under
today's**, and the derived tier 52 (3.7) and 90 (6.4). Of the recorded tier's +13, **+3 is the
trigger** (`T0.30 G10 C0.15` 38 to `T0.15 G10 C0.15` 41) and **+10 is the gap** (41 to 51). On the
derived tier +9 is the trigger and +29 is the gap. The trigger moves WHEN; the gap moves HOW MANY.
With the chart gate OFF the drive alone reaches the 15 a day cap on every session of both tiers at
the shipped numbers (165 of 165 and 210 of 210): the chart gate and the cap, not the clock, are the
limit. A fire the gate would veto is still counted in the gate-OFF table (the chart column).

#### Recorded tier (11 sessions)

#### Fires per session, the drive alone (gate OFF, symmetric)

| session | T0.30 G30 C0.30 | T0.30 G30 C0.15 | T0.30 G10 C0.30 | T0.30 G10 C0.15 | T0.30 G1 C0.30 | T0.30 G1 C0.15 | T0.15 G30 C0.30 | T0.15 G30 C0.15 | T0.15 G10 C0.30 | T0.15 G10 C0.15 | T0.15 G1 C0.30 | T0.15 G1 C0.15 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 09-29 | 7 | 11 | 9 | 15 | 10 | 15 | 7 | 11 | 9 | 15 | 10 | 15 |
| 09-30 | 7 | 7 | 10 | 15 | 15 | 15 | 9 | 12 | 12 | 15 | 15 | 15 |
| 10-01 | 7 | 7 | 9 | 13 | 9 | 15 | 7 | 10 | 12 | 15 | 14 | 15 |
| 10-02 | 9 | 11 | 15 | 15 | 15 | 15 | 9 | 11 | 15 | 15 | 15 | 15 |
| 10-05 | 6 | 12 | 15 | 15 | 15 | 15 | 6 | 12 | 15 | 15 | 15 | 15 |
| 10-06 | 3 | 6 | 3 | 15 | 3 | 13 | 3 | 10 | 5 | 15 | 6 | 15 |
| 10-07 | 4 | 9 | 4 | 10 | 6 | 15 | 5 | 6 | 8 | 15 | 13 | 15 |
| 10-08 | 6 | 8 | 6 | 15 | 8 | 15 | 9 | 10 | 9 | 15 | 13 | 15 |
| 10-09 | 8 | 11 | 15 | 15 | 15 | 15 | 8 | 11 | 15 | 15 | 15 | 15 |
| 10-12 | 5 | 9 | 5 | 15 | 9 | 15 | 5 | 9 | 5 | 15 | 9 | 15 |
| 10-13 | 8 | 10 | 7 | 15 | 8 | 15 | 6 | 11 | 6 | 15 | 10 | 15 |
| **total** | **70** | **101** | **98** | **158** | **113** | **163** | **74** | **113** | **111** | **165** | **135** | **165** |
| per session | 6.4 | 9.2 | 8.9 | 14.4 | 10.3 | 14.8 | 6.7 | 10.3 | 10.1 | 15.0 | 12.3 | 15.0 |
| chart pass / veto / unreadable | 14/37/19 | 21/57/23 | 20/52/26 | 29/88/41 | 29/52/32 | 56/62/45 | 15/38/21 | 18/66/29 | 25/55/31 | 31/92/42 | 38/62/35 | 56/64/45 |

(T = trigger %, G = re-entry gap minutes, C = move change %)

#### Fires per session, the shipped paper rule (gate ON, one-sided)

| session | T0.30 G30 C0.30 | T0.30 G30 C0.15 | T0.30 G10 C0.30 | T0.30 G10 C0.15 | T0.30 G1 C0.30 | T0.30 G1 C0.15 | T0.15 G30 C0.30 | T0.15 G30 C0.15 | T0.15 G10 C0.30 | T0.15 G10 C0.15 | T0.15 G1 C0.30 | T0.15 G1 C0.15 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 09-29 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 09-30 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 10-01 | 2 | 2 | 2 | 2 | 2 | 3 | 2 | 2 | 2 | 3 | 2 | 3 |
| 10-02 | 3 | 3 | 4 | 5 | 4 | 7 | 3 | 3 | 4 | 5 | 4 | 7 |
| 10-05 | 4 | 5 | 6 | 8 | 8 | 11 | 4 | 5 | 6 | 8 | 8 | 11 |
| 10-06 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| 10-07 | 2 | 3 | 3 | 4 | 3 | 5 | 2 | 3 | 3 | 4 | 3 | 5 |
| 10-08 | 4 | 5 | 4 | 6 | 5 | 8 | 3 | 4 | 5 | 7 | 6 | 9 |
| 10-09 | 2 | 3 | 2 | 3 | 2 | 3 | 2 | 3 | 2 | 3 | 2 | 4 |
| 10-12 | 3 | 4 | 3 | 5 | 3 | 5 | 3 | 4 | 3 | 5 | 3 | 5 |
| 10-13 | 3 | 3 | 3 | 4 | 3 | 5 | 3 | 3 | 3 | 5 | 4 | 6 |
| **total** | **24** | **29** | **28** | **38** | **31** | **48** | **23** | **28** | **29** | **41** | **33** | **51** |
| per session | 2.2 | 2.6 | 2.5 | 3.5 | 2.8 | 4.4 | 2.1 | 2.5 | 2.6 | 3.7 | 3.0 | 4.6 |

(T = trigger %, G = re-entry gap minutes, C = move change %)

#### Derived tier (14 sessions; NOT recorded bars)

#### Fires per session, the drive alone (gate OFF, symmetric)

| session | T0.30 G30 C0.30 | T0.30 G30 C0.15 | T0.30 G10 C0.30 | T0.30 G10 C0.15 | T0.30 G1 C0.30 | T0.30 G1 C0.15 | T0.15 G30 C0.30 | T0.15 G30 C0.15 | T0.15 G10 C0.30 | T0.15 G10 C0.15 | T0.15 G1 C0.30 | T0.15 G1 C0.15 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 09-15 | 7 | 10 | 10 | 15 | 15 | 15 | 8 | 12 | 13 | 15 | 15 | 15 |
| 09-17 | 5 | 7 | 10 | 15 | 15 | 15 | 9 | 11 | 15 | 15 | 15 | 15 |
| 09-18 | 7 | 10 | 14 | 15 | 15 | 15 | 6 | 11 | 15 | 15 | 15 | 15 |
| 09-21 | 10 | 12 | 12 | 15 | 15 | 15 | 10 | 12 | 12 | 15 | 15 | 15 |
| 09-22 | 5 | 6 | 5 | 13 | 13 | 15 | 6 | 8 | 9 | 15 | 15 | 15 |
| 09-24 | 7 | 8 | 11 | 15 | 11 | 15 | 9 | 11 | 14 | 15 | 15 | 15 |
| 09-25 | 10 | 11 | 15 | 15 | 15 | 15 | 10 | 11 | 15 | 15 | 15 | 15 |
| 09-28 | 7 | 11 | 11 | 15 | 15 | 15 | 7 | 10 | 11 | 15 | 15 | 15 |
| 09-29 | 7 | 10 | 9 | 15 | 10 | 15 | 7 | 10 | 9 | 15 | 10 | 15 |
| 10-01 | 5 | 7 | 8 | 11 | 8 | 15 | 9 | 9 | 15 | 15 | 15 | 15 |
| 10-05 | 6 | 12 | 14 | 15 | 15 | 15 | 6 | 12 | 14 | 15 | 15 | 15 |
| 10-06 | 3 | 6 | 3 | 8 | 3 | 10 | 3 | 9 | 5 | 15 | 6 | 15 |
| 10-07 | 4 | 9 | 4 | 15 | 6 | 15 | 5 | 7 | 10 | 15 | 15 | 15 |
| 10-09 | 8 | 10 | 15 | 15 | 15 | 15 | 8 | 11 | 15 | 15 | 15 | 15 |
| **total** | **91** | **129** | **141** | **197** | **171** | **205** | **103** | **144** | **172** | **210** | **196** | **210** |
| per session | 6.5 | 9.2 | 10.1 | 14.1 | 12.2 | 14.6 | 7.4 | 10.3 | 12.3 | 15.0 | 14.0 | 15.0 |
| chart pass / veto / unreadable | 28/56/7 | 38/81/10 | 40/91/10 | 51/131/15 | 69/87/15 | 99/91/15 | 33/62/8 | 42/90/12 | 51/108/13 | 52/143/15 | 75/106/15 | 86/109/15 |

(T = trigger %, G = re-entry gap minutes, C = move change %)

#### Fires per session, the shipped paper rule (gate ON, one-sided)

| session | T0.30 G30 C0.30 | T0.30 G30 C0.15 | T0.30 G10 C0.30 | T0.30 G10 C0.15 | T0.30 G1 C0.30 | T0.30 G1 C0.15 | T0.15 G30 C0.30 | T0.15 G30 C0.15 | T0.15 G10 C0.30 | T0.15 G10 C0.15 | T0.15 G1 C0.30 | T0.15 G1 C0.15 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 09-15 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 09-17 | 4 | 5 | 6 | 7 | 10 | 14 | 6 | 7 | 8 | 10 | 13 | 15 |
| 09-18 | 3 | 3 | 4 | 4 | 5 | 9 | 3 | 3 | 4 | 5 | 6 | 10 |
| 09-21 | 3 | 3 | 3 | 3 | 3 | 4 | 3 | 3 | 3 | 3 | 3 | 4 |
| 09-22 | 1 | 1 | 1 | 2 | 2 | 2 | 2 | 2 | 2 | 3 | 3 | 3 |
| 09-24 | 3 | 3 | 5 | 6 | 6 | 8 | 4 | 5 | 6 | 8 | 7 | 10 |
| 09-25 | 2 | 2 | 2 | 2 | 4 | 4 | 2 | 2 | 2 | 2 | 4 | 4 |
| 09-28 | 3 | 3 | 3 | 3 | 5 | 8 | 3 | 3 | 3 | 3 | 5 | 8 |
| 09-29 | 3 | 3 | 3 | 4 | 4 | 6 | 3 | 3 | 3 | 4 | 4 | 6 |
| 10-01 | 5 | 5 | 6 | 8 | 6 | 8 | 8 | 8 | 9 | 10 | 9 | 11 |
| 10-05 | 2 | 3 | 4 | 5 | 6 | 9 | 2 | 3 | 4 | 5 | 6 | 9 |
| 10-06 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| 10-07 | 2 | 2 | 2 | 3 | 2 | 3 | 2 | 2 | 3 | 3 | 3 | 4 |
| 10-09 | 3 | 4 | 3 | 4 | 3 | 4 | 3 | 4 | 3 | 4 | 3 | 5 |
| **total** | **35** | **38** | **43** | **52** | **57** | **80** | **42** | **46** | **51** | **61** | **67** | **90** |
| per session | 2.5 | 2.7 | 3.1 | 3.7 | 4.1 | 5.7 | 3.0 | 3.3 | 3.6 | 4.4 | 4.8 | 6.4 |

(T = trigger %, G = re-entry gap minutes, C = move change %)

### 4.3 What the chart gate does to the newly earlier fires

At the instant of the fire (gate OFF, 0.15% against 0.30%): on the **recorded** tier the three
fires the lower trigger adds earlier (8 Oct, 9 Oct, 13 Oct) were **all three vetoed** by the
chart, and none was noise by the definition above; on the **derived** tier, of five, **four were
vetoed and one passed** (18 Sep), one was noise (25 Sep). With the gate on, the first fire under
0.15% is earlier than under 0.30% on 4 of 9 recorded sessions (15, 5, 5 and 7 minutes) and 3 of 13
derived ones, and on 13 Oct it is a DOWN fire at 09:33 where the 0.30% one is an UP fire at 09:40.
Across every fire, gate OFF, the recorded tier's chart column at `T0.15 G1 C0.15` reads
56 pass / 64 veto / 45 unreadable of 165 (the 45 are the sessions with too little history),
and the derived tier's 86 / 109 / 15 of 210.



## 5. Every place the number is read

| reader | what it does with the key | follows the key? | action |
|---|---|---|---|
| `compute/opening_drive.read_drive` | **decides**: the move that clears the drive; the re-fire change | yes (`_trigger`, `_refire_change`: the configured value, else `DEFAULTS`) | four literal fallbacks (0.0030, 0.003) replaced |
| `app._log_open_basis` (`bars` stage) | record only: the `trigger` and `share` of the open-basis line | yes | its fallback literal replaced by `DEFAULTS` |
| `app` signal-desk call | **decides**: the desk's same-reading re-entry gap | **no, deliberately**: its own key, 30 | the desk has no move half; see section 6 |
| `web/api.py` feature text `{drive_move}` | shows the number | yes (reads the config) | none |
| `research/entry_arms.py` (DRIVE-WAIT and timing arms) | replays the trigger, the gap and the re-fire change | yes (shipped defaults) | four literals replaced; **both registry hashes move: a new registry, never pooled with earlier output** |
| `scripts/replay_open_clocks.py` | replays the rule as shipped | yes | docstring only |
| `scripts/backfill_opening_drive.py` | modelled daily-bar replay at `--threshold` | yes (`DEFAULTS`) | its printed "+/-0.30%" now prints the threshold it ran |
| `scripts/llm_shadow.py` | passes the gap to a shadow | yes | none |
| `compute/premarket.GAP_MIN` | watch-only pre-market call's gap threshold | **no, deliberately**: pre-registered, part of every recorded call's provenance | declared independent in its docstring |
| `risk/exits.ExitRules.trend_min_move` (0.2%) | hold extension on a trending position | no (never read the trigger) | docstring said "smaller than the threshold (0.3%)"; corrected, nothing compares them |
| `learning/backfill.py` | docstring names the fallback | -- | docstring |
| `tests/chart_gate_fires.py` | the CHART-GATE counting tool, rule set "base" is 0.30% | it relied on `load_config({})` | the trigger is now pinned in its config |

The re-fire rule does **not** move with the trigger: `drive_refire_min_move_change` has been its
own declared key (0.003) since CHART-GATE, and the reader's fallback to the trigger is gone, so a
configuration that does not name it reads the declared default
(`test_the_refire_rule_moved_with_the_trigger_without_being_declared`).

## 6. Decisions the lead should confirm

1. **The signal desk keeps thirty minutes.** It read `drive_refire_min_gap_min`, so the request to
   remove the drive's gap would have removed the desk's, and the desk has no move-change half: a
   tag whose reading stays up would be bought again on every cycle (`_refire_held` is its only
   guard). It reads its own key now, at the 30 it ran. One line in `app.py` to undo.
2. **A row at the old value is kept by a bare `--apply` and is never called "nothing to clear".**
   The other documented rollbacks are NEW keys, so a row at the rollback value is always the
   operator. These two keys are OLD: every settings table seeded before this change holds
   `opening_drive_move_threshold` 0.003 and `drive_refire_min_gap_min` 30.0, and a value cannot
   say whether a row was seeded or chosen. `PREVIOUS_CAPS` is the same situation and was resolved
   the other way (not kept; named for clearing; the way back is to set it again after clearing).
   The lead asked for "kept", so: `standing_rollback_rows` keeps both through a bare `--apply`;
   `config_sync describe` and the boot line say "either the rollback or a seeded copy, a value
   cannot say which" and give the by-name command; the read-only check exits 1 while one stands.
   If the lead prefers the `PREVIOUS_CAPS` rule: delete the two lines in `standing_rollback_rows`.
3. **The chart-agrees gap stays 10.** The reader takes the smaller of it and the base gap, so at
   one minute it is moot; making it 1.0 would leave one key's rollback (`drive_refire_min_gap_min`
   30) not restoring the CHART-GATE behaviour, and 1.0 is under that key's own range (5 to 60).
4. `CHART_GATE_PINNED` read `DEFAULTS["drive_refire_min_gap_min"]` as prod's chart-agrees gap: a
   copy made at import, correct while the default was 30. With the default at 1.0 it would have
   pinned prod to a value its range refuses. It is a literal now
   (`test_the_prod_chart_agrees_gap_followed_the_shipped_base_gap`).

## 7. Doors, rollback, deployment order

Prod (or any real-money venue's credentials) runs the trigger and the gaps at no less than the
floors at every door: the loader default, a venue's credentials, a `TBOT_*` line, a settings row,
and `build`. `enforce_profile` applies `DRIVE_PROD_FLOORS` after the environment and after the
table, with `max`, and a non-finite number reads as the floor. One test per door, per key.

Rollback needs no deploy: SET `opening_drive_move_threshold` 0.0030 and `drive_refire_min_gap_min`
30.0 (settings rows or `TBOT_*` lines), then restart. `standing_rollback_rows` keeps both rows
from a bare `config_sync --apply`.

**Deployment order:** merge, then clear the two old rows BY NAME
(`python -m tbot.storage.config_sync --apply opening_drive_move_threshold drive_refire_min_gap_min`),
then start the new process. A seeded row of 0.003 or 30.0 outranks the new default, and the boot
names it at WARNING with that command (profile paper only).

## 8. Writers, readers, restart, venues

* **Writer**: `config.DEFAULTS`, a `TBOT_*` line, a settings row; `enforce_profile` last.
* **Reader**: `read_drive` each cycle (the drive), `_report_drive_trigger` at every boot (the
  log), `/api` feature text (the page, the number only).
* **Restart**: nothing is persisted; the value is re-read from the same three sources, and a
  prod host re-applies its floor.
* **Per venue**: the profile, not the venue, decides; any real-money venue's credentials force prod.

## 9. What was not verified

* Whether an earlier trigger or no gap has any edge: nothing here measures expectancy out of
  sample, and the recorded sessions are below the 30-window floor.
* The contract funnel, risk rules, cost gate and cash are not modelled in the replays: they are
  fires the DRIVE would have proposed, not fills. On 13 Oct the funnel is what held the first
  order to 12:59.
* Live behaviour: nothing was run against the live feed, the venue or the live bot.

## 10. Proposed CLAUDE.md paragraph (not applied; CLAUDE.md is the lead's)

> *Drive trigger and re-entry gap, 2026-10-13 (DRIVE-TRIGGER), paper account only:* the
> operator asked for an earlier trigger and for the thirty-minute wait between fires to be
> removed. `opening_drive_move_threshold` is **0.0015** (0.15%) where it was 0.0030, and
> `drive_refire_min_gap_min` is **1.0**, the floor and never zero, where it was 30. **Paper only,
> and enforced:** a prod profile, or any real-money venue's credentials, runs the trigger at no
> less than 0.0030 and the gap at no less than 30 whatever the environment or a settings row says
> (`DRIVE_PROD_FLOORS`). The measured fact: on 13 Oct the 0.30% trigger was crossed by the first
> five-minute bar and the first order came at 12:59 because the contract funnel found no
> contract; an earlier trigger moves a fire by minutes and may add noise entries. With the gap
> at one minute a second, third and later lot can be bought on each new 0.15% change in the
> move, in the same direction, in a steady rally; the five position slots, the 40% share, the
> exposure cap, R7's friction budget and 15 trades a day bound it, not the clock. **Not
> claimed:** an edge. Rollback is two rows to **set**, not clear: `opening_drive_move_threshold`
> 0.0030 and `drive_refire_min_gap_min` 30.0, then a restart; a row at those values cannot be
> told from a seeded copy, so a bare `config_sync --apply` keeps them and the boot names them.
> **Deployment order:** merge, clear both by name, then start. Detail: `docs/drive-trigger.md`.
