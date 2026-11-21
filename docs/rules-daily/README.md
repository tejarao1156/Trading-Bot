# Daily rule review

One file per trading day: `docs/rules-daily/<YYYY-MM-DD>.md`, written after that day's close.

The operator's words, 20 Nov 2026, 13:43:45 ET: "1. i want you to look at all the stratgies how it perfirmed
yuesterday and make necessary enhancements to the rules 2. next you have to storage in the repo on what all gaps you
found for that day and why did you take that rule what happends. it need to happen daily"

## Procedure (every trading day, after 16:05 ET)

1. Review every strategy for the day: `long_term` (paper), `opening_drive`, `macd_rsi`, `signal_desk` (shadow), and
   the what-if rows. Read-only: the ledger with `mode=ro` and `PRAGMA query_only=ON`, the API with GET only.
2. Write down every gap, with its cause traced in the data.
3. Decide the rule changes:
   - Shadow settings rows: changed under CLAUDE.md section 5, SHADOW-DAILY-TUNING (one step, allow-listed keys only,
     the direction read from the code).
   - Paper settings rows: CLAUDE.md section 5 says "Every paper change needs his word, one setting at a time". Each
     proposed paper change is listed by name for his yes. It is applied only after that yes.
   - Changes that need code: they go into that night's plan and through the normal build gates.
4. Apply the settings rows with `python -m tbot.storage.config_sync --set` (dry run first). They take effect at the
   next restart.
5. Write the day's file (template below) and commit it with the day's docs.
6. The next day's file first checks what happened after each earlier change.

## Template

```
# Rule review, <weekday> <date>

Written <time> ET. Data: <what was read>.

## 1. What happened (per strategy)
| Strategy | Trades or what-if rows | Wins / losses | Net | Note |

## 1b. What worked
| # | What worked | Why (traced) | Keep doing |

## 2. Gaps found
| # | Gap | Cause (traced) | Evidence |

## 3. Rule changes
| # | Strategy | Key | Old -> new | Why | Evidence (n, label) | Expected effect | Rollback | Status |
Status: applied <time> / waiting for his word / shadow first / not changed (reason).

## 4. Changes that need code (into tonight's plan)

## 5. What happened after earlier changes
| Change (date) | What was expected | What happened | Keep / undo |

## 6. Not claimed
```

Labels: M measured, I inferred, O opinion (with a credence). Under 30 independent observations a figure is
"insufficient"; under 10 it is "noisy" (CLAUDE.md section 5). No change here claims an edge unless it was measured.
